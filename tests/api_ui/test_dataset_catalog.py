from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.api import operation_lineage
from services.storage.dataset_catalog import MAX_DATASETS, catalog_snapshot, project_dataset


def node(key, **document):
    return {
        "node_key": key, "sha256": "a" * 64, "document": document, "asset_count": 2,
        "created_at": datetime(2026, 12, 30, 14, 24, tzinfo=timezone.utc),
    }


def test_registration_metadata_and_label_scopes():
    key = "datahub-" + "a" * 64
    row = project_dataset(node(key, schema="sdss-datahub-dataset/1", access="PRIVATE", region="banten",
        source={"id": "big-admin-district", "name": "BIG 군·시 경계", "geometry_type": "esriGeometryPolygon",
                "endpoint": "https://geoservices.big.go.id/rbi/rest/services/13", "provider_version": 10.81},
        publication_state="PENDING_REVIEW", assets={"raw": {"path": "private-file"}}, qc={"status": "PASS",
        "inside_aoi_features": 8}, model={"status": "REFERENCE_GEOMETRY"}, updated_at="2030-01-01"))
    assert row["id"] == key and row["receipt_id"] == "a" * 64
    assert row["registered_at"] == "2026-12-30T14:24:00+00:00"
    assert row["access_class"] == "PRIVATE" and row["publication_state"] == "PENDING_REVIEW"
    assert row["quality_status"] == "PASS" and row["feature_count"] == 8 and row["asset_count"] == 2
    assert row["provider_institution_id"] == "id-big" and row["version"] == "10.81"
    assert row["model_input_status"] == "REFERENCE_GEOMETRY" and row["crs"] == "OGC:CRS84"
    assert "assets" not in row and "private-file" not in str(row)
    assert project_dataset(node("plan", status="PLAN_READY", access="PUBLIC")) is None
    wrong_host = project_dataset(node("spoof", schema="sdss-datahub-dataset/1",
        source={"id": "big-admin-district", "endpoint": "https://unverified.example/"}))
    assert wrong_host["provider_institution_id"] is None


def test_annual_record_has_measurement_without_claiming_gate_pass_or_provider():
    digest = "c" * 64
    row = node("banten-optical-sentinel-2-2022-derived-" + digest[:20], schema="sdss-banten-optical-annual/1",
        sensor="sentinel-2", year=2022, access="PRIVATE", qa_policy="native-mask-before-resampling-v2",
        clear_fraction=0.5982368363953907, production_publication="PENDING_REVIEW")
    assert project_dataset(row)["quality_status"] is None
    row["receipt_sha256"] = digest
    projected = project_dataset(row)
    assert projected["quality_status"] == "MEASURED" and projected["quality_check_status"] == "QA_COVERAGE_MEASURED"
    assert projected["receipt_sha256"] == digest and projected["qa_valid_fraction"] == 0.5982368363953907
    assert projected["provider_institution_id"] is None and projected["publication_state"] == "PENDING_REVIEW"


def test_landsat_st_catalog_uses_the_verified_temperature_observation():
    row = node("datahub-" + "a" * 64, schema="sdss-datahub-dataset/1", access="PRIVATE", region="banten",
               source={"id": "landsat-st", "protocol": "STAC",
                       "endpoint": "https://planetarycomputer.microsoft.com/api/stac/v1"},
               qc={"technical_profile": "landsat-c2-l2sp-st-window/1", "status": "PASS",
                   "crs": "EPSG:32648", "acquired": "2025-10-04T03:06:29Z"},
               assets={"standard-surface-temperature": {"sha256": "b" * 64}})
    projected = project_dataset(row)
    assert projected["start_date"] == projected["end_date"] == "2025-10-04"
    assert projected["registered_at"].startswith("2026-12-30")
    assert (projected["product_id"], projected["file_format"], projected["crs"]) == (
        "landsat-st", "GeoTIFF", "EPSG:32648")
    row["document"]["assets"] = {}
    assert project_dataset(row)["start_date"] is None


def test_earth_engine_pass_preserves_observation_metadata_and_receipt():
    key = "datahub-" + "d" * 64
    asset = "projects/earthengine-public/assets/MODIS/061/MOD11A1"
    record = node(key, schema="sdss-datahub-dataset/1", access="PRIVATE", region="banten",
                  source={"id": "gee-modis-lst", "protocol": "Earth Engine", "profile": {"asset": asset},
                          "endpoint": "https://developers.google.com/earth-engine/datasets/catalog/MODIS_061_MOD11A1",
                          "provider_version": "061"}, assets={"standard-quality": {"sha256": "b" * 64}},
                  qc={"technical_profile": "earth-engine-native-sample/1", "status": "PASS",
                      "source_masks_verified": True, "acquired": "2024-08-14T00:00:00Z", "crs": "SR-ORG:6974"})
    projected = project_dataset(record)
    assert projected["provider_institution_id"] == "google-earth-engine"
    assert projected["product_id"] == "gee-modis-lst" and projected["receipt_id"] == "d" * 64
    assert projected["start_date"] == projected["end_date"] == "2024-08-14"
    assert projected["version"] == "061" and projected["file_format"] == "GeoTIFF"
    record["document"]["source"]["profile"]["asset"] = "projects/example/assets/unknown"
    assert project_dataset(record)["provider_institution_id"] is None


