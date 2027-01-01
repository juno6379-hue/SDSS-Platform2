"""Review-only native Sentinel-2 export sizing for the held Banten 100m gap audit."""

import argparse
import json
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

import numpy as np
import rasterio
from rasterio.features import geometry_mask
from rasterio.warp import transform_bounds
from rasterio.windows import Window, bounds
from shapely.geometry import box, shape
from shapely.ops import transform
from shapely.prepared import prep

from services.datahub.collection_pipeline import checkpoint, pin, utcnow
from services.datahub.collection_sources import CollectionBlocked, canonical_digest
from services.datahub.earth_engine_banten import session
from services.datahub.earth_engine_collector import AFFINE, metadata, native_windows, profile_for
from services.datahub.gee_export import MAX_BATCH_TILES, MAX_TILE_EDGE, ExportTile
from services.lcluc.province_optical_plan import PROJECT, SNAPSHOT_SHA256, boundary

YEARS = (2022, 2021, 2025)
PROFILE = profile_for("gee-sentinel-2-l2a")
ASSET_ID = re.compile(re.escape(PROFILE.asset) + r"/(20\d{6})T\d{6}_\d{8}T\d{6}_T\d{2}[A-Z]{3}")
AUDIT_GRID = (100, 0, 10140600, 0, -100, -739600)
AUDIT_SHAPE = (1534, 1622)
BASELINE = Path("data/staging/datahub-collection/banten-sentinel-gaps")
ESTIMATES = Path("evidence/lcluc/banten-mapbiomas-4.1/banten-optical-gap-estimates.json")
NATIVE_RESOLUTIONS = {"B2": 10, "B3": 10, "B4": 10, "B8": 10, "B11": 20, "B12": 20, "SCL": 20}
REGIONAL_EDGE = 50
PILOT_EDGE = 12
MIN_EDGE = 10
PILOT_WINDOWS = 2
OBJECT_RESERVE_BYTES = 1024**2


@dataclass
class GapGrid:
    inside: np.ndarray
    clear: np.ndarray
    remaining: np.ndarray
    affine: rasterio.Affine
    proof: dict


@dataclass
class Candidate:
    document: dict
    asset_sha256: str
    footprint: np.ndarray
    already_checked: np.ndarray
    cloud: float


def load_gap(root, measured, year):
    base = root / BASELINE
    index = json.loads((base / "index.json").read_bytes())
    if index["boundary_sha256"] != SNAPSHOT_SHA256:
        raise ValueError("AUDIT_BASELINE_BOUNDARY_MISMATCH")
    row = next(value for value in index["rows"] if value["year"] == year)
    path = base / f"{year}.tif"
    if pin(path, base) != row["files"]["tif"]:
        raise ValueError("AUDIT_BASELINE_PIN_MISMATCH")

    def read_coverage(path):
        with rasterio.open(path) as src:
            if (src.crs.to_epsg(), src.transform[:6], src.shape, src.count, src.dtypes, src.nodata) != (
                6933, AUDIT_GRID, AUDIT_SHAPE, 1, ("uint8",), 0,
            ):
                raise ValueError("AUDIT_GRID_MISMATCH")
            return src.read(1), src.transform

    baseline, affine = read_coverage(path)
    if np.any(baseline > 3):
        raise ValueError("AUDIT_BASELINE_CLASSES_MISMATCH")
    inside, clear = baseline > 0, baseline == 3
    if (int(inside.sum()), int(clear.sum())) != (row["aoi_pixels"], row["clear_pixels"]):
        raise ValueError("AUDIT_BASELINE_COUNTS_MISMATCH")
    proof = {"baseline_sha256": row["files"]["tif"]["sha256"], "baseline_clear_cells": int(clear.sum())}
    if measured is not None:
        artifact = measured / str(year) / "coverage-100m.tif"
        revised, _ = read_coverage(artifact)
        if (np.any(revised > 6) or not np.array_equal(revised > 0, inside)
                or not np.array_equal(revised == 1, clear)
                or np.any((baseline == 2) != np.isin(revised, (2, 3)))
                or np.any((baseline == 1) != np.isin(revised, (4, 5, 6)))):
            raise ValueError("AUDIT_MEASURED_PROGRESSION_MISMATCH")
        clear = np.isin(revised, (1, 2, 5))
        proof["measured_after_sha256"] = pin(artifact, measured)["sha256"]
    return GapGrid(inside, clear, inside & ~clear, affine, proof)


