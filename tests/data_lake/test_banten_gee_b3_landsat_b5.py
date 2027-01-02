from http.client import HTTPMessage
from types import SimpleNamespace
from urllib.error import HTTPError

import numpy as np
import pytest
from rasterio.crs import CRS
from rasterio.transform import from_origin

from services.datahub import banten_gee_landsat_b3 as landsat
from services.datahub.banten_gee_b5 import crosswalk_summary, evidence_year
from services.datahub.sentinel.remote import TransferError


def test_landsat_native_utm_false_northing_is_grid_equivalent():
    chip_affine = from_origin(653925, 9278545, 30, 30)
    source = SimpleNamespace(crs=CRS.from_epsg(32648), transform=from_origin(653625, -721155, 30, 30),
                             res=(30, 30), width=100, height=100, count=1, dtypes=("uint16",))
    assert landsat.pixel_window(source, CRS.from_epsg(32748), chip_affine).flatten() == (10, 10, 36, 36)

    source.transform = from_origin(653625.5, -721155, 30, 30)
    with pytest.raises(ValueError, match="GRIDS_NOT_NATIVE_EQUIVALENT"):
        landsat.pixel_window(source, CRS.from_epsg(32748), chip_affine)


def test_landsat_masks_fill_saturation_and_shadow_before_compare():
    chip_shape = (landsat.CHIP_SIZE, landsat.CHIP_SIZE)
    gee = {name: np.full(chip_shape, 10000, "uint16") for name in landsat.BANDS}
    stac = {name: pixels.copy() for name, pixels in gee.items()}
    for side in (gee, stac):
        side["QA_PIXEL"] = np.zeros(chip_shape, "uint16")
        side["QA_RADSAT"] = np.zeros(chip_shape, "uint16")
        side["QA_PIXEL"][0, 0] = 1 << 4
        side["QA_RADSAT"][1, 0] = 1 << 5
        side["SR_B2"][2, 0] = 0
    stac["SR_B2"][0, 0] = 9001
    stac["SR_B2"][1, 0] = 9001
    stac["SR_B2"][4, 0] = 9998
    stats = landsat.compare(gee, stac, CRS.from_epsg(32748), from_origin(653925, 9278545, 30, 30))
    assert stats["common_clear_native_pixels"] == landsat.CHIP_SIZE**2 - 3
    assert stats["clear_mask_disagreements"] == 0
    assert stats["reflectance"]["SR_B2"]["native_max_abs_reflectance_difference"] == pytest.approx(2 * landsat.SCALE)
    assert stats["reflectance"]["SR_B3"]["native_max_abs_reflectance_difference"] == 0


def test_landsat_http_429_stops_all_transfers():
    remote = landsat.BoundedPlanetaryComputer()
    attempts = []

    def error(request, timeout):
        attempts.append(request.full_url)
        raise HTTPError(request.full_url, 429, "rate limited", HTTPMessage(), None)

    remote.opener = SimpleNamespace(open=error)
    with pytest.raises(TransferError, match="HTTP_429"):
        remote.request("GET", landsat.ITEM_URL, {}, 1024)
    with pytest.raises(TransferError, match="READ_POLICY_OR_CAP"):
        remote.request("GET", landsat.TOKEN_URL, {}, 1024)
    assert attempts == [landsat.ITEM_URL]
    assert remote.body_bytes == 0


def test_landsat_existing_transfer_is_charged_against_shared_cap():
    remote = landsat.BoundedPlanetaryComputer(prior_bytes=landsat.BYTE_CAP - 25)
    with pytest.raises(TransferError, match="READ_POLICY_OR_CAP"):
        remote.request("GET", landsat.ITEM_URL, {}, 26)
    assert not remote.events


def test_worldcover_crosswalk_excludes_unmapped_and_blocks_other_years():
    pairs = np.zeros((256, 256), dtype=np.int64)
    pairs[2, 10] = 10
    pairs[2, 40] = 2
    pairs[4, 90] = 8
    stats = crosswalk_summary(pairs)
    assert stats["semantically_mapped_pixels"] == 12
    assert stats["common_thematic_excluded_pixels"] == 8
    assert stats["overall_map_agreement_pct"] == pytest.approx(100 * 10 / 12)
    assert stats["esri_unmapped_codes"] == [4]
    assert stats["worldcover_unmapped_codes"] == [90]
    with pytest.raises(ValueError, match="REFERENCE_YEAR_MISMATCH"):
        evidence_year(2020, 2021, "WORLDCOVER")
