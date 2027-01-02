"""Regression checks for native-product QC gates using synthetic pixels."""

import numpy as np
import pytest

from services.datahub.collection_sources import CollectionBlocked
from services.datahub.gee_native_product_qc import (
    check_elevation,
    check_radar,
    check_surface_water,
    check_temperature,
)


def pixels(values, *, mask=False, grid="native"):
    return np.ma.array([values], mask=mask), {"grid": grid}


def test_landsat_temperature_uses_paired_qa_and_scale():
    bands = {
        "st-b10": pixels([45000, 45000, 45000, 45000, 0, 44500], mask=[[0, 0, 0, 0, 0, 1]]),
        "st-qa": pixels([325, 600, 450, 510, 0, 510]),
        "qa-pixel": pixels([0, 1 << 3, 0, 0, 0, 0]),
        "qa-radsat": pixels([1 << 2, 0, 1 << 11, 0, 0, 0]),
    }
    result = check_temperature(bands, {"PROCESSING_LEVEL": "L2SP"})
    assert result["status"] == "PASS"
    assert result["source_common_valid_pixels"] == 5
    assert result["qa_rejected_pixels"] == 2
    assert result["temperature"]["count"] == 2
    assert result["temperature"]["min"] == pytest.approx(29.6609)
    assert result["uncertainty"]["min"] == pytest.approx(3.25)


def test_landsat_l2sr_is_rejected_without_using_temperature_pixels():
    with pytest.raises(CollectionBlocked, match="GEE_LANDSAT_ST_L2SP_REQUIRED"):
        check_temperature({}, {"PROCESSING_LEVEL": "L2SR"})


def test_grd_uses_mean_in_power_domain_and_retains_native_angle_grid():
    bands = {"vv": pixels([-10.0, 0.0]), "vh": pixels([-20.0, -10.0]),
             "angle": pixels([34.0], grid="coarse_angle")}
    properties = {"instrumentMode": "IW", "transmitterReceiverPolarisation": ["VV", "VH"],
                  "orbitProperties_pass": "ASCENDING", "relativeOrbitNumber_start": 98,
                  "resolution_meters": 10}
    result = check_radar(bands, properties)
    assert result["vv_sigma0_linear"]["mean_unweighted_native_pixels"] == pytest.approx(0.55)
    assert result["incidence_angle_native_grid"]["count"] == 1
    assert result["insar_phase_available"] is False
    with pytest.raises(CollectionBlocked, match="GEE_NATIVE_QC_PAIR_GRID_MISMATCH"):
        check_radar(bands | {"vh": pixels([-15.0, -25.0], grid="different")}, properties)
    with pytest.raises(CollectionBlocked, match="GEE_GRD_IW_DUAL_POLARIZATION_ORBIT_REQUIRED"):
        check_radar(bands, properties | {"orbitProperties_pass": "UNKNOWN"})


def test_copernicus_preserves_provider_datum_and_known_fill_codes():
    bands = {"dem": pixels([-2.0, 25.0]), "hem": pixels([0.5, 4.0]),
             "edm": pixels([1, 13]), "flm": pixels([1, 101]), "wbm": pixels([0, 3])}
    result = check_elevation("gee-glo30", bands)
    assert result["elevation_kind"] == "DSM"
    assert result["source_vertical_datum"] == "EGM2008"
    assert result["elevation"]["min"] == -2
    assert result["flm_code_counts"] == {"1": 1, "101": 1}
    with pytest.raises(CollectionBlocked, match="GEE_DEM_MASK_CLASS_INVALID"):
        check_elevation("gee-glo30", bands | {"flm": pixels([10, 99])})


def test_jrc_masks_are_preserved_and_categorical_results_are_counts():
    bands = {"occurrence": pixels([20, 0], mask=[[0, 1]]),
             "recurrence": pixels([10, 20]), "seasonality": pixels([4, 12]),
             "transition": pixels([0, 2]), "max-extent": pixels([0, 1])}
    result = check_surface_water(bands)
    assert result["reference_period"] == [1984, 2021]
    assert result["occurrence"]["count"] == 1
    assert result["occurrence"]["min"] == 20
    assert result["max-extent"] == {"0": 1, "1": 1}