def refresh_metadata(root):
    """Read fixed provider asset metadata only, without retrieving analytical pixels."""
    source = root / ESTIMATES
    evidence = json.loads(source.read_bytes())
    if evidence["boundary_sha256"] != SNAPSHOT_SHA256:
        raise ValueError("METADATA_SHORTLIST_BOUNDARY_MISMATCH")
    candidates_by_year = {row["year"]: row for row in evidence["results"] if row["sensor"] == "sentinel-2"}
    rows, errors = [], []
    stopped = False
    with session() as (_, project, _, authorized):
        for year in YEARS:
            estimate = candidates_by_year[year]
            options = [value["id"] for value in estimate["candidates"]]
            if not options or len(options) > 12 or len(set(options)) != len(options):
                raise ValueError("METADATA_SHORTLIST_SIZE_INVALID")
            for name in options:
                match = ASSET_ID.fullmatch(name)
                if not match or int(match[1][:4]) != year:
                    raise ValueError("METADATA_SHORTLIST_ASSET_INVALID")
                try:
                    doc, raw = metadata(authorized, project, name, PROFILE.asset)
                except CollectionBlocked as error:
                    errors.append({"asset_id": name, "status": str(error)})
                    if str(error) != "EARTH_ENGINE_GET_HTTP_404":
                        stopped = True
                        break
                    continue
                if doc.get("type") != "IMAGE":
                    raise ValueError("METADATA_SOURCE_IS_NOT_IMAGE")
                props = doc.get("properties", {})
                rows.append({"year": year, "asset_metadata_sha256": sha256(raw).hexdigest(), "document": {
                    "name": name, "startTime": doc.get("startTime"), "updateTime": doc.get("updateTime"),
                    "geometry": doc.get("geometry"),
                    "bands": [band for band in doc.get("bands", []) if band["id"] in NATIVE_RESOLUTIONS],
                    "properties": {key: props.get(key) for key in (
                        "PRODUCT_ID", "PROCESSING_BASELINE", "CLOUDY_PIXEL_PERCENTAGE", "SPACECRAFT_NAME", "MGRS_TILE",
                    )},
                }})
            print(f"{year}: {len(rows)} cumulative metadata records", flush=True)
            if stopped:
                break
    return {"purpose": "PROVIDER_METADATA_ONLY", "boundary_sha256": SNAPSHOT_SHA256, "checked_at": utcnow(),
            "shortlist_sha256": pin(source, root)["sha256"], "pixel_payload_bytes": 0, "external_tasks": 0,
            "stopped": stopped, "errors": errors, "rows": rows}


def prior_checks(manifest_path, year, grid):
    if manifest_path is None:
        return {}, None
    from services.datahub.gee_processor import ProcessedInput

    data = manifest_path.read_bytes()
    manifest = ProcessedInput.model_validate_json(data)
    if manifest.year != year:
        return {}, None
    if (manifest.region, manifest.sensor, manifest.boundary_sha256) != ("banten", "sentinel-2", SNAPSHOT_SHA256):
        raise ValueError("PRIOR_PROCESSOR_SCOPE_INVALID")
    checked = {}
    for tile in manifest.tiles:
        with rasterio.open(tile.assets["support"].local(manifest_path.parent)) as source:
            left, top = (~grid.affine) * (source.transform.c, source.transform.f)
            if (source.crs.to_epsg() != 6933 or source.transform.a != 100 or source.transform.e != -100
                    or source.transform.b or source.transform.d or source.count != 3
                    or source.descriptions[0] != "cell_status" or left % 1 or top % 1
                    or min(left, top) < 0 or left + source.width > grid.inside.shape[1]
                    or top + source.height > grid.inside.shape[0]):
                raise ValueError("PRIOR_PROCESSOR_GRID_INVALID")
            located = Window(int(left), int(top), source.width, source.height).toslices()
            attempted = source.read(1) > 0
            if np.any(attempted & ~grid.inside[located]):
                raise ValueError("PRIOR_PROCESSOR_MASK_OUTSIDE_BOUNDARY")
            if tile.source_asset not in checked:
                checked[tile.source_asset] = np.zeros_like(grid.inside)
            checked[tile.source_asset][located] |= attempted
    return checked, sha256(data).hexdigest()


