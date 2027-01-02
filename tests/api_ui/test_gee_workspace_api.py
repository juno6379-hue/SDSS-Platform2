from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from shapely.geometry import box

from services.api import gee_workspace, operation_lineage
from services.datahub import gee_workspace as workspace
from services.datahub.collection_sources import CollectionBlocked

PATH = "/api/v1/datahub/gee/workspace"
HEADERS = {"Authorization": "Bearer workspace-test"}
SOURCE = "gee-sentinel-2-l2a"
ASSET = "projects/earthengine-public/assets/COPERNICUS/S2_SR_HARMONIZED"
QUERY = {"source_id": SOURCE, "start": "2022-07-01", "end": "2022-07-04", "limit": 2}


def test_workspace_authorized_database_scope(monkeypatch, tmp_path):
    def dataset(key, region, platform):
        source = {"id": SOURCE, "protocol": platform, "endpoint": workspace.PROFILES[SOURCE].docs,
                  "profile": {"asset": ASSET}}
        return {
            "node_key": key, "sha256": "a" * 64, "created_at": datetime(2022, 7, 3, tzinfo=timezone.utc),
            "receipt_sha256": None, "asset_count": 1,
            "document": {
                "schema": "sdss-datahub-dataset/1", "region": region, "access": "PRIVATE", "source": source,
                "name": key, "version": "2022-scope", "asset_private_path": "gs://not-for-workspace",
                "qc": {"status": "PASS"},
            },
        }

    @contextmanager
    def transaction(owner):
        assert owner == "gee-test-institution"
        yield SimpleNamespace(institution=owner, connection=SimpleNamespace(execute=execute))

    def execute(query, parameters):
        assert parameters[0] == "gee-test-institution"
        if "kind = 'dataset'" in query:
            return SimpleNamespace(fetchall=lambda: [
                dataset("accepted-banten", "banten", "Earth Engine"),
                dataset("outside-region", "west_java", "Earth Engine"),
                dataset("stac-control", "banten", "STAC"),
            ])
        if "document->>'year'" in query:
            return SimpleNamespace(fetchone=lambda: {"document": {"year": int(parameters[-1])}})
        return SimpleNamespace(fetchone=lambda: {"document": {
            "status": "VERIFIED_REAL", "evidence_level": "VERIFIED_REAL"}})

    monkeypatch.setattr(operation_lineage, "check_local", lambda request: None)
    monkeypatch.setenv("SDSS_STORAGE_DSN", "fixture-not-used")
    monkeypatch.setenv("SDSS_STORAGE_INSTITUTION", "gee-test-institution")
    monkeypatch.setenv("SDSS_STORAGE_READ_TOKEN", "workspace-test")
    monkeypatch.setattr(operation_lineage, "LineageStore", lambda dsn: SimpleNamespace(transaction=transaction))
    monkeypatch.setattr(workspace.Collection, "polygon", lambda *args: (box(105, -7, 107, -5), "b" * 64))
    app = FastAPI()
    gee_workspace.mount_gee_workspace(app, tmp_path)
    with TestClient(app) as web:
        assert web.get(PATH).status_code == 403
        assert web.get(PATH, headers={"Authorization": "Bearer wrong"}).status_code == 403
        response = web.get(PATH, headers=HEADERS)
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "private, no-store"
        assert response.headers["Vary"] == "Authorization"
        body = response.json()
        assert body["boundary"]["sha256"] == "b" * 64
        assert {row["id"] for row in body["datasets"]} == {"accepted-banten"}
        assert body["summary"]["total"] == 3
        assert "gs://not-for-workspace" not in response.text
        assert body["results"]["b3"]["status"] == "VERIFIED_REAL"
        assert [report["year"] for report in body["results"]["b4"]] == [2021, 2022, 2025]
        assert [row["id"] for row in body["stages"]] == [f"B{index}" for index in range(9)]
        assert [row["id"] for row in body["checks"]] == [f"GEE-{index:02d}" for index in range(1, 31)]
        assert body["workload"]["submitted"] == 0
        assert body["workload"]["max_bytes"] == 4_897_064
        assert body["workload"]["status"] == "BLOCKED"
        assert body["workload"]["blockers"] == ["BLOCKED_WORKER_GCS_OBJECT_PERMISSIONS"]
        assert body["workload"]["prefix_list_http"] == 403
        native = body["results"]["native_qc"]
        assert native["product_count"] == 8 and native["sample_count"] == 10
        assert native["products"][0]["samples"][0]["metrics"][0]["unit"] == "°C"
        assert native["products"][0]["independent_validation"] is None
        assert body["results"]["b3_landsat"]["common_clear_pixels"] == 829
        assert body["stages"][3]["status"] == "VERIFIED_REAL"
        assert body["checks"][12]["status"] == "VERIFIED_REAL"
        assert body["results"]["b5"]["independent_accuracy"] is None
        b5 = body["results"]["b5"]
        assert b5["worldcover_2021"]["weak_agreement_pct"] > 80
        assert b5["mapbiomas_2024"]["native_pixels"] == 10530813
        assert "standalone-bucket" not in response.text


