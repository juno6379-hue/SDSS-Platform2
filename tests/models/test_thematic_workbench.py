from pathlib import Path

import numpy as np
import pytest

from services.models.thematic_catalog import RECIPES, browse_cards
from services.models.thematic_workbench import numeric_values


def write_tif(path: Path, data, mask=None):
    rasterio = pytest.importorskip("rasterio")
    from rasterio.transform import from_origin

    with rasterio.open(
        path, "w", driver="GTiff", width=2, height=2, count=1,
        crs="EPSG:4326", transform=from_origin(105, -6, .01, .01), dtype=data.dtype,
    ) as target:
        target.write(data, 1)
        if mask is not None:
            target.write_mask(mask)


def test_registered_theme_layers_are_distinct_from_model_readiness():
    cards = browse_cards({"daily-rainfall": {"result_id": "stored", "title": "observed"}})
    assert len(cards["themes"]) == 6 and len(cards["specialties"]) == 10
    assert next(row for row in cards["themes"] if row["id"] == "climate")["results"][0]["result_id"] == "stored"
    assert all(row["model_status"] == "BLOCKED" for group in cards.values() for row in group)
    assert not next(row for row in cards["specialties"] if row["id"] == "policy-scenario")["results"]


def test_zero_rain_is_valid_and_missing_cell_stays_masked(tmp_path):
    rasterio = pytest.importorskip("rasterio")
    from shapely.geometry import box

    path = tmp_path / "rain.tif"
    write_tif(path, np.array([[0, 3], [0, -1]], np.float32), np.array([[255, 255], [0, 255]], np.uint8))
    with rasterio.open(path) as reader:
        values, _ = numeric_values(reader, [path], RECIPES["daily-rainfall"], box(105, -6.02, 105.02, -6))
    np.testing.assert_equal(values, [[0.0, 3.0], [np.nan, np.nan]])


def test_native_ndvi_is_scaled_with_good_quality_only(tmp_path):
    rasterio = pytest.importorskip("rasterio")
    from shapely.geometry import box

    path, qa = tmp_path / "ndvi.tif", tmp_path / "quality.tif"
    write_tif(path, np.array([[3000, 8500], [5000, 6500]], np.int16))
    write_tif(qa, np.array([[0, 1], [0, 3]], np.uint8))
    with rasterio.open(path) as reader:
        values, _ = numeric_values(reader, [path, qa], RECIPES["vegetation-ndvi"], box(105, -6.02, 105.02, -6))
    np.testing.assert_allclose(values, [[.3, np.nan], [.5, np.nan]], atol=1e-6)