def build_candidates(metadata_report, year, grid, checked):
    rows = []
    for row in metadata_report["rows"]:
        if row["year"] != year:
            continue
        doc = row["document"]
        match = ASSET_ID.fullmatch(doc["name"])
        if (not match or (doc["startTime"] or "")[:4] != str(year) or int(match[1][:4]) != year or not doc["updateTime"]
                or not doc["geometry"] or not re.fullmatch("[0-9a-f]{64}", row["asset_metadata_sha256"])):
            raise ValueError("METADATA_SOURCE_PIN_INVALID")
        properties = doc["properties"]
        cloud = properties["CLOUDY_PIXEL_PERCENTAGE"]
        cloud = float(cloud) if type(cloud) in (int, float) and 0 <= cloud <= 100 else 100.0
        polygon = shape(doc["geometry"])
        if not polygon.is_valid or polygon.is_empty:
            continue
        footprint = geometry_mask([transform(PROJECT, polygon)], grid.remaining.shape, grid.affine, invert=True)
        if np.any(footprint & grid.remaining):
            attempted = checked.get(doc["name"])
            if attempted is None:
                attempted = np.broadcast_to(False, grid.inside.shape)
            rows.append(Candidate(doc, row["asset_metadata_sha256"], footprint, attempted, cloud))
    return rows


def estimate_window(polygon, candidate, window, affine):
    native_bbox = list(transform_bounds("EPSG:6933", "EPSG:4326", *bounds(window, affine), densify_pts=21))
    if not polygon.covers(box(*native_bbox)):
        return None
    try:
        groups = native_windows(candidate.document, PROFILE, native_bbox, edge=MAX_TILE_EDGE)
    except CollectionBlocked:
        return None
    expected = sorted(NATIVE_RESOLUTIONS)
    if len(groups) != 2 or sorted(band for group in groups for band in group["bands"]) != expected:
        return None
    tiles = []
    for index, group in enumerate(groups, 1):
        grid = group["grid"]
        x, _, west, _, y, north = (grid["affineTransform"][field] for field in AFFINE)
        width, height = grid["dimensions"]["width"], grid["dimensions"]["height"]
        if grid["crsCode"] != "EPSG:32748" or any(
            (x, y, dtype) != (NATIVE_RESOLUTIONS[band], -NATIVE_RESOLUTIONS[band], "INT")
            for band, dtype in zip(group["bands"], group["precisions"], strict=True)
        ):
            return None
        raster_bounds = (west, north + y * height, west + x * width, north)
        wanted = transform_bounds("EPSG:4326", grid["crsCode"], *native_bbox, densify_pts=21)
        if not box(*raster_bounds).buffer(0.000001).covers(box(*wanted)):
            return None
        outward_bbox = transform_bounds(grid["crsCode"], "EPSG:4326", *raster_bounds, densify_pts=21)
        if not polygon.covers(box(*outward_bbox)):
            return None
        tile = ExportTile(key=f"group-{index:02d}", expression_sha256=canonical_digest(group), crs=grid["crsCode"],
                          affine=(x, 0, west, 0, y, north), width=width, height=height, bands=tuple(group["bands"]),
                          dtype="int32", nodata=-1)
        tiles.append({"bands": group["bands"], "native_resolution_m": int(x), "grid": grid,
                      "output_pixels": tile.pixels, "uncompressed_bytes": tile.estimated_bytes})
    return {"audit_grid_window": list(map(int, window.flatten())), "sample_bbox": native_bbox,
            "asset_id": candidate.document["name"], "asset_metadata_sha256": candidate.asset_sha256,
            "acquired": candidate.document["startTime"], "updated_at": candidate.document["updateTime"],
            "source_product_id": candidate.document["properties"]["PRODUCT_ID"], "scene_cloud_pct": candidate.cloud,
            "window_groups": groups, "tiles": tiles}


