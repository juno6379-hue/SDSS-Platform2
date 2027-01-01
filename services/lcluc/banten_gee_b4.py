"""Audit immutable Banten before/after Sentinel-2 support on the registered grid."""

from __future__ import annotations

import argparse
import json
from contextlib import ExitStack
from datetime import datetime
from math import ceil
from pathlib import Path

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.features import geometry_mask
from rasterio.transform import array_bounds
from rasterio.windows import Window
from shapely.geometry import mapping
from shapely.ops import transform

from services.datahub.collection_pipeline import checkpoint, encode, pin, utcnow
from services.datahub.gee_processor import (
    ProcessedInput,
    native_reflectance,
    source_grid,
    warp_array,
    write_cog,
)
from services.lcluc.annual_inputs import Pin
from services.lcluc.annual_rasters import equal_area_grid
from services.lcluc.banten_optical_intake import S2
from services.lcluc.banten_sentinel_gaps import (
    STAGING,
    WEST_NATIVE,
    YEARS,
    safe_pin,
    west_supplement,
)
from services.lcluc.optical_quality import QA_VERSION
from services.lcluc.province_optical_plan import PROJECT, SNAPSHOT_SHA256, SOURCE, boundary

GRID_M = 100
AUDIT_SCHEMA = "sdss-banten-gee-b4-audit/1"
SUPPORT_NAME = "coverage-100m.tif"
HELD_SAMPLE_ROOT = Path("data/raw/explorer/banten-2020-2025/sentinel-2")
LEGEND = {
    0: ("OUTSIDE", (0, 0, 0, 0)),
    1: ("CLEAR_BOTH", (32, 126, 99, 255)),
    2: ("QA_GAP_RECOVERED", (22, 197, 128, 255)),
    3: ("REMAINING_QA_GAP", (247, 153, 49, 255)),
    4: ("REMAINING_NO_PHYSICAL_SUPPORT", (172, 49, 78, 255)),
    5: ("NO_SUPPORT_RECOVERED_CLEAR", (29, 177, 214, 255)),
    6: ("NO_SUPPORT_RECOVERED_PHYSICAL_ONLY", (160, 112, 187, 255)),
}


def read_json(path):
    return json.loads(path.read_bytes())


def validate_masks(inside, physical, clear):
    if (
        inside.shape != physical.shape or inside.shape != clear.shape
        or any(np.any((mask != 0) & (mask != 1)) for mask in (inside, physical, clear))
        or np.any((physical != 0) & (inside == 0))
        or np.any((clear != 0) & (physical == 0))
    ):
        raise ValueError("B4_INVALID_MASK_DOMAIN_OR_SUBSET")


def measure(inside, physical, clear):
    validate_masks(inside, physical, clear)
    total = int(np.count_nonzero(inside))
    if total == 0:
        raise ValueError("B4_EMPTY_AUDIT_AOI")
    physical_cells = int(np.count_nonzero(physical))
    valid_cells = int(np.count_nonzero(clear))
    return {
        "physical_cells": physical_cells, "valid_cells": valid_cells, "gap_cells": total - valid_cells,
        "qa_gap_cells": physical_cells - valid_cells, "no_physical_cells": total - physical_cells,
        "physical_fraction": physical_cells / total, "valid_fraction": valid_cells / total,
        "meets_annual_coverage_gate": physical_cells >= ceil(total * 0.95) and valid_cells >= ceil(total * 0.8),
    }


def transitions(inside, before_physical, before_clear, after_physical, after_clear):
    validate_masks(inside, before_physical, before_clear)
    validate_masks(inside, after_physical, after_clear)
    if np.any(before_physical & ~after_physical) or np.any(before_clear & ~after_clear):
        raise ValueError("B4_BASELINE_SUPPORT_REGRESSION")
    output = np.zeros(inside.shape, dtype=np.uint8)
    output[inside] = 4
    output[before_physical] = 3
    output[after_physical & ~before_physical] = 6
    output[after_clear & ~before_physical] = 5
    output[after_clear & before_physical] = 2
    output[before_clear] = 1
    return output


