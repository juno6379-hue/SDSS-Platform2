from types import SimpleNamespace

import numpy as np
from affine import Affine
from rasterio.windows import Window
from shapely.geometry import box

from services.datahub import banten_gee_export_plan as planner


def test_native_window_keeps_separate_int32_bands_on_their_grids(monkeypatch):
    native = [
        {"bands": list(names), "precisions": ["INT"] * len(names), "grid": {
            "crsCode": "EPSG:32748", "dimensions": {"width": width, "height": width},
            "affineTransform": dict(zip(planner.AFFINE, (size, 0, 600000, 0, -size, 9200000), strict=True)),
        }}
        for names, size, width in ((["B2", "B3", "B4", "B8"], 10, 10), (["B11", "B12", "SCL"], 20, 5))
    ]
    monkeypatch.setattr(planner, "native_windows", lambda *_args, **_kwargs: native)

    def project(source, target, *_coordinates, **_kwargs):
        if target == "EPSG:4326":
            return 105, -6, 105.001, -5.999
        return 600000, 9199900, 600100, 9200000

    monkeypatch.setattr(planner, "transform_bounds", project)
    candidate = SimpleNamespace(document={"name": "asset", "startTime": "2022-07-01T00:00:00Z",
                                           "updateTime": "2022-07-02T00:00:00Z", "properties": {"PRODUCT_ID": "id"}},
                                asset_sha256="a" * 64, cloud=20.0)
    polygon = box(104, -7, 106, -5)
    window = Window(0, 0, 1, 1)
    selected = planner.estimate_window(polygon, candidate, window, Affine(100, 0, 0, 0, -100, 0))
    selected["gap_cells_intersected"] = 1
    size = planner.totals([selected])
    assert [entry["native_resolution_m"] for entry in selected["tiles"]] == [10, 20]
    assert size["tasks"] == 2 and size["output_pixels"] == 125
    assert size["uncompressed_bytes"] == 1900
    assert size["recommended_single_attempt_byte_cap"] == 2375 + 2 * 1024**2
    assert size["recommended_byte_cap_with_one_complete_retry"] == 2 * size["recommended_single_attempt_byte_cap"]

    native[0]["grid"]["dimensions"]["width"] = 9
    assert planner.estimate_window(polygon, candidate, window, Affine(100, 0, 0, 0, -100, 0)) is None


def test_already_checked_same_scene_does_not_count_as_potential(monkeypatch):
    mask = np.ones((2, 2), dtype=bool)
    grid = planner.GapGrid(mask, ~mask, mask, Affine.identity(), {})
    preferred = planner.Candidate({"name": "a"}, "1" * 64, mask, mask, 0.0)
    alternative = planner.Candidate({"name": "b"}, "2" * 64, mask, ~mask, 50.0)
    monkeypatch.setattr(planner, "estimate_window", lambda _, candidate, *_args: {"asset_id": candidate.document["name"]})
    result = planner.screen_window(Window(0, 0, 2, 2), box(0, 0, 2, 2), grid, [preferred, alternative])
    assert result == {"asset_id": "b", "gap_cells_intersected": 4, "already_checked_same_scene_cells_in_window": 0}


def test_subdivision_keeps_audit_cells_disjoint_and_preserves_edges():
    windows = list(planner.subdivide(Window(20, 15, 51, 37)))
    array = np.zeros((60, 100), dtype=np.uint8)
    for window in windows:
        array[window.toslices()] += 1
    assert array.max() == 1
    assert array.sum() == 51 * 37
