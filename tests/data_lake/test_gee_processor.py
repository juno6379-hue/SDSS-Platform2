from contextlib import ExitStack

import numpy as np
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from shapely.geometry import box

from services.datahub.collection_sources import CollectionBlocked
from services.datahub.gee_processor import (
    EQUAL_AREA,
    candidate_core,
    index_cube,
    native_reflectance,
    source_grid,
    warp_array,
    write_cog,
)
from services.lcluc.annual_rasters import equal_area_grid


def fixture_band(stack, data, origin, mask=None):
    mem = stack.enter_context(MemoryFile())
    with mem.open(driver="GTiff", crs=EQUAL_AREA, transform=origin, count=1,
                  dtype=data.dtype, width=data.shape[1], height=data.shape[0]) as output:
        output.write(data, 1)
        if mask is not None:
            output.write_mask(np.asarray(mask, dtype="uint8") * 255)
    return stack.enter_context(mem.open())


def test_native_masks_before_interpolation_preserve_negative_reflectance_and_zero_qa():
    grid = from_origin(0, 60, 30, 30)
    dn = np.array([[1000, 60_000], [20_000, 10_000]], dtype="uint16")
    with ExitStack() as stack:
        sr = fixture_band(stack, dn, grid, [[1, 1], [1, 0]])
        qa = fixture_band(stack, np.array([[0, 8], [0, 0]], dtype="uint16"), grid)
        sat = fixture_band(stack, np.array([[0, 0], [1 << 1, 0]], dtype="uint16"), grid)
        data, physical, valid = native_reflectance("landsat", sr, qa, sat, 0.0000275, -0.2)
        assert physical.sum() == 3
        assert valid.sum() == 1
        assert data[0, 0] == pytest.approx(-0.1725)
        assert np.isnan(data[0, 1]) and np.isnan(data[1]).all()
        assert warp_array(valid.astype("uint8"), source_grid(sr), source_grid(sr), 0).sum() == 1


def test_sentinel_20m_cloud_mask_projects_to_each_native_10m_pixel():
    with ExitStack() as stack:
        sr = fixture_band(stack, np.full((4, 4), 2500, dtype="uint16"), from_origin(0, 40, 10, 10))
        scl = fixture_band(stack, np.array([[4, 8], [6, 3]], dtype="uint8"), from_origin(0, 40, 20, 20))
        pixels, _, valid = native_reflectance("sentinel-2", sr, scl, None, 0.0001, 0.0)
        assert valid.sum() == 8
        np.testing.assert_allclose(pixels[:, :2], 0.25)
        assert np.isnan(pixels[:, 2:]).all()


def test_index_mask_zero_denominator_and_cog_roundtrip(tmp_path):
    cube = np.zeros((6, 1, 2), dtype="float32")
    cube[:, :, 1] = np.array([0.10, 0.20, 0.20, 0.60, 0.30, 0.40])[:, None]
    indices = index_cube(cube)
    assert np.isnan(indices[0, 0, 0])
    assert indices[0, 0, 1] == pytest.approx(0.5)
    assert indices[1, 0, 1] == pytest.approx(2.5 * 0.4 / (0.6 + 6 * 0.2 - 7.5 * 0.1 + 1))
    grid = equal_area_grid(box(0, 0, 60, 30), 30)
    output = tmp_path / "test.tif"
    sealed = write_cog(output, tmp_path, grid, indices[0], ("NDVI",), np.nan)
    assert sealed.local(tmp_path) == output
    with MemoryFile(output.read_bytes()) as memory, memory.open() as reopened:
        assert reopened.read(1, masked=True).mask[0, 0]
        assert reopened.read(1)[0, 1] == pytest.approx(0.5)


def test_adjacent_100m_sources_do_not_repeat_30m_core_cells():
    with ExitStack() as stack:
        held = fixture_band(stack, np.zeros((2, 3), dtype="uint8"), from_origin(0, 200, 100, 100))
        area = box(0, 0, 300, 200)
        first, geo1, _ = candidate_core({"support_window": [0, 0, 1, 2]}, held, area, [], 30)
        second, geo2, _ = candidate_core({"support_window": [1, 0, 1, 2]}, held, area, [first], 30)
        assert geo1.intersection(geo2).area == 0
        with pytest.raises(CollectionBlocked, match="OVERLAPPING_TILES"):
            candidate_core({"support_window": [0, 0, 2, 2]}, held, area, [first, second], 30)