def read_baseline(root, year, official_grid, province):
    meta_path = root / STAGING / str(year) / "receipt.json"
    baseline = read_json(meta_path)
    if (
        (baseline["sensor"], baseline["year"], baseline["boundary_sha256"]) !=
        ("sentinel-2", year, SNAPSHOT_SHA256)
        or baseline["qa_policy"] != QA_VERSION or baseline["resolution_m"] != GRID_M
    ):
        raise ValueError("B4_BASELINE_SCOPE_MISMATCH")
    support = baseline["mosaics"]["support"]
    path = safe_pin(support, root)
    with rasterio.open(path) as raster:
        grid = {"crs": raster.crs, "transform": raster.transform, "width": raster.width, "height": raster.height}
        if (
            raster.crs != CRS.from_epsg(6933) or raster.count != 4 or
            any(grid[key] != official_grid[key] for key in ("transform", "width", "height"))
        ):
            raise ValueError("B4_BASELINE_GRID_MISMATCH")
        inside, physical, clear, visits = raster.read()
    official_aoi = geometry_mask([mapping(province)], inside.shape, grid["transform"], invert=True)
    if not np.array_equal(inside, official_aoi) or not np.array_equal(visits > 0, clear):
        raise ValueError("B4_BASELINE_GEOMETRY_OR_VISIT_COUNTS_MISMATCH")
    counts = measure(inside, physical, clear)
    if (
        int(inside.sum()) != baseline["aoi_pixels"] or counts["physical_cells"] != baseline["physical_pixels"]
        or counts["valid_cells"] != baseline["clear_pixels"]
    ):
        raise ValueError("B4_BASELINE_COUNTS_MISMATCH")
    return grid, tuple(np.asarray(x, dtype=bool) for x in (inside, physical, clear)), {
        "report_pin": pin(meta_path, root),
        "support_pin": support,
        "upstream_scene_count": baseline["scene_count"],
        "upstream_scenes": [
            {"scene": scene, "acquired_at": record["observed_at"], "scene_receipt_sha256": record["receipt"]["sha256"]}
            for scene, record in sorted(baseline["native_receipts"].items())
        ],
    }


def grid_window(grid, transform_, width, height):
    col, row = (~grid["transform"]) * (transform_.c, transform_.f)
    col_offset, row_offset = round(col), round(row)
    window = Window(col_offset, row_offset, width, height)
    expected = rasterio.windows.transform(window, grid["transform"])
    if (
        width < 1 or height < 1 or col_offset < 0 or row_offset < 0
        or col_offset + width > grid["width"] or row_offset + height > grid["height"]
        or not transform_.almost_equals(expected, precision=1e-7)
    ):
        raise ValueError("B4_AUGMENTATION_GRID_NOT_A_NATIVE_WINDOW")
    return window.toslices()