def subdivide(window):
    left, top, width, height = map(int, window.flatten())
    horizontal = (width // 2, width - width // 2) if width >= 2 * MIN_EDGE else (width,)
    vertical = (height // 2, height - height // 2) if height >= 2 * MIN_EDGE else (height,)
    if len(horizontal) == len(vertical) == 1:
        return
    for span in horizontal:
        row = top
        for depth in vertical:
            yield Window(left, row, span, depth)
            row += depth
        left += span


def screen_window(window, polygon, grid, candidates):
    subgrid = window.toslices()
    remaining = grid.remaining[subgrid]
    if not remaining.any():
        return None
    covered = [(int((candidate.footprint[subgrid] & remaining & ~candidate.already_checked[subgrid]).sum()), candidate)
               for candidate in candidates]
    for count, candidate in sorted(covered, key=lambda row: (-row[0], row[1].cloud, row[1].document["name"])):
        if count == 0:
            break
        # The provider footprint must cover the whole rectangle before using the exact native bounds.
        if not np.all(candidate.footprint[subgrid]):
            continue
        result = estimate_window(polygon, candidate, window, grid.affine)
        if result is not None:
            return result | {"gap_cells_intersected": count,
                             "already_checked_same_scene_cells_in_window": int(candidate.already_checked[subgrid].sum())}
    return None


def collect_windows(polygon, grid, candidates, *, edge=REGIONAL_EDGE, split=True):
    height, width = grid.remaining.shape

    def find(window):
        if not grid.remaining[window.toslices()].any():
            return
        match = screen_window(window, polygon, grid, candidates)
        if match:
            yield match
        elif split:
            for child in subdivide(window):
                yield from find(child)

    found = []
    for top in range(0, height, edge):
        for left in range(0, width, edge):
            width_px, height_px = min(edge, width - left), min(edge, height - top)
            found.extend(find(Window(left, top, width_px, height_px)))
    return found


def choose_pilot(polygon, grid, candidates):
    """Screen the highest-density disjoint windows and stop after the bounded pilot."""
    height, width = grid.remaining.shape
    ranked = []
    for top in range(0, height - PILOT_EDGE + 1, PILOT_EDGE):
        for left in range(0, width - PILOT_EDGE + 1, PILOT_EDGE):
            window = Window(left, top, PILOT_EDGE, PILOT_EDGE)
            count = int(grid.remaining[window.toslices()].sum())
            if count:
                ranked.append((-count, top, left, window))
    selected = []
    for _, _, _, window in sorted(ranked):
        match = screen_window(window, polygon, grid, candidates)
        if match:
            selected.append(match)
        if len(selected) == PILOT_WINDOWS:
            break
    return selected


def totals(windows):
    tiles = [tile for window in windows for tile in window["tiles"]]
    payload = sum(tile["uncompressed_bytes"] for tile in tiles)
    reserve = (payload * 5 + 3) // 4 + len(tiles) * OBJECT_RESERVE_BYTES
    return {"windows": len(windows), "tasks": len(tiles), "output_pixels": sum(tile["output_pixels"] for tile in tiles),
            "uncompressed_bytes": payload, "recommended_single_attempt_byte_cap": reserve,
            "recommended_byte_cap_with_one_complete_retry": 2 * reserve,
            "potential_unique_audit_gap_cells": sum(window["gap_cells_intersected"] for window in windows)}


def within_target(rows, gap_goal):
    ranked = sorted(rows, key=lambda row: (-row["gap_cells_intersected"] / totals([row])["uncompressed_bytes"],
                                           -row["gap_cells_intersected"], row["audit_grid_window"]))
    selected, potential = [], 0
    for row in ranked:
        if potential >= gap_goal:
            break
        selected.append(row)
        potential += row["gap_cells_intersected"]
    return selected, potential >= gap_goal


def plan_year(root, measured, metadata_report, polygon, year, prior_processor):
    grid = load_gap(root, measured, year)
    checked, prior_sha = prior_checks(prior_processor, year, grid)
    candidates = build_candidates(metadata_report, year, grid, checked)
    if not candidates:
        raise ValueError(f"NO_PINNED_SENTINEL2_CANDIDATES_{year}")
    wide = collect_windows(polygon, grid, candidates)
    pilot = choose_pilot(polygon, grid, candidates)
    aoi, clear, gap = (int(mask.sum()) for mask in (grid.inside, grid.clear, grid.remaining))
    deficit = max(0, (4 * aoi + 4) // 5 - clear)
    chosen, reachable = within_target(wide, deficit)
    size = MAX_BATCH_TILES // 2
    return {"year": year, "audit": grid.proof | {"aoi_cells": aoi, "measured_clear_cells": clear,
             "residual_gap_cells": gap, "minimum_additional_clear_cells_for_80pct": deficit},
            "prior_processor_manifest_sha256": prior_sha,
            "prior_same_scene_checked_cells": sum(int(mask.sum()) for mask in checked.values()),
            "source_candidate_count": len(candidates),
            "source_selection_scope": "EXISTING_JULY_SEPTEMBER_PINNED_CANDIDATES_ONLY",
            "pilot": totals(pilot) | {"windows_detail": pilot},
            "target_at_100pct_hypothetical_clear": totals(chosen) | {
                "can_reach_threshold_by_footprint_only": reachable,
                "regional_batch_totals": [totals(chosen[i:i+size]) for i in range(0, len(chosen), size)],
                "windows_detail": chosen,
            },
            "all_eligible_disjoint_windows": totals(wide),
            "gap_cells_outside_eligible_disjoint_windows": gap - totals(wide)["potential_unique_audit_gap_cells"]}


def run(root, measured, metadata_report, prior_processor):
    if metadata_report["boundary_sha256"] != SNAPSHOT_SHA256 or metadata_report["stopped"]:
        raise ValueError("PROVIDER_METADATA_SCOPE_OR_COMPLETENESS_INVALID")
    polygon = prep(boundary(root))
    rows = [plan_year(root, measured, metadata_report, polygon, year, prior_processor) for year in YEARS]
    return {"schema": "sdss-banten-gee-b4-export-review/1", "stage": "B4/GEE-17",
            "status": "WAITING_APPROVAL", "checked_at": utcnow(), "boundary_sha256": SNAPSHOT_SHA256,
            "audit_grid": {"crs": "EPSG:6933", "affine": AUDIT_GRID, "shape": AUDIT_SHAPE},
            "source_metadata_checked_at": metadata_report["checked_at"], "source_metadata_errors": metadata_report["errors"],
            "source_shortlist_sha256": metadata_report["shortlist_sha256"],
            "external_tasks": 0, "pixel_payload_bytes": 0, "annual_composites_modified": False,
            "scenes_exported": 0, "cloud_screening_scope": "WHOLE_SCENE_METADATA_ONLY_LOCAL_PIXEL_QC_PENDING",
            "clear_cell_prediction": None, "cost_estimate": None, "pilot_and_regional_plans_are_alternatives": True,
            "approval_gates": ["EXPLICIT_PLAN_REVISION_AND_EXPIRY", "PROVIDER_PROJECT_QUOTA_AND_COST_APPROVED",
                               "RIGHTS_AND_ONEMAP_EXPORT_SCOPE_APPROVED", "STAGING_GCS_PREFIX_AND_SERVICE_IAM_APPROVED",
                               "APPROVED_WORKER_LIMITS_VERIFIED"], "rows": rows}


def public_summary(plan, metadata_report):
    """Keep approved scope and numbers without publishing exact per-pixel gap windows."""
    rows = []
    for row in plan["rows"]:
        pilot = row["pilot"]
        public = row | {
            "pilot": {key: value for key, value in pilot.items() if key != "windows_detail"} | {
                "review_window_pins": [canonical_digest(window) for window in pilot["windows_detail"]],
                "public_assets": sorted({window["asset_id"] for window in pilot["windows_detail"]}),
            },
            "target_at_100pct_hypothetical_clear": {key: value for key, value
                in row["target_at_100pct_hypothetical_clear"].items() if key != "windows_detail"},
        }
        rows.append(public)
    return plan | {"rows": rows, "source_metadata_returned": len(metadata_report["rows"]),
                   "exact_window_coordinates_and_pixels_published": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--refresh-metadata", action="store_true")
    parser.add_argument("--measured", type=Path)
    parser.add_argument("--prior-processor", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args()
    if args.refresh_metadata:
        refreshed = refresh_metadata(args.root)
        checkpoint(args.metadata, json.dumps(refreshed, indent=2).encode())
    if args.output:
        metadata_report = json.loads(args.metadata.read_bytes())
        result = run(args.root, args.measured, metadata_report, args.prior_processor)
        result["review_scope_sha256"] = canonical_digest({key: value for key, value in result.items() if key != "checked_at"})
        checkpoint(args.output, json.dumps(result, indent=2).encode())
        if args.summary:
            checkpoint(args.summary, (json.dumps(public_summary(result, metadata_report), indent=2) + "\n").encode())
    if not args.refresh_metadata and not args.output:
        parser.error("choose --refresh-metadata or --output")


if __name__ == "__main__":
    main()
