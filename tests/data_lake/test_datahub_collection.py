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


def test_earth_engine_catalog_profiles_and_refresh_are_bounded(tmp_path):
    from services.datahub.earth_engine_collector import profile_for
    from services.datahub.earth_engine_profiles import PROFILES, refresh_window

    app = FastAPI()
    mount_collection(app, SimpleNamespace(root=tmp_path))
    client = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 12345))
    base = "/api/v1/datahub/collection"
    response = client.get(base + "/earth-engine-catalog").json()
    assert response["region"] == "banten"
    assert not response["recurring_jobs_started"]
    assert len(response["products"]) == len(PROFILES) + 1
    assert response["products"][-1]["blocker"] == "EARTH_ENGINE_CUSTOM_PROFILE_REQUIRED"
    assert refresh_window("gee-era5-hourly", date(2027, 1, 2))["start"] == "2027-01-01"
    assert refresh_window("gee-worldcover-2021", date(2027, 1, 2))["end"] == "2021-12-31"
    assert profile_for("gee-mapbiomas-4-1", 2020).bands == ("classification_2020",)
    assert client.get(base + "/earth-engine-refresh", params={"source": "gee-srtm"}).json()["execution_started"] is False
    assert client.get(base + "/earth-engine-refresh", params={"source": "not-a-source"}).status_code == 404


def test_earth_engine_mixed_resolution_worldcover_and_masked_zero(tmp_path):
    import numpy as np
    import rasterio
    from affine import Affine
    from rasterio.crs import CRS

    from services.datahub.earth_engine_collector import band_arrays, native_windows, normalize_bands
    from services.datahub.earth_engine_profiles import PROFILES

    grid = {"crsCode": "SR-ORG:6974", "dimensions": {"width": 2, "height": 2},
            "affineTransform": {"scaleX": 250, "shearX": 0, "translateX": 11732000,
                                "shearY": 0, "scaleY": -250, "translateY": -685000}}
    raw, validity = tmp_path / "source.tif", tmp_path / "validity.tif"
    for path, values in ((raw, [[0, 5], [3, 10]]), (validity, [[1, 0], [1, 1]])):
        with rasterio.open(path, "w", driver="GTiff", count=1, dtype="uint16", width=2, height=2,
                           crs=CRS.from_string("+proj=sinu +datum=WGS84 +units=m +no_defs"),
                           transform=Affine(250, 0, 11732000, 0, -250, -685000)) as target:
            target.write(np.array(values, dtype="uint16"), 1)
    group = {"bands": ["NDVI"], "precisions": ["INT"], "grid": grid}
    profile, values, masks = band_arrays(raw, validity, group)
    stats, outputs = normalize_bands(tmp_path, tmp_path, "example", group, profile, values, masks)
    assert stats[0]["valid_pixels"] == 3
    with rasterio.open(tmp_path / outputs["example-ndvi"]["path"]) as reader:
        masked = reader.read(1, masked=True)
        assert not masked.mask[0, 0] and masked[0, 0] == 0
        assert masked.mask[0, 1]
        assert "+R=6371007.181" in reader.crs.to_proj4()

    requested = []
    for role in PROFILES["gee-sentinel-2-l2a"].bands:
        resolution = 20 if role in {"B11", "B12", "SCL"} else 10
        requested.append({"id": role, "dataType": {"precision": "INT"}, "grid": {
            "crsCode": "EPSG:32748", "dimensions": {"width": 30000, "height": 20000},
            "affineTransform": {"scaleX": resolution, "scaleY": -resolution,
                                "translateX": 600000, "translateY": 9400000},
        }})
    groups = native_windows({"bands": requested}, PROFILES["gee-sentinel-2-l2a"], (106.133, -6.147, 106.143, -6.137))
    assert [g["grid"]["affineTransform"]["scaleX"] for g in groups] == [10, 20]
    assert groups[1]["bands"] == ["B11", "B12", "SCL"]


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
    assets = dict.fromkeys(("lwir11", "qa", "qa_pixel", "qa_radsat", "cdist"), {"href": "fixture"})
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