def add_gee(root, manifest_pin, year, grid, inside, baseline_clear, physical, clear, support_sha):
    manifest_path = manifest_pin.local(root)
    processed = ProcessedInput.model_validate_json(manifest_path.read_bytes())
    if (
        (processed.sensor, processed.year, processed.boundary_sha256) != ("sentinel-2", year, SNAPSHOT_SHA256)
        or processed.source_support_sha256 != support_sha or processed.qa_policy != QA_VERSION
    ):
        raise ValueError("B4_PROCESSOR_NOT_BOUND_TO_BASELINE")
    processor_receipt = read_json(manifest_path.with_name("receipt.json"))
    if (
        processor_receipt["manifest"] != pin(manifest_path, manifest_path.parent)
        or processor_receipt["qc"]["status"] != "PASS_TILE_SCOPE" or processor_receipt["grid_m"] != GRID_M
        or processor_receipt["plan_id"] != processed.source_plan_id
    ):
        raise ValueError("B4_PROCESSOR_RECEIPT_MISMATCH")
    raw_root = root / "data/staging/datahub-collection" / processed.source_plan_id
    raw_path = raw_root / "receipt.json"
    raw_pin = pin(raw_path, root)
    raw = read_json(raw_path)
    if (
        raw_pin["sha256"] != processed.source_receipt_sha256 or raw["boundary_sha256"] != SNAPSHOT_SHA256
        or raw["plan_id"] != processed.source_plan_id
        or raw["status"] not in ("STAGING_VALIDATED", "REGISTERED_PRIVATE") or raw["qc"]["status"] != "PASS"
    ):
        raise ValueError("B4_GEE_SOURCE_RECEIPT_MISMATCH")
    used = []
    audit_support = np.zeros(inside.shape, dtype=bool)
    cursor_clear = clear.copy()
    cursor_physical = physical.copy()
    for tile in processed.tiles:
        path = tile.assets["support"].local(manifest_path.parent)
        if tile.observed_at.year != year or tile.grid.pixel_m != GRID_M:
            raise ValueError("B4_GEE_TIME_OR_RESOLUTION_MISMATCH")
        with rasterio.open(path) as raster:
            if (
                raster.crs != grid["crs"] or raster.transform[:6] != tile.grid.affine
                or (raster.width, raster.height) != (tile.grid.width, tile.grid.height)
                or raster.count != 3 or raster.descriptions != (
                    "cell_status", "physical_observations", "valid_observations"
                )
            ):
                raise ValueError("B4_GEE_SUPPORT_CONTRACT_MISMATCH")
            extent = grid_window(grid, raster.transform, raster.width, raster.height)
            status, present, qa = raster.read()
            target_grid = source_grid(raster)
        in_tile = status != 0
        validate_masks(in_tile, present, qa)
        if (
            np.any(in_tile & ~inside[extent]) or audit_support[extent].any()
            or not np.array_equal(status, np.where(in_tile, 1 + present + qa, 0))
            or tuple(int(np.count_nonzero(mask)) for mask in (in_tile, present, qa)) != (
                tile.inside_cells, tile.physical_cells, tile.valid_cells
            )
            or int((qa.astype(bool) & ~baseline_clear[extent]).sum()) != tile.valid_cells_in_prior_gap
        ):
            raise ValueError("B4_GEE_AREA_QA_OR_PRIOR_GAP_MISMATCH")
        audit_support[extent] |= in_tile
        scl_pin = tile.source_pins["SCL"]
        with rasterio.open(scl_pin.local(raw_root)) as scl:
            if not scl.crs.is_projected or scl.count != 1 or scl.res != (20, 20):
                raise ValueError("B4_GEE_SCL_NATIVE_GRID_MISMATCH")
            observed = warp_array(scl.read(1, masked=True).filled(0), source_grid(scl), target_grid, 0) > 0
        if np.any(qa.astype(bool) & ~observed):
            raise ValueError("B4_GEE_CLEAR_OUTSIDE_OBSERVATION")
        present = present.astype(bool) & observed
        gained_physical = int((present.astype(bool) & ~cursor_physical[extent]).sum())
        gained_clear = int((qa.astype(bool) & ~cursor_clear[extent]).sum())
        cursor_physical[extent] |= present.astype(bool)
        cursor_clear[extent] |= qa.astype(bool)
        used.append({
            "tile": tile.tile, "scene": tile.source_asset, "source_revision": tile.source_revision,
            "acquired_at": tile.observed_at.isoformat(), "new_valid_cells": gained_clear,
            "new_physical_cells": gained_physical, "support_pin": tile.assets["support"].model_dump(),
            "native_scl_pin": scl_pin.model_dump(),
        })
    return cursor_physical, cursor_clear, {
        "processor_manifest_pin": manifest_pin.model_dump(), "source_receipt_pin": raw_pin,
        "processor_receipt_pin": pin(manifest_path.with_name("receipt.json"), root), "tiles": used,
    }


def add_held_neighbor(root, year, geographic_boundary, grid, inside, physical, clear):
    batch_path = root / WEST_NATIVE / "sentinel-2" / str(year) / "batch-complete.json"
    overlapping = west_supplement(root, year, geographic_boundary, grid, inside, physical, clear)
    batch = read_json(batch_path)
    receipts = {read_json(safe_pin(entry, root))["scene_id"]: entry["sha256"] for entry in batch["scenes"]}
    return {
        "archive_receipt_pin": pin(batch_path, root),
        "audited_complete_scenes": len(receipts),
        "overlapping_scenes": [row | {"scene_receipt_sha256": receipts[row["id"]]} for row in overlapping],
    }