def test_transient_provider_search_is_bounded_and_canonical(monkeypatch, tmp_path):
    version = "2026-12-31T15:31:00Z"

    def discovery(key, polygon, region, start, end, limit, info):
        assert key == SOURCE and region == "banten" and limit == 2
        assert start.isoformat() == QUERY["start"] and end.isoformat() == QUERY["end"]
        return [
            {"id": ASSET + "/scene", "acquired": "2022-07-03T02:55:29Z", "updated_at": version,
             "transfer_byte_cap": 48, "window_groups": [[1, 2, 3, 4]]},
            {"id": "projects/private-owner/assets/scene"},
        ], True, {
            "excluded": [{"id": ASSET + "/excluded", "reason": "EARTH_ENGINE_SAMPLE_OUTSIDE_SCENE"}],
            "sample_bbox": [106.0, -6.5, 106.2, -6.3], "blocker": None,
        }

    monkeypatch.setattr(operation_lineage, "check_local", lambda request: None)
    monkeypatch.setenv("SDSS_STORAGE_DSN", "fixture-not-used")
    monkeypatch.setenv("SDSS_STORAGE_INSTITUTION", "gee-test-institution")
    monkeypatch.setenv("SDSS_STORAGE_READ_TOKEN", "workspace-test")
    monkeypatch.setattr(operation_lineage, "LineageStore", lambda dsn: None)
    monkeypatch.setattr(workspace.Collection, "polygon", lambda *args: (box(105, -7, 107, -5), "b" * 64))
    monkeypatch.setattr(workspace, "profile_discovery", discovery)
    app = FastAPI()
    gee_workspace.mount_gee_workspace(app, tmp_path)
    with TestClient(app) as web:
        assert web.post(PATH + "/search", json=QUERY).status_code == 403
        first = web.post(PATH + "/search", json=QUERY, headers=HEADERS)
        assert first.status_code == 200
        view = first.json()
        assert view["status"] == "PLAN_READY" and view["execution_started"] is False
        assert view["candidates"] == [{"id": ASSET + "/scene", "observed_at": "2022-07-03T02:55:29Z",
                                       "version": version, "cloud_cover": None, "transfer_byte_cap": 48}]
        assert view["truncated"] and view["excluded"][0]["reason"] == "EARTH_ENGINE_SAMPLE_OUTSIDE_SCENE"
        assert "private-owner" not in first.text and "window_groups" not in first.text
        assert web.post(PATH + "/search", json=QUERY, headers=HEADERS).json()["plan_id"] == view["plan_id"]
        version = "2027-01-01T02:00:00Z"
        assert web.post(PATH + "/search", json=QUERY, headers=HEADERS).json()["plan_id"] != view["plan_id"]
        assert list(tmp_path.iterdir()) == []

        for invalid in ({"start": "2020-01-01"}, {"start": 1656633600}, {"end": "2022-06-01"},
                        {"region": "west_java"}, {"limit": 9}, {"limit": "2"},
                        {"source_id": "https://external.invalid"}, {"max_bytes": 12}):
            assert web.post(PATH + "/search", json=QUERY | invalid, headers=HEADERS).status_code == 422
        response = web.post(PATH + "/search", json=QUERY | {"source_id": workspace.CUSTOM}, headers=HEADERS)
        assert response.status_code == 409
        assert response.json()["detail"] == "EARTH_ENGINE_CUSTOM_ASSET_REVIEW_REQUIRED"


def test_failed_search_and_absent_evidence_stay_explicit(monkeypatch, tmp_path):
    def unavailable(*args):
        raise CollectionBlocked("EARTH_ENGINE_PROJECT_REQUIRED")

    monkeypatch.setattr(workspace.Collection, "polygon", lambda *args: (box(105, -7, 107, -5), "b" * 64))
    monkeypatch.setattr(workspace, "profile_discovery", unavailable)
    begin = datetime(2022, 7, 1, tzinfo=timezone.utc).date()
    result = workspace.search_preview(tmp_path, SOURCE, begin, begin, 1)
    assert result["status"] == "BLOCKED"
    assert result["blocker"] == "EARTH_ENGINE_PROJECT_REQUIRED"
    assert not result["candidates"] and result["plan_id"] is None

    monkeypatch.setattr(workspace, "read_evidence", lambda *args: {})
    assert workspace.workload_review(tmp_path)["submitted"] is None
    assert workspace.workload_review(tmp_path)["status"] == "UNVERIFIED"
    assert workspace.source_registry(tmp_path)[0]["status"] == "IMPLEMENTED_UNVERIFIED"
    assert workspace.native_qc_view(tmp_path) is None
    assert workspace.landsat_comparison(tmp_path) is None
    assert workspace.reference_review(tmp_path) is None
