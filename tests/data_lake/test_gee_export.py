from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256

import pytest

from services.datahub.collection_sources import CollectionBlocked, canonical_digest
from services.datahub.gee_export import (
    ExportApproval,
    ExportPlan,
    ExportPolicy,
    ExportTile,
    GCSObject,
    GEEExportWorker,
    GoogleExportProvider,
    TemporaryExportError,
    _operation_state,
    _PortableCRC32C,
)

NOW = datetime(2026, 11, 1, tzinfo=timezone.utc)
EXPRESSION = {"result": "0", "values": {"0": {"constantValue": 1}}}
OPERATION = "projects/sdss-staging-42/operations/test-123"


def fixture_contracts():
    policy = ExportPolicy(enabled=True, environment="staging", project="sdss-staging-42",
                          bucket="institution-quarantine", prefix=("exports", "staging"), max_tiles=2,
                          max_bytes=50_000, max_pixels=100)
    tile = ExportTile(key="t01", expression_sha256=canonical_digest(EXPRESSION), crs="EPSG:32748",
                      affine=(10.0, 0.0, 641000.0, 0.0, -10.0, 9300010.0), width=2,
                      height=2, bands=("B2",), dtype="uint16", nodata=65535.0)
    plan = ExportPlan(
        institution="sdss", region="banten", source="gee-sentinel-2-l2a",
        source_config_sha256="a" * 64, scene_manifest_sha256="b" * 64, boundary_sha256="c" * 64,
        start=date(2022, 7, 3), end_exclusive=date(2022, 7, 4), recipe="native-raster",
        recipe_sha256="d" * 64, qa_policy="native-scl", artifact_class="GEE_NATIVE_EXTRACT",
        destination_sha256=policy.destination_sha256, tiles=(tile,),
    )
    approval = ExportApproval(institution="sdss", plan_sha256=plan.digest, revision="e" * 64,
                              reviewer="reviewer", expires_at=NOW + timedelta(hours=1), max_tiles=2,
                              max_bytes=50_000, max_pixels=100, cost_approved=True,
                              rights_approved=True, gcs_approved=True)
    return policy, plan, approval


class Fakes:
    def __init__(self, blob=b"synthetic export"):
        self.blob = blob
        self.operation = None
        self.phase = "RUNNING"
        self.calls = []
        self.lost_reply = False
        self.crc_override = None
        self.claimed_bytes = None

    def active_count(self):
        return 0

    def locate(self, description):
        self.calls.append(("locate", description))
        return self.operation

    def submit(self, tile, prefix, request_id, description):
        self.calls.append(("submit", request_id, description, prefix))
        self.operation = OPERATION
        if self.lost_reply:
            raise TemporaryExportError("GEE_TRANSPORT_TEMPORARY")
        return OPERATION

    def status(self, operation):
        assert operation == OPERATION
        return self.phase

    def cancel(self, operation):
        self.calls.append(("cancel", operation))

    def manifest(self, prefix):
        self.calls.append(("manifest", prefix))
        crc = _PortableCRC32C()
        crc.update(self.blob)
        from base64 import b64encode

        return GCSObject(name=prefix + ".tif", generation=713, bytes=self.claimed_bytes or len(self.blob),
                         crc32c=self.crc_override or b64encode(crc.digest()).decode())

    def chunks(self, item):
        self.calls.append(("chunks", item.generation))
        yield self.blob[:3]
        yield self.blob[3:]


class Quarantine:
    def __init__(self):
        self.writes = []

    def put(self, institution, path, digest, byte_count):
        body = path.read_bytes()
        assert digest == sha256(body).hexdigest()
        assert byte_count == len(body)
        self.writes.append((institution, path.name, digest, byte_count))


def _actual_cog(tmp_path):
    import numpy as np
    import rasterio
    from rasterio.shutil import copy
    from rasterio.transform import Affine

    tiff, cog = tmp_path / "test.tif", tmp_path / "test.cog.tif"
    with rasterio.open(
        tiff, "w", driver="GTiff", crs="EPSG:32748", width=2, height=2, count=1,
        dtype="uint16", nodata=65535, transform=Affine(10, 0, 641000, 0, -10, 9300010),
    ) as ds:
        ds.write(np.array([[6, 7], [8, 9]], dtype="uint16"), 1)
        ds.set_band_description(1, "B2")
    copy(tiff, cog, driver="COG")
    return cog.read_bytes()


