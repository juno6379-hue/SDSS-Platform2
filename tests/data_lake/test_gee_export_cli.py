from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from rasterio.warp import transform_bounds
from shapely.geometry import box

from services.datahub.collection_pipeline import Collection, checkpoint, encode
from services.datahub.collection_sources import canonical_digest
from services.datahub.earth_engine_profiles import PROFILES
from services.datahub.gee_export import ExportApproval, ExportPolicy
from services.datahub.gee_export_cli import prepare, run


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    authority = tmp_path / "authority"
    catalog = tmp_path / "collection"
    export = tmp_path / "export"
    policy = ExportPolicy(
        enabled=True, environment="staging", project="sdss-staging-42",
        bucket="institution-quarantine", prefix=("staging",), max_tiles=2, max_bytes=100_000,
        max_pixels=100,
    )
    checkpoint(authority / "policy.json", encode(policy.model_dump(mode="json")))
    profile_id = "gee-sentinel-2-l2a"
    profile = PROFILES[profile_id]
    x, y, epsg = 640000.0, 9310000.0, "EPSG:32748"
    bbox = transform_bounds(epsg, "EPSG:4326", x+1, y-18, x+19, y-1)
    boundary_sha = "a" * 64
    boundary = box(*transform_bounds(epsg, "EPSG:4326", x-50, y-50, x+50, y+50))

    def polygon(self, region, expected):
        assert region == "banten" and expected == boundary_sha
        return boundary, boundary_sha

    monkeypatch.setattr(Collection, "polygon", polygon)
    bands = list(profile.bands)
    groups = [
        {
            "bands": names, "precisions": ["INT"] * len(names),
            "grid": {"crsCode": epsg, "dimensions": {"width": 2, "height": 2},
                     "affineTransform": {"scaleX": spacing, "scaleY": -spacing, "translateX": x, "translateY": y,
                                         "shearX": 0, "shearY": 0}},
        }
        for names, spacing in ((bands[:4], 10), (bands[4:], 20))
    ]
    source = {
        "status": "PLAN_READY", "region": "banten", "boundary_sha256": boundary_sha,
        "start": "2022-07-01", "end": "2022-07-31",
        "source": {"id": profile_id, "profile": profile.summary(), "sample_bbox": list(bbox)},
        "selected": [{"id": profile.asset + "/scene1", "acquired": "2022-07-03T00:00:00Z",
                      "updated_at": "2022-07-04T00:00:00Z", "window_groups": groups}],
    }
    collection = Collection(tmp_path, catalog)
    plan_id = canonical_digest(source)
    checkpoint(collection.directory(plan_id) / "plan.json", encode(source))
    env = {
        "SDSS_GEE_AUTHORITY_DIR": str(authority),
        "SDSS_GEE_EXPORT_WORKSPACE": str(export),
        "SDSS_STORAGE_INSTITUTION": "sdss",
        "SDSS_DATAHUB_WORKSPACE": str(catalog),
        "SDSS_ROOT": str(tmp_path),
        "SDSS_GEE_ENABLED": "true",
        "SDSS_GEE_EXECUTION_ENV": "staging",
        "SDSS_GEE_GCS_BUCKET": policy.bucket,
        "SDSS_STORAGE_BUCKET": "sdss-test",
    }
    return policy, collection, source, plan_id, env


def unexpected(*args, **kwargs):
    pytest.fail("provider and object storage must not be called")


def authorize(policy, collection, identifier, env):
    institution = env["SDSS_STORAGE_INSTITUTION"]
    prepared = prepare(collection, identifier, 1, institution, policy)
    approval = ExportApproval(
        institution=institution, plan_sha256=prepared.plan.digest, revision="c" * 64,
        reviewer="reviewer", expires_at=datetime.now(timezone.utc) + timedelta(hours=1), max_bytes=100_000,
        max_pixels=100, max_tiles=2, cost_approved=True, gcs_approved=True, rights_approved=True,
    )
    checkpoint(Path(env["SDSS_GEE_AUTHORITY_DIR"]) / "approvals" / institution / f"{prepared.plan.digest}.json",
               encode(approval.model_dump(mode="json")))
    return prepared, approval