def add_held_window(root, output, year, grid, inside, physical, clear, baseline):
    """Read the existing project scout window only when the original archive pins match."""
    report_path = root / HELD_SAMPLE_ROOT / str(year) / "receipt.json"
    if not report_path.is_file():
        return None
    report = read_json(report_path)
    item = read_json(safe_pin(report["stac"], root))
    if (
        report["scene"] != item["id"] or item["collection"] != "sentinel-2-l2a"
        or report["observed_at"] != item["properties"]["datetime"]
        or datetime.fromisoformat(report["observed_at"]).year != year
        or set(report["bands"]) != {*S2, "scl"}
    ):
        raise ValueError("B4_HELD_SAMPLE_PROVENANCE_MISMATCH")
    if report["scene"] in {row["scene"] for row in baseline["upstream_scenes"]}:
        return None
    support, valid = inside.copy(), inside.copy()
    asset_pins = {}
    with ExitStack() as stack:
        rasters = {}
        for name, raster_meta in report["bands"].items():
            if raster_meta["source"]["source_uri"] != item["assets"][name]["href"]:
                raise ValueError("B4_HELD_SAMPLE_STAC_ASSET_MISMATCH")
            asset = raster_meta["asset"]
            path = safe_pin(asset, root)
            raster = stack.enter_context(rasterio.open(path))
            spacing = 20 if name in ("scl", "swir16", "swir22") else 10
            if (
                not raster.crs.is_projected or raster.crs.to_string() != raster_meta["crs"] or raster.count != 1
                or raster.res != (spacing, spacing) or raster.nodata != 0
                or [raster.width, raster.height] != raster_meta["window"][2:]
                or raster.width * raster.height > 1024**2
            ):
                raise ValueError("B4_HELD_SAMPLE_NATIVE_GRID_MISMATCH")
            rasters[name] = raster
            asset_pins[name] = asset
        qa = rasters["scl"]
        observed = warp_array(qa.read(1), source_grid(qa), grid, 0) > 0
        support &= observed
        for name in S2:
            band = rasters[name]
            coefficients = report["bands"][name]["raster_bands"][0]
            if coefficients != item["assets"][name]["raster:bands"][0]:
                raise ValueError("B4_HELD_SAMPLE_STAC_RADIOMETRY_MISMATCH")
            _, present, accepted = native_reflectance(
                "sentinel-2", band, qa, None, coefficients["scale"], coefficients["offset"],
            )
            support &= warp_array(present.astype(np.uint8), source_grid(band), grid, 0).astype(bool)
            valid &= warp_array(accepted.astype(np.uint8), source_grid(band), grid, 0).astype(bool)
        valid &= support
    new_physical_cells, new_valid_cells = (int(np.count_nonzero(new & ~held)) for new, held in (
        (support, physical), (valid, clear),
    ))
    physical |= support
    clear |= valid
    support_pin = None
    if new_physical_cells or new_valid_cells:
        inside_sample = inside & observed
        status = np.where(inside_sample, 1 + support.astype(np.uint8) + valid.astype(np.uint8), 0).astype(np.uint8)
        bands = np.stack((status, support.astype(np.uint8), valid.astype(np.uint8)))
        support_path = output / str(year) / "held-stac-support-100m.tif"
        support_path.parent.mkdir(parents=True, exist_ok=True)
        support_pin = write_cog(support_path, output, grid, bands, (
            "cell_status", "physical_observations", "valid_observations",
        )).model_dump()
    return {
        "scene": report["scene"], "product_uri": item["properties"]["s2:product_uri"],
        "acquired_at": report["observed_at"], "scene_receipt_pin": pin(report_path, root),
        "stac_pin": report["stac"], "asset_pins": asset_pins, "window_valid_cells": int(valid.sum()),
        "new_physical_cells": new_physical_cells, "new_valid_cells": new_valid_cells,
        "audit_support_pin": support_pin,
    }


