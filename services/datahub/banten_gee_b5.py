"""Audit pinned Banten categorical references and compare the exact-year WorldCover pair."""

import argparse
import json
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
from rasterio import Affine
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform_geom
from rasterio.windows import Window, transform

from services.lcluc.banten_product_agreement import CROSSWALK, SOURCE, TILES
from services.lcluc.banten_sentinel_explorer import THEMATIC
from services.lcluc.province_esri import SNAPSHOT_SHA256, digest
from services.lcluc.province_esri import SOURCE as BOUNDARY_PATH

YEARS = tuple(range(2020, 2026))
ESRI_VERSION = "Esri / Impact Observatory v003"
WORLDCOVER_CODES = (10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100)
WORLD_CATALOGS = {2020: "ESA/WorldCover/v100", 2021: "ESA/WorldCover/v200"}
AREA_HA = 0.09


def evidence_year(expected, actual, source):
    if expected != actual:
        raise ValueError(f"REFERENCE_YEAR_MISMATCH_{source}")


def crosswalk_summary(pairs):
    left = np.zeros(256, dtype=np.uint8)
    right = np.zeros(256, dtype=np.uint8)
    for index, (_, code, codes) in enumerate(CROSSWALK, 1):
        left[code] = index
        right[list(codes)] = index
    a, b = np.nonzero(pairs)
    size = len(CROSSWALK) + 1
    class_pairs = np.zeros((size, size), dtype=np.int64)
    np.add.at(class_pairs, (left[a], right[b]), pairs[a, b])
    comparable = class_pairs[1:, 1:]
    denominator = int(comparable.sum())
    if not denominator:
        raise ValueError("WORLDCOVER_NO_CROSSWALK_COMPARABLE_PIXELS")
    return {"semantically_mapped_pixels": denominator, "semantically_mapped_ha": round(denominator * AREA_HA, 2),
            "common_thematic_excluded_pixels": int(pairs.sum()) - denominator,
            "common_thematic_excluded_ha": round((int(pairs.sum()) - denominator) * AREA_HA, 2),
            "overall_map_agreement_pct": 100 * int(comparable.trace()) / denominator,
            "classes": [{"name": name, "esri_code": code, "worldcover_codes": codes}
                        for name, code, codes in CROSSWALK],
            "matrix_pixels": comparable.tolist(),
            "esri_unmapped_codes": sorted(set(a[left[a] == 0].tolist())),
            "worldcover_unmapped_codes": sorted(set(b[right[b] == 0].tolist()))}