def test_default_and_nonexplicit_modes_never_contact_cloud():
    options = {"environ": {}, "provider_factory": unexpected, "store_factory": unexpected}
    assert run("review", None, **options)["reason"] == "GEE_COLLECTION_PLAN_ID_REQUIRED"
    assert run("review", "a" * 64, **options)["reason"] == "BLOCKED_GEE_POLICY_REQUIRED"
    assert run("step", "a" * 64, **options)["reason"] == "BLOCKED_GEE_EXPORT_DISABLED"
    assert run("wrong", "a" * 64, **options)["reason"] == "GEE_EXPLICIT_STEP_REQUIRED"


def test_review_checks_pinned_source_geometry_and_bands_without_creating_a_job(fixture):
    _, _, _, identifier, env = fixture
    facts = run("review", identifier, environ=env, provider_factory=unexpected, store_factory=unexpected)
    assert (facts["status"], facts["tile_count"], facts["external_access"]) == ("WAITING_APPROVAL", 2, False)
    assert not Path(env["SDSS_GEE_EXPORT_WORKSPACE"]).exists()
    denied = run("step", identifier, environ=env, provider_factory=unexpected, store_factory=unexpected)
    assert denied["reason"] == "BLOCKED_GEE_EXPORT_APPROVAL_REQUIRED"


def test_manual_step_uses_server_plan_and_approval_only_and_status_stays_local(fixture):
    policy, collection, _, identifier, env = fixture
    prepared, _ = authorize(policy, collection, identifier, env)
    assert run("status", identifier, environ=env, provider_factory=unexpected,
               store_factory=unexpected)["status"] == "READY_FOR_MANUAL_STEP"

    mismatch = env | {"SDSS_GEE_GCS_BUCKET": "outside-policy"}
    assert run("step", identifier, environ=mismatch, provider_factory=unexpected,
               store_factory=unexpected)["reason"] == "BLOCKED_GCS_BUCKET_POLICY_MISMATCH"

    calls = []

    class Provider:
        def active_count(self):
            return 0

        def submit(self, tile, prefix, request_id, description):
            assert tile == prepared.plan.tiles[0] and request_id == description
            assert prefix.startswith("staging/sdss/" + prepared.plan.digest + "/")
            assert prepared.expressions[tile.key]["values"]["0"]["functionInvocationValue"]["functionName"] == "Image.toInt32"
            calls.append("submit")
            return f"projects/{policy.project}/operations/test-123"

    @contextmanager
    def factory(actual_plan, actual_policy):
        assert actual_plan == prepared and actual_policy == policy
        yield Provider()

    info = run("step", identifier, environ=env, provider_factory=factory, store_factory=lambda: object())
    assert info["status"] == "GEE_RUNNING" and info["external_access"]
    assert calls == ["submit"]
    status = run("status", identifier, environ=env, provider_factory=unexpected, store_factory=unexpected)
    assert status["status"] == "GEE_RUNNING" and status["external_access"] is False


def test_snapped_grid_must_stay_in_onemap_even_when_sample_is_inside(fixture):
    _, collection, source, _, env = fixture
    source["selected"][0]["window_groups"][0]["grid"]["affineTransform"]["translateX"] += 10_000
    changed = canonical_digest(source)
    checkpoint(collection.directory(changed) / "plan.json", encode(source))
    info = run("review", changed, environ=env, provider_factory=unexpected, store_factory=unexpected)
    assert info["reason"] == "GEE_SNAPPED_GRID_OUTSIDE_ONEMAP"
    assert info["external_access"] is False


def test_pause_is_sticky_local_checkpoint_and_does_not_need_cloud_configuration(fixture):
    policy, collection, _, identifier, env = fixture
    authorize(policy, collection, identifier, env)
    local_env = env.copy()
    local_env.pop("SDSS_GEE_GCS_BUCKET")
    result = run("step", identifier, pause=True, environ=local_env,
                 provider_factory=unexpected, store_factory=unexpected)
    assert (result["status"], result["external_access"]) == ("PAUSED_AFTER_CHECKPOINT", False)