def test_worker_reads_exact_generation_and_stops_at_verified_quarantine(tmp_path):
    policy, plan, approval = fixture_contracts()
    blob = _actual_cog(tmp_path)
    provider, storage = Fakes(blob), Quarantine()
    root = tmp_path / "workspace"
    worker = GEEExportWorker(root, policy, provider, storage, clock=lambda: NOW)
    submitted = worker.step(plan, approval)
    assert submitted["state"] == "GEE_RUNNING"
    assert submitted["tiles"]["t01"]["operation"] == OPERATION
    provider.phase = "SUCCEEDED"
    assert worker.step(plan, approval)["state"] == "EXPORTED"
    provider_copy = GEEExportWorker(root, policy, provider, storage, clock=lambda: NOW)
    saved = provider_copy.step(plan, approval)
    assert saved["state"] == "INGESTED_QUARANTINE"
    assert saved["reserved_transfer_bytes"] == len(blob)
    assert saved["tiles"]["t01"]["quarantine"] == {
        "artifact_class": "GEE_NATIVE_EXTRACT", "tier": "STAGING",
        "sha256": sha256(blob).hexdigest(), "bytes": len(blob), "generation": 713,
    }
    assert provider_copy.step(plan, approval) == saved
    assert len(storage.writes) == 1 and ("chunks", 713) in provider.calls


def test_lost_submit_reply_reconciles_with_same_request_id_without_resubmitting(tmp_path):
    policy, plan, approval = fixture_contracts()
    provider, storage = Fakes(), Quarantine()
    provider.lost_reply = True
    started = GEEExportWorker(tmp_path, policy, provider, storage, clock=lambda: NOW)
    initial = started.step(plan, approval)
    assert initial["state"] == "EXPORT_RECONCILIATION_REQUIRED"
    assert initial["tiles"]["t01"]["request_id"] == provider.calls[0][1]
    worker = GEEExportWorker(tmp_path, policy, provider, storage, clock=lambda: NOW + timedelta(minutes=1))
    operation = provider.operation
    provider.operation = None
    assert worker.step(plan, approval)["blocker"] == "GEE_OPERATION_NOT_CONFIRMED"
    provider.operation = operation
    provider.phase = "SUCCEEDED"
    worker = GEEExportWorker(tmp_path, policy, provider, storage, clock=lambda: NOW + timedelta(minutes=3))
    assert worker.step(plan, approval)["state"] == "EXPORTED"
    assert len([row for row in provider.calls if row[0] == "submit"]) == 1


def test_pause_and_cancel_never_transfer_an_export_that_finishes_in_the_race(tmp_path):
    policy, plan, approval = fixture_contracts()
    provider, storage = Fakes(), Quarantine()
    worker = GEEExportWorker(tmp_path, policy, provider, storage, clock=lambda: NOW)
    assert worker.step(plan, approval, pause=True)["state"] == "PAUSED_AFTER_CHECKPOINT"
    assert provider.calls == []
    worker.step(plan, approval)
    assert worker.step(plan, approval, cancel=True)["state"] == "CANCEL_REQUESTED"
    assert ("cancel", OPERATION) in provider.calls
    provider.phase = "SUCCEEDED"
    assert worker.step(plan, approval)["state"] == "EXPORT_COMPLETED_AFTER_CANCEL"
    assert not storage.writes
    assert not any(row[0] in {"manifest", "chunks"} for row in provider.calls)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"institution": "another"}, "GEE_APPROVAL_SCOPE_MISMATCH"),
        ({"expires_at": NOW}, "GEE_APPROVAL_EXPIRED"),
        ({"max_pixels": 1}, "GEE_APPROVED_BUDGET_EXCEEDED"),
    ],
)
def test_scope_and_cost_block_before_provider_calls(tmp_path, change, expected):
    policy, plan, approval = fixture_contracts()
    provider = Fakes()
    worker = GEEExportWorker(tmp_path, policy, provider, Quarantine(), clock=lambda: NOW)
    with pytest.raises(CollectionBlocked, match=expected):
        worker.step(plan, approval.model_copy(update=change))
    assert provider.calls == []


