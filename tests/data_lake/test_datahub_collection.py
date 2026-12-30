from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from shapely.geometry import box, mapping

from services.api.datahub_collection import mount_collection
from services.datahub import collection_pipeline as pipeline
from services.datahub import collection_sources as sources
from services.datahub.collection_vector_protocols import configuration
from services.lcluc.banten_optical_intake import landsat_qa

DATES = date(2025, 7, 1), date(2025, 9, 30)


def test_vector_run_replay_and_scope(tmp_path, monkeypatch):
    source = sources.SOURCES["big-admin-district"]
    aoi = box(106, -7, 107, -6)
    meta = {"geometryType": "esriGeometryPolygon", "fields": [
        {"name": "oid", "type": "esriFieldTypeOID"}, {"name": "wadmpr", "type": "esriFieldTypeString"}]}
    feature = {"type": "Feature", "properties": {"oid": 42}, "geometry": {
        "type": "Polygon", "coordinates": [[(106.5, -6.5, 0), (106.9, -6.5, 0),
                                            (106.9, -5.9, 0), (106.5, -5.9, 0),
                                            (106.5, -6.5, 0)]]}}
    fixture = pipeline.encode({"type": "FeatureCollection", "features": [feature]})
    acquire_calls = []

    def fetch(url, params=None, **kwargs):
        if url == source.endpoint:
            return pipeline.encode(meta)
        assert "BANTEN" in url
        if "returnIdsOnly" in url:
            return pipeline.encode({"objectIds": [42]})
        acquire_calls.append(url)
        assert "objectIds=42" in url
        return fixture

    monkeypatch.setattr(pipeline, "get_bytes", fetch)
    monkeypatch.setattr(sources, "get_bytes", fetch)
    monkeypatch.setattr(pipeline.Collection, "polygon", lambda *args: (aoi, "b" * 64))
    worker = pipeline.Collection(tmp_path)
    plan = worker.plan("big-admin-district", "banten", *DATES, 8)
    pid = plan["plan_id"]
    paused = worker.run(pid, approval="reviewed-fixture", max_bytes=15000, stop=lambda: bool(acquire_calls))
    assert paused["status"] == "PAUSED"
    assert paused["stage"] == "NORMALIZE"
    assert paused["transferred_bytes"] == len(fixture)
    assert worker.status(pid) == paused
    with pytest.raises(sources.CollectionBlocked, match="COLLECTION_QC_NOT_ELIGIBLE_FOR_REGISTRATION"):
        worker.register_staged(pid)
    response = worker.run(pid, approval="reviewed-fixture", max_bytes=15000)
    assert response["status"] == "STAGING_VALIDATED"
    assert response["qc"]["inside_aoi_features"] == 1
    assert response["qc"]["z_removed_in_standard_copy"] == 1
    assert 0 < response["qc"]["covered_aoi_fraction"] < 1
    path = worker.directory(pid) / "raw.geojson"
    assert path.read_bytes() == fixture
    assert worker.run(pid, approval="reviewed-fixture", max_bytes=15000)["status"] == "STAGING_VALIDATED"
    assert len(acquire_calls) == 1
    with pytest.raises(sources.CollectionBlocked, match="APPROVAL_SCOPE_MISMATCH"):
        worker.run(pid, approval="reviewed-fixture", max_bytes=20000)
    path.write_bytes(fixture + b" ")
    assert worker.run(pid, approval="reviewed-fixture", max_bytes=15000)["blockers"] == ["VECTOR_RAW_PIN_MISMATCH"]


def test_landsat_thermal_product_and_exact_footprint(monkeypatch):
    full = box(106, -7, 107, -6)
    collection = "landsat-c2-l2"
    assets = dict.fromkeys(("lwir11", "qa", "qa_pixel", "qa_radsat"), {"href": "fixture"})
    south = {"id": "outside_L2SP_1", "collection": collection, "geometry": mapping(box(106, -7.5, 107, -7)),
             "properties": {"datetime": "2025-07-02T00:00:00Z", "platform": "landsat-8"}, "assets": assets}
    invalid = south | {"id": "inside_L2SR_1", "geometry": mapping(full)}
    valid = invalid | {"id": "inside_L2SP_1"}
    monkeypatch.setattr(sources, "get_bytes", lambda *args: pipeline.encode({"features": [south, invalid, valid]}))
    rows, extra = sources.stac_rows("landsat-st", full, *DATES, 1)
    assert not extra
    assert [(row["id"], row["missing_assets"]) for row in rows] == [("inside_L2SP_1", [])]


def test_operator_protocols_and_loopback_sources(tmp_path, monkeypatch):
    monkeypatch.setenv("SDSS_DATAHUB_VECTOR_HOSTS", "official.example")
    monkeypatch.setenv("SDSS_DATAHUB_WFS_URL", "https://official.example/wfs")
    monkeypatch.setenv("SDSS_DATAHUB_WFS_LAYER", "public:boundaries")
    assert configuration("WFS") == ("https://official.example/wfs", "public:boundaries")
    app = FastAPI()
    mount_collection(app, SimpleNamespace(root=tmp_path))
    client = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 12345))
    assert client.get("/api/v1/datahub/collection/sources").json()["sources"]
    assert client.get("/api/v1/datahub/collection/plans/bad/status").status_code == 409
    assert client.get("/api/v1/datahub/collection/sources/unknown").status_code == 404
    monkeypatch.setenv("SDSS_DATAHUB_WFS_URL", "https://unknown.example/wfs")
    with pytest.raises(sources.CollectionBlocked, match="CONFIGURATION_INVALID"):
        configuration("WFS")


def test_banten_landsat_rebases_matching_westjava_qa_receipt(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "data/raw/explorer/province/west-java-optical/landsat-qa/2025/held-scene"
    folder.mkdir(parents=True)
    raw = folder / "qa_radsat.tif"
    raw.write_bytes(b"qa-fixture")
    uri = "https://example.invalid/qa_radsat.tif"
    item = {"id": "held-scene", "assets": {"qa_radsat": {"href": uri}}}
    original = pipeline.pin(raw, tmp_path)
    receipt = folder / "qa_radsat.receipt.json"
    receipt.write_bytes(pipeline.encode(original | {"uri": uri, "path": raw.as_posix()}))
    assert landsat_qa(item, tmp_path / "banten") == original
    receipt.write_bytes(pipeline.encode(original | {"uri": uri, "path": (tmp_path / "wrong.tif").as_posix()}))
    with pytest.raises(ValueError, match="PATH_MISMATCH"):
        landsat_qa(item, tmp_path / "banten")