def write_coverage(output, grid, values):
    path = output / SUPPORT_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    with rasterio.open(tmp, "w", driver="GTiff", **grid, count=1, dtype="uint8", nodata=0,
                       tiled=True, compress="deflate") as dst:
        dst.write(values, 1)
        dst.set_band_description(1, "support_transition")
        dst.write_colormap(1, {i: color for i, (_, color) in LEGEND.items()})
    with rasterio.open(tmp) as dst:
        if not np.array_equal(dst.read(1), values):
            raise ValueError("B4_COVERAGE_READBACK_MISMATCH")
    tmp.replace(path)


def audit(root, output, manifest=None):
    geographic = boundary(root)
    epsg6933 = transform(PROJECT, geographic)
    audit_grid = equal_area_grid(epsg6933, GRID_M)
    years = []
    for year in YEARS:
        grid, (inside, before_physical, before_clear), baseline = read_baseline(root, year, audit_grid, epsg6933)
        physical, clear = before_physical.copy(), before_clear.copy()
        held = add_held_neighbor(root, year, geographic, grid, inside, physical, clear)
        sample = add_held_window(root, output, year, grid, inside, physical, clear, baseline)
        gee = None
        if year == 2022 and manifest is not None:
            physical, clear, gee = add_gee(
                root, manifest, year, grid, inside, before_clear, physical, clear, baseline["support_pin"]["sha256"],
            )
        before, after = measure(inside, before_physical, before_clear), measure(inside, physical, clear)
        aoi_cells = int(inside.sum())
        result_path = output / str(year)
        counts = transitions(inside, before_physical, before_clear, physical, clear)
        write_coverage(result_path, grid, counts)
        result = {
            "year": year, "aoi_cells": aoi_cells, "before": before, "after": after,
            "new_valid_cells": after["valid_cells"] - before["valid_cells"],
            "needed_valid_cells_for_80_pct": max(0, ceil(aoi_cells * 0.8) - after["valid_cells"]),
            "coverage_pin": pin(result_path / SUPPORT_NAME, output),
            "transition_counts": {str(i): int(np.count_nonzero(counts == i)) for i in LEGEND},
            "baseline": baseline, "west_java_held_audit": held, "held_stac_window_audit": sample,
            "gee_augmentation": gee,
            "grid": {
                "crs": "EPSG:6933", "pixel_m": GRID_M, "affine": list(grid["transform"][:6]),
                "width": grid["width"], "height": grid["height"],
                "bounds": list(array_bounds(grid["height"], grid["width"], grid["transform"])),
            },
        }
        years.append(result)
    summary = {
        "schema": AUDIT_SCHEMA, "checked_at": utcnow(), "boundary_sha256": SNAPSHOT_SHA256,
        "boundary_pin": pin(root / SOURCE, root), "region": "banten", "sensor": "sentinel-2",
        "scope": "ANNUAL_COVERAGE_SUPPORT_AUDIT", "verified_against_official_boundary": True,
        "composite_updated": False, "independent_accuracy": None,
        "pixel_download_bytes": 0, "gee_export_tasks_submitted": 0,
        "quality_definition": "Six optical bands and same-date native SCL prior to support-grid sampling.",
        "qa_gap_definition": "Coverage exists, but no same-year eligible observation in the audit input set.",
        "legend": {str(i): label for i, (label, _) in LEGEND.items()}, "years": years,
    }
    checkpoint(output / "summary.json", encode(summary))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--gee-review-relative", required=True)
    parser.add_argument("--gee-review-sha256", required=True)
    args = parser.parse_args()
    target = args.root.resolve()
    output = args.output.resolve()
    if output.is_relative_to(target) or output.exists():
        parser.error("Use a new audit directory outside the baseline workspace.")
    manifest_path = (target / args.gee_review_relative).resolve()
    manifest = Pin(path=args.gee_review_relative, bytes=manifest_path.stat().st_size, sha256=args.gee_review_sha256)
    summary = audit(target, output, manifest)
    print(json.dumps({
        "years": [
            {key: row[key] for key in ("year", "aoi_cells", "before", "after", "new_valid_cells", "needed_valid_cells_for_80_pct")}
            for row in summary["years"]
        ],
    }))


if __name__ == "__main__":
    main()