def test_earth_engine_gap_ready_requires_both_pinned_qc_assets():
    record = node("datahub-" + "d" * 64, schema="sdss-datahub-dataset/1", access="PRIVATE", region="banten",
                  source={"id": "gee-sentinel-2-l2a", "protocol": "Earth Engine",
                          "profile": {"asset": "projects/earthengine-public/assets/COPERNICUS/S2_SR_HARMONIZED"},
                          "endpoint": "https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED"},
                  qc={"technical_profile": "earth-engine-optical-gap-priority/1", "status": "PASS",
                      "source_masks_verified": True, "eligible_recovery_pixels": 8752, "grid_m": 100},
                  model={"status": "GAP_COMPOSITE_INPUT_READY"},
                  assets={"standard-recoverable-gap-100m": {"sha256": "b" * 64},
                          "standard-optic-gap-quality": {"sha256": "c" * 64}})
    projected = project_dataset(record)
    assert projected["quality_status"] == "PASS"
    assert (projected["gap_eligible_pixels"], projected["gap_grid_m"]) == (8752, 100)
    record["document"]["assets"].pop("standard-optic-gap-quality")
    assert project_dataset(record)["gap_eligible_pixels"] is None


class CatalogConnection:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql, params):
        assert params == ("org-a", MAX_DATASETS + 1)
        assert "n.institution = %s AND n.kind = 'dataset'" in sql
        assert "b.institution = n.institution" in sql
        return SimpleNamespace(fetchall=lambda: self.rows)


def test_catalog_scope_access_quality_and_pending_rows(monkeypatch):
    records = [
        node("approved-public", access_class="PUBLIC", quality_status="WARNING"),
        node("private", access="PRIVATE", qc={"status": "PASS_NATIVE_FILES"}),
        node("confidential", access="CONFIDENTIAL", qc={"status": "FAIL"}),
        node("unclassified"),
        node("candidate", status="STAGING_VALIDATED", access="PUBLIC"),
    ]

    class Registry:
        def __init__(self, dsn):
            assert dsn == "fixture"

        @contextmanager
        def transaction(self, institution):
            assert institution == "org-a"
            yield SimpleNamespace(connection=CatalogConnection(records), institution=institution)

    monkeypatch.setenv("SDSS_STORAGE_DSN", "fixture")
    monkeypatch.setenv("SDSS_STORAGE_INSTITUTION", "org-a")
    monkeypatch.setenv("SDSS_STORAGE_READ_TOKEN", "read-fixture")
    monkeypatch.setattr(operation_lineage, "LineageStore", Registry)
    app = FastAPI()
    operation_lineage.mount_operation_lineage(app)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 7100)) as client:
        endpoint = "/api/storage/catalog"
        unauthorized = client.get(endpoint, headers={"Authorization": "Bearer other-institution"})
        assert unauthorized.status_code == 403 and "private" not in unauthorized.text
        reply = client.get(endpoint, headers={"Authorization": "Bearer read-fixture"})
        assert reply.status_code == 200 and reply.headers["Cache-Control"] == "private, no-store"
        data = reply.json()
        assert data["scope"] == "AUTHORIZED_INSTITUTION" and data["complete"] is True
        assert data["summary"]["total"] == 4 and data["summary"]["public"] == 1
        assert data["summary"]["restricted"] == 2 and data["summary"]["unclassified_access"] == 1
        assert data["summary"]["quality_counts"] == {"PASS": 1, "WARNING": 1, "FAIL": 1, "MEASURED": 0}
        assert data["summary"]["quality_checked"] == 3 and data["summary"]["providers"] == 0
        assert "candidate" not in [row["id"] for row in data["items"]]
        records[:] = [records[0]] * (MAX_DATASETS + 1)
        limited = client.get(endpoint, headers={"Authorization": "Bearer read-fixture"})
        assert limited.status_code == 503 and "summary" not in limited.json()


def test_verified_empty_catalog_has_zero_counts_and_no_registration_time():
    result = catalog_snapshot(SimpleNamespace(connection=CatalogConnection([]), institution="org-a"))
    assert result["complete"] is True and result["items"] == []
    assert result["summary"]["total"] == 0 and result["summary"]["latest_registered_at"] is None
