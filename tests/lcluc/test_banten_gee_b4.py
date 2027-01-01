from contextlib import ExitStack

import numpy as np
import pytest
import rasterio
from rasterio.transform import Affine, from_origin
from rasterio.windows import Window
from rasterio.windows import transform as window_transform

from services.datahub.collection_pipeline import pin
from services.lcluc.banten_gee_b4 import grid_window, measure, transitions, validate_masks
from services.lcluc.banten_optical_intake import S2, sample_stack


def test_same_grid_support_transition_is_reversible():
    inside = np.array([[0, 1, 1, 1, 1, 1, 1]], dtype=bool)
    before_physical = np.array([[0, 1, 1, 1, 0, 0, 0]], dtype=bool)
    before_clear = np.array([[0, 1, 0, 0, 0, 0, 0]], dtype=bool)
    after_physical = np.array([[0, 1, 1, 1, 0, 1, 1]], dtype=bool)
    after_clear = np.array([[0, 1, 1, 0, 0, 1, 0]], dtype=bool)

    codes = transitions(inside, before_physical, before_clear, after_physical, after_clear)
    assert codes.tolist() == [[0, 1, 2, 3, 4, 5, 6]]
    assert np.array_equal(codes > 0, inside)
    assert np.array_equal(np.isin(codes, [1, 2, 3]), before_physical)
    assert np.array_equal(codes == 1, before_clear)
    assert np.array_equal(np.isin(codes, [1, 2, 3, 5, 6]), after_physical)
    assert np.array_equal(np.isin(codes, [1, 2, 5]), after_clear)
    after = measure(inside, after_physical, after_clear)
    assert (after["physical_cells"], after["valid_cells"], after["qa_gap_cells"], after["no_physical_cells"]) == (
        5, 3, 2, 1,
    )
    assert after["gap_cells"] == 3


@pytest.mark.parametrize(
    ("physical", "clear"),
    [([1, 0], [0, 0]), ([0, 0], [0, 1]), ([0, 2], [0, 0])],
)
def test_mask_validation_rejects_outside_qa_without_physical_and_nonbinary(physical, clear):
    with pytest.raises(ValueError, match="B4_INVALID_MASK_DOMAIN_OR_SUBSET"):
        validate_masks(np.array([0, 1]), np.array(physical), np.array(clear))


def test_patch_cannot_move_existing_or_clear_pixels_out_of_audit():
    inside = np.array([[True, True]])
    before_clear = np.array([[True, False]])
    with pytest.raises(ValueError, match="B4_BASELINE_SUPPORT_REGRESSION"):
        transitions(inside, inside, before_clear, inside, np.array([[False, True]]))


def test_window_must_land_on_same_cell_and_stay_inside_raster_array():
    grid = {"transform": from_origin(1000, 2000, 100, 100), "width": 14, "height": 10}
    window = Window(3, 5, 6, 4)
    transform = window_transform(window, grid["transform"])
    assert grid_window(grid, transform, 6, 4) == window.toslices()
    for other, width, height in (
        (transform * Affine.translation(0.2, 0), 6, 4),
        (transform * Affine.rotation(30), 6, 4),
        (transform, 20, 4),
    ):
        with pytest.raises(ValueError, match="B4_AUGMENTATION_GRID_NOT_A_NATIVE_WINDOW"):
            grid_window(grid, other, width, height)


def test_optical_arrays_read_from_explicit_archive_root(tmp_path):
    def asset(name, value, resolution):
        shape = (100 // resolution, 100 // resolution)
        path = tmp_path / f"{name}.tif"
        with rasterio.open(
            path, "w", driver="GTiff", count=1, width=shape[1], height=shape[0],
            crs="EPSG:6933", transform=from_origin(0, 100, resolution, resolution), dtype="uint16", nodata=0,
        ) as raster:
            raster.write(np.full(shape, value, dtype=np.uint16), 1)
        return pin(path, tmp_path)

    sources = {band: asset(band, 3000, 10 if i < 4 else 20) for i, band in enumerate(S2)}
    sources["scl"] = asset("scl", 4, 20)
    grid = {"crs": "EPSG:6933", "transform": from_origin(0, 100, 100, 100), "width": 1, "height": 1}
    with ExitStack() as stack:
        values, present, clear = sample_stack(stack, {"assets": sources}, grid, "sentinel-2", S2, root=tmp_path)
    assert np.asarray(values).ravel().tolist() == [3000] * 6
    assert present.tolist() == clear.tolist() == [[True]]