def worldcover_comparison(root, boundary, grid, esri_pin):
    """Cross-tab original codes on the pinned 30 m grid using same-year products."""
    evidence_year(2021, esri_pin["year"], "ESRI")
    esri_path = root / esri_pin["path"]
    wc_path = root / "data/raw/explorer/banten/worldcover/2021"
    paths = [wc_path / f"ESA_WorldCover_10m_2021_v200_{tile}_Map.tif" for tile in TILES]
    if (digest(esri_path) != esri_pin["sha256"] or esri_pin["boundary_sha256"] != SNAPSHOT_SHA256
            or any(digest(path) != sha for path, sha in zip(paths, TILES.values(), strict=True))):
        raise ValueError("WORLDCOVER_OR_ESRI_RASTER_PIN_MISMATCH")
    pairs = np.zeros((256, 256), dtype=np.int64)
    esri_totals = np.zeros(256, dtype=np.int64)
    wc_totals = np.zeros(256, dtype=np.int64)
    aoi_cells = 0
    with ExitStack() as stack:
        datasets = [stack.enter_context(rasterio.open(path)) for path in [esri_path, *paths]]
        if (datasets[0].res != (10, 10) or datasets[0].crs.to_epsg() != 32748
                or any(source.crs.to_epsg() != 4326 for source in datasets[1:])
                or any(source.count != 1 or source.dtypes != ("uint8",) for source in datasets)):
            raise ValueError("WORLDCOVER_OR_ESRI_NATIVE_GRID_MISMATCH")
        esri, wc1, wc2 = [stack.enter_context(WarpedVRT(source, **grid, nodata=0,
                                                        resampling=Resampling.nearest)) for source in datasets]
        for y in range(0, grid["height"], 512):
            for x in range(0, grid["width"], 512):
                w, h = min(512, grid["width"] - x), min(512, grid["height"] - y)
                window = Window(x, y, w, h)
                inside = rasterize([(boundary, 1)], out_shape=(h, w), transform=transform(window, grid["transform"]),
                                   all_touched=False, dtype="uint8").astype(bool)
                aoi_cells += int(inside.sum())
                if not inside.any():
                    continue
                left, right, secondary = [raster.read(1, window=window)[inside] for raster in (esri, wc1, wc2)]
                right = np.where(right != 0, right, secondary)
                esri_totals += np.bincount(left, minlength=256)
                wc_totals += np.bincount(right, minlength=256)
                valid = np.isin(left, THEMATIC) & np.isin(right, WORLDCOVER_CODES)
                indices = left[valid].astype("int32") * 256 + right[valid]
                pairs += np.bincount(indices, minlength=256**2).reshape(256, 256)
    if not aoi_cells or aoi_cells != int(esri_totals.sum()) or aoi_cells != int(wc_totals.sum()):
        raise ValueError("WORLDCOVER_INVALID_BOUNDARY_DENOMINATOR")
    common = int(pairs.sum())
    return {"status": "VERIFIED_REAL", "assessment_type": "WEAK_EXTERNAL_MAP_AGREEMENT",
            "independent_accuracy_measured": False, "boundary_sha256": SNAPSHOT_SHA256,
            "year": 2021, "grid_crs": "EPSG:6933", "grid_resolution_m": 30,
            "grid_transform": list(grid["transform"])[:6], "grid_shape": [grid["height"], grid["width"]],
            "resampling": "nearest", "aoi_cells": aoi_cells, "aoi_ha": round(aoi_cells * AREA_HA, 2),
            "common_thematic_pixels": common, "common_thematic_ha": round(common * AREA_HA, 2),
            "esri_nodata_ha": round(int(esri_totals[0]) * AREA_HA, 2),
            "esri_cloud_ha": round(int(esri_totals[10]) * AREA_HA, 2),
            "worldcover_nodata_ha": round(int(wc_totals[0]) * AREA_HA, 2),
            "source_code_pixels": {"esri": {i: int(esri_totals[i]) for i in np.flatnonzero(esri_totals).tolist()},
                                   "worldcover": {i: int(wc_totals[i]) for i in np.flatnonzero(wc_totals).tolist()}},
            "native_code_pairs": [{"esri": int(a), "worldcover": int(b), "pixels": int(pairs[a, b])}
                                  for a, b in zip(*np.nonzero(pairs), strict=True)],
            "esri_source_pin": {key: esri_pin[key] for key in ("uri", "dataset", "sha256", "retrieved_at")},
            "worldcover_source_pins": [{"uri": f"{SOURCE}/{path.name}", "sha256": sha}
                                       for path, sha in zip(paths, TILES.values(), strict=True)],
            "crosswalk": crosswalk_summary(pairs)}


def verified_mapbiomas(root):
    project = root / "data/staging/banten-mapbiomas-4.1"
    stage = project / "province-2024"
    reference_path = project / "2024-province-comparison.json"
    receipt_path = stage / "registered-receipt.json"
    reference = json.loads(reference_path.read_bytes())
    registered = json.loads(receipt_path.read_bytes())
    source = reference["sources"]["mapbiomas-id-4.1-l2"]
    evidence_year(2024, reference["year"], "MAPBIOMAS")
    if (registered["status"] != "REGISTERED_PRIVATE" or registered["qc"]["status"] != "PASS"
            or reference["scope"] != "province_boundary" or reference["independent_accuracy_measured"] is not False
            or registered["dataset_id"] != source["dataset_id"]
            or registered["boundary_sha256"] != SNAPSHOT_SHA256 or reference["boundary_sha256"] != SNAPSHOT_SHA256
            or digest(stage / "tile-manifest.json") != reference["mapbiomas_native_tile_manifest_sha256"]
            or digest(stage / "verified-object.tif") != source["sha256"]):
        raise ValueError("MAPBIOMAS_PRIVATE_REGISTRATION_OR_PIXEL_PIN_MISMATCH")
    return reference, {"status": "VERIFIED_REAL_PRIVATE", "year": 2024,
                       "assessment_type": reference["assessment_type"], "dataset_id": source["dataset_id"],
                       "source_revision": source["source_revision"], "source_sha256": source["sha256"],
                       "receipt_sha256": digest(receipt_path), "comparison_sha256": digest(reference_path),
                       "native_source_pixels": registered["qc"]["thematic_pixels"], "raw_tiles": registered["qc"]["tile_count"],
                       "area_ha": reference["area_ha"], "common_thematic_pixels": reference["common_thematic_pixels"],
                       "grid": reference["grid"], "independent_accuracy_measured": False}