@pytest.mark.parametrize(("claim", "checksum", "expected"), [
    (50_001, None, "GCS_TRANSFER_BUDGET_EXCEEDED"),
    (100, None, "GCS_SIZE_MISMATCH"),
    (None, "AAAAAA==", "GCS_CRC32C_MISMATCH"),
])
def test_generation_manifest_or_transfer_rejection_leaves_no_committed_raster(tmp_path, claim, checksum, expected):
    policy, plan, approval = fixture_contracts()
    provider, storage = Fakes(), Quarantine()
    worker = GEEExportWorker(tmp_path, policy, provider, storage, clock=lambda: NOW)
    worker.step(plan, approval)
    provider.phase = "SUCCEEDED"
    worker.step(plan, approval)
    provider.claimed_bytes = claim
    provider.crc_override = checksum
    failed = worker.step(plan, approval)
    assert failed["state"] == "FAILED" and failed["blocker"] == expected
    assert not storage.writes and not list(tmp_path.rglob("*.tif"))


def test_google_rest_uses_pinned_expression_safe_destination_and_generation(monkeypatch):
    policy, plan, approval = fixture_contracts()
    tile = plan.tiles[0]
    prefix = f"exports/staging/sdss/{plan.digest}/{approval.revision}/t01/raster"
    provider = GoogleExportProvider(None, policy, lambda _: EXPRESSION)
    calls = []

    def json_request(method, url, **details):
        calls.append((method, url, details))
        if url.endswith("image:export"):
            return {"name": OPERATION}
        return {"items": [{"name": prefix + ".tif", "generation": "713", "size": "4", "crc32c": "AAAAAA=="}]}

    class Reply:
        status_code = 200
        headers = {"x-goog-generation": "713"}

        def iter_content(self, chunk_size):
            assert chunk_size > 0
            yield b"demo"

    @contextmanager
    def media_request(method, url, **details):
        calls.append((method, url, details))
        yield Reply()

    monkeypatch.setattr(provider, "_json", json_request)
    monkeypatch.setattr(provider, "_request", media_request)
    assert provider.submit(tile, prefix, "sdss-" + "f" * 48, "sdss-" + "f" * 48) == OPERATION
    assert list(provider.chunks(provider.manifest(prefix))) == [b"demo"]
    body = calls[0][2]["json"]
    assert body["maxPixels"] == "4" and body["grid"]["crsCode"] == "EPSG:32748"
    assert body["fileExportOptions"]["cloudStorageDestination"] == {
        "bucket": policy.bucket, "filenamePrefix": prefix,
    }
    assert calls[2][2]["params"] == {"alt": "media", "generation": "713", "ifGenerationMatch": "713"}
    with pytest.raises(CollectionBlocked, match="GCS_OBJECT_SCOPE_INVALID"):
        provider.manifest("elsewhere/src")




def test_crc32c_portable_matches_published_check_value_across_chunks():
    crc = _PortableCRC32C()
    crc.update(b"1234")
    crc.update(b"56789")
    assert crc.digest().hex() == "e3069283"


def test_unresolved_submission_reserves_capacity_for_other_plans(tmp_path):
    policy, plan, approval = fixture_contracts()
    provider, storage = Fakes(), Quarantine()
    provider.lost_reply = True
    worker = GEEExportWorker(tmp_path, policy, provider, storage, clock=lambda: NOW)
    assert worker.step(plan, approval)["state"] == "EXPORT_RECONCILIATION_REQUIRED"
    provider.operation = None
    other_plan = plan.model_copy(update={"scene_manifest_sha256": "f" * 64})
    other_approval = approval.model_copy(update={"plan_sha256": other_plan.digest})
    denied = worker.step(other_plan, other_approval)
    assert denied["state"] == "QUEUED" and denied["blocker"] == "GEE_CONCURRENCY_BUDGET_REACHED"
    assert len([row for row in provider.calls if row[0] == "submit"]) == 1



def test_google_operation_completion_requires_authoritative_terminal_result():
    assert _operation_state({"done": True, "response": {}}) == "SUCCEEDED"
    assert _operation_state({"done": True, "error": {"code": 1}}) == "CANCELLED"
    with pytest.raises(CollectionBlocked, match="GEE_OPERATION_STATE_UNKNOWN"):
        _operation_state({"done": False, "metadata": {"state": "SUCCEEDED"}})
