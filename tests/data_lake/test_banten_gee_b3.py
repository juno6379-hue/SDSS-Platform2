import json
from contextlib import ExitStack
from types import SimpleNamespace

import numpy as np
import pytest
from affine import Affine
from rasterio.io import MemoryFile
from shapely.geometry import box

from services.datahub import banten_gee_b3 as b3
from services.datahub.sentinel.remote import TransferError


def test_pixel_stats_only_include_joint_clear_pixels():
    gee = np.array([[0.1, 0.4], [np.nan, 0.8]])
    stac = np.array([[0.1, 0.2], [0.9, 0.4]])
    report = b3.compare_pixels(gee, stac, np.array([[True, True], [True, False]]))
    assert report["cells"] == 2
    assert report["bias_gee_minus_stac"] == pytest.approx(0.1)
    assert report["mae"] == pytest.approx(0.1)
    assert report["rmse"] == pytest.approx(np.sqrt(0.02))
    assert report["within_one_dn"] == 1
    assert b3.compare_pixels(gee, stac, np.zeros((2, 2), bool))["rmse"] is None


def test_exact_identity_and_item_specific_offset_flag_are_required():
    held = {
        "name": "held-ee-asset", "startTime": "2022-07-03T03:19:48.635Z", "updateTime": "2022-07-04T00:00:00Z",
        "properties": {
            "PRODUCT_ID": b3.PRODUCT_ID, "PROCESSING_BASELINE": "04.00", "MGRS_TILE": "48MXU",
            **{f"BOA_ADD_OFFSET_{band}": -1000 for band in b3.BAND_KEYS if band != "SCL"},
        },
    }
    item = {
        "id": b3.ITEM_ID, "collection": "sentinel-2-l2a",
        "properties": {
            "datetime": held["startTime"], "s2:product_uri": f"{b3.PRODUCT_ID}.SAFE", "s2:processing_baseline": "04.00",
            "platform": "sentinel-2b", "earthsearch:boa_offset_applied": True,
        },
        "assets": {
            key: {"href": b3.ASSET_URLS[band], "raster:bands": [{
                "nodata": 0, "spatial_resolution": b3.METERS[band],
                **({"data_type": "uint8"} if band == "SCL" else
                   {"data_type": "uint16", "scale": b3.SCALE, "offset": -0.1}),
            }]} for band, key in b3.BAND_KEYS.items()
        },
    }
    assert b3.parse_item(json.dumps(item).encode(), held)["product_id"] == b3.PRODUCT_ID
    item["properties"]["earthsearch:boa_offset_applied"] = False
    with pytest.raises(ValueError, match="B3_EXACT_PRODUCER_SCENE_MISMATCH"):
        b3.parse_item(json.dumps(item).encode(), held)
    item["properties"]["earthsearch:boa_offset_applied"] = True
    item["properties"]["s2:product_uri"] = b3.PRODUCT_ID.replace("N0400", "N0510") + ".SAFE"
    with pytest.raises(ValueError, match="B3_EXACT_PRODUCER_SCENE_MISMATCH"):
        b3.parse_item(json.dumps(item).encode(), held)


def test_native_mask_excludes_cloud_and_counterfactual_detects_double_offset():
    target = {"width": 4, "height": 4, "transform": Affine(100, 0, 0, 0, -100, 400), "crs": "EPSG:6933"}
    with ExitStack() as stack:
        gee = {}
        stac = {}
        for band, resolution in b3.METERS.items():
            width = 400 // resolution
            qa = band == "SCL"
            for provider in (gee, stac):
                memory = stack.enter_context(MemoryFile())
                grid = Affine(resolution, 0, 0, 0, -resolution, 400)
                with memory.open(driver="GTiff", count=1, width=width, height=width, transform=grid, crs=target["crs"],
                                 dtype="uint8" if qa else "uint16", nodata=0) as file:
                    values = np.full((width, width), 4 if qa else 3210, dtype=file.dtypes[0])
                    if qa and provider is gee:
                        values[:width // 2, :width // 2] = 9
                    file.write(values, 1)
                provider[band] = stack.enter_context(memory.open())
        report = b3.compare_sources(gee, stac, target, box(0, 0, 400, 400))
    assert report["inside_cells"] == 16
    assert report["joint_clear_cells"] == 12
    assert report["gee_by_stac_support_counts"] == [[0, 0, 0], [0, 0, 4], [0, 0, 12]]
    assert report["reflectance_100m"]["B4"]["rmse"] == pytest.approx(0.0)
    alternative = report["stac_declared_offset_counterfactual_100m"]["B4"]
    assert alternative["bias_gee_minus_stac"] == pytest.approx(0.1)
    assert report["reflectance_native"]["B4"]["cells"] == 1200
    assert report["reflectance_native"]["B11"]["cells"] == 300


@pytest.mark.parametrize("url,headers,limit", [
    ("https://example.com/a", {"Range": "bytes=0-7"}, 8),
    (b3.ASSET_URLS["B4"], {}, 8),
    (b3.ASSET_URLS["B4"], {"Range": "bytes=0-7", "If-Match": '"' + "0" * 32 + '"'}, 8),
])
def test_no_other_hosts_and_no_whole_cog_read(url, headers, limit):
    remote = b3.PublicCogTransport()
    remote.sizes[b3.ASSET_URLS["B4"]] = 8
    with pytest.raises(TransferError, match="B3_PUBLIC_IO_POLICY_OR_CAP"):
        remote.request("GET", url, headers, limit)
    assert remote.stopped and remote.body_bytes == 0 and not remote.events


def test_http_200_from_valid_range_is_rejected_before_body_read():
    class Reply:
        status = 200
        headers = {"Content-Length": "1000"}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read1(self, _):
            pytest.fail("A full-object response may not be read")

    remote = b3.PublicCogTransport()
    remote.opener = SimpleNamespace(open=lambda *a, **kw: Reply())
    url = b3.ASSET_URLS["B4"]
    remote.sizes[url] = 1000
    with pytest.raises(TransferError, match="B3_UNEXPECTED_STATUS_NO_BODY_READ"):
        remote.request("GET", url, {"Range": "bytes=20-25", "If-Match": '"' + "0" * 32 + '"'}, 6)
    assert remote.stopped and remote.body_bytes == 0 and remote.events[0]["status"] == 200