def audit(root):
    curated = root / "data/curated/explorer/banten-province"
    annual = json.loads((curated / "esri-coverage-and-change.json").read_bytes())
    records = {row["year"]: row for row in annual["annual"]}
    if annual["boundary_sha256"] != SNAPSHOT_SHA256 or tuple(sorted(records)) != YEARS:
        raise ValueError("ESRI_ANNUAL_REGION_OR_YEARS_MISMATCH")
    for year, row in records.items():
        pin = row["source_pin"]
        evidence_year(year, pin["year"], "ESRI")
        path = root / pin["path"]
        if (pin["dataset"] != ESRI_VERSION or pin["boundary_sha256"] != SNAPSHOT_SHA256
                or path.stat().st_size != pin["bytes"] or digest(path) != pin["sha256"]):
            raise ValueError("ESRI_ANNUAL_SOURCE_PIN_MISMATCH")
    boundary_path = root / BOUNDARY_PATH
    if digest(boundary_path) != SNAPSHOT_SHA256:
        raise ValueError("B5_BOUNDARY_PIN_MISMATCH")
    envelope = json.loads(boundary_path.read_bytes())
    [banten] = [feature["geometry"] for feature in envelope["features"]
                if feature["properties"]["province_id"] == "banten"]
    geom = transform_geom("EPSG:4326", "EPSG:6933", banten)
    reference, mapbiomas = verified_mapbiomas(root)
    g = reference["grid"]
    if g["crs"] != "EPSG:6933" or g["pixel_ha"] != AREA_HA:
        raise ValueError("B5_COMMON_GRID_MISMATCH")
    grid = {"crs": "EPSG:6933", "transform": Affine(*g["transform"]), "width": g["width"], "height": g["height"]}
    worldcover = worldcover_comparison(root, geom, grid, records[2021]["source_pin"])
    trend = json.loads((curated / "mapbiomas-4.1-trend.json").read_bytes())
    return {"schema": "sdss-banten-gee-b5-reference-audit/1", "verified_at": datetime.now(timezone.utc).isoformat(),
            "boundary_sha256": SNAPSHOT_SHA256, "scope": "banten", "independent_accuracy_measured": False,
            "esri": [{"year": year, "status": "VERIFIED_NATIVE_SOURCE_PIN", "version": ESRI_VERSION,
                      "source_sha256": row["source_pin"]["sha256"], "thematic_valid_pct": row["thematic_valid_pct"]}
                     for year, row in records.items()],
            "worldcover": [{"year": 2020, "catalog": WORLD_CATALOGS[2020], "status": "MISSING_HELD_NATIVE_INPUT"},
                           {"year": 2021, "catalog": WORLD_CATALOGS[2021], "status": "VERIFIED_REAL"}],
            "worldcover_2021_vs_esri_2021": worldcover,
            "mapbiomas_4_1": {"published_statistics_only_years": [year for year in trend["years"] if year != 2024],
                             "priority_years_missing_held_native_raster": [2020, 2021, 2022, 2023],
                             "2024_spatial_readback": mapbiomas, "2025": "NOT_IN_COLLECTION_4_1"},
            "dynamic_world": {"years": list(YEARS), "status": "MISSING_HELD_QC_APPROVED_ANNUAL_PIXELS"},
            "klhk": {"status": "BLOCKED_OFFICIAL_BANTEN_ANNUAL_RASTER_AND_SPATIAL_RIGHTS",
                     "independent_samples_verified": False}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.root)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
