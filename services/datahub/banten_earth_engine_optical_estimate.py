"""Estimate gap-window raster payloads using existing candidates and Earth Engine band grids."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from math import ceil, floor
from pathlib import Path

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.features import geometry_mask
from rasterio.windows import Window, bounds, from_bounds
from shapely.geometry import mapping, shape
from shapely.ops import transform

from services.datahub.collection_pipeline import Collection, checkpoint, encode, utcnow
from services.datahub.earth_engine_banten import LANDSAT, SENTINEL2, http_blocker, session
from services.lcluc.annual_inputs import Pin
from services.lcluc.banten_mapbiomas_earth_engine import AFFINE_FIELDS
from services.lcluc.banten_optical_intake import STAGING
from services.lcluc.province_optical_plan import PROJECT, SNAPSHOT_SHA256

ROLES = {
    SENTINEL2: ("B2", "B3", "B4", "B8", "B11", "B12", "SCL"),
    LANDSAT: ("SR_B2", "SR_B3", "SR_B4", "SR_B5", "SR_B6", "SR_B7", "QA_PIXEL", "QA_RADSAT"),
}
EXPECTED = {SENTINEL2: {2021, 2022, 2025}, LANDSAT: {2022, 2023}}


def raw_window_bytes(band, rectangle):
    grid = band["grid"]
    crs = rasterio.crs.CRS.from_user_input(grid.get("crsCode") or grid["crsWkt"])
    from affine import Affine

    affine = Affine(*(grid["affineTransform"].get(field, 0) for field in AFFINE_FIELDS))
    if affine.b or affine.d or affine.a <= 0 or affine.e >= 0 or band["dataType"]["precision"] != "INT":
        raise ValueError("UNEXPECTED_OPTICAL_GRID")
    projected = Transformer.from_crs(6933, crs, always_xy=True).transform_bounds(*rectangle, densify_pts=21)
    offset = from_bounds(*projected, transform=affine)
    left, top = max(0, floor(offset.col_off) - 1), max(0, floor(offset.row_off) - 1)
    right = min(grid["dimensions"]["width"], ceil(offset.col_off + offset.width) + 1)
    bottom = min(grid["dimensions"]["height"], ceil(offset.row_off + offset.height) + 1)
    width, height = max(0, right-left), max(0, bottom-top)
    if not width or not height:
        raise ValueError("OPTICAL_WINDOW_OUTSIDE_SOURCE")
    values = band["dataType"].get("range", {})
    if values.get("min", 0) < -32768 or values.get("max", 65535) > 65535:
        raise ValueError("OPTICAL_BAND_NEEDS_WIDER_ENCODING")
    meter_resolution = abs(affine.a) if crs.is_projected else None
    return {"grid_crs": crs.to_string(), "native_pixel_size": meter_resolution,
            "width": width, "height": height, "bytes": width * height * 2}


def estimate_scene(authorized, project, row, key, gap, grid):
    name = row["id"]
    if not name.startswith("projects/earthengine-public/assets/") or ".." in name:
        raise ValueError("UNTRUSTED_ASSET_ID")
    with authorized.get("https://earthengine.googleapis.com/v1/"+name,
                        headers={"x-goog-user-project": project}, timeout=(10, 35)) as reply:
        if reply.status_code != 200:
            return {"id": name, "blocker": http_blocker(reply)}
        item = reply.json()
    if item.get("name") != name or not item.get("geometry"):
        return {"id": name, "blocker": "ASSET_GEOMETRY_OR_ID_MISSING"}
    polygon = transform(PROJECT, shape(item["geometry"]))
    hits = geometry_mask([mapping(polygon)], gap.shape, grid, invert=True) & gap
    rows, cols = np.where(hits)
    if not len(rows):
        return {"id": name, "blocker": "ASSET_FOOTPRINT_NO_GAP"}
    rect = Window(int(cols.min()), int(rows.min()), int(cols.max()-cols.min()+1), int(rows.max()-rows.min()+1))
    rectangle = bounds(rect, grid)
    by_id = {band["id"]: band for band in item.get("bands", [])}
    try:
        band_estimates = {band: raw_window_bytes(by_id[band], rectangle) for band in ROLES[key]}
    except (KeyError, ValueError) as error:
        return {"id": name, "blocker": "BAND_GRID_UNAVAILABLE", "reason": str(error)[:100]}
    return {"id": name, "acquired": row.get("acquired"), "potential_gap_pixels": int(len(rows)),
            "window_epsg6933": list(rectangle), "bands": band_estimates,
            "uncompressed_bytes": sum(band["bytes"] for band in band_estimates.values())}


def estimate_plan(root, collection, plan_id):
    _, plan = collection.load(plan_id)
    key, year = plan["source"]["id"], int(plan["start"][:4])
    if year not in EXPECTED[key] or plan["region"] != "banten" or plan["boundary_sha256"] != SNAPSHOT_SHA256:
        raise ValueError("BANTEN_OPTICAL_ESTIMATE_SCOPE_MISMATCH")
    sensor = "sentinel-2" if key == SENTINEL2 else "landsat"
    receipt_path = root / STAGING / "annual" / sensor / str(year) / "receipt.json"
    receipt = json.loads(receipt_path.read_bytes())
    support = Pin.model_validate(receipt["mosaics"]["support"])
    if support.sha256 != plan["source"]["support"]["sha256"]:
        raise ValueError("BANTEN_OPTICAL_ESTIMATE_SUPPORT_CHANGED")
    with rasterio.open(support.local(root)) as raster:
        inside, clear = raster.read((1, 3)).astype(bool)
        gap, grid = inside & ~clear, raster.transform
    if int(gap.sum()) != plan["source"]["support"]["residual_gap_pixels"]:
        raise ValueError("BANTEN_OPTICAL_ESTIMATE_GAP_COUNT_CHANGED")
    with session() as (_, project, _, authorized):
        estimates = [estimate_scene(authorized, project, row, key, gap, grid) for row in plan["selected"]]
    known = [row for row in estimates if "uncompressed_bytes" in row]
    result = {
        "plan_id": plan_id, "sensor": sensor, "year": year, "period": [plan["start"], plan["end"]],
        "gap_pixels_100m": int(gap.sum()), "candidate_count": len(estimates), "estimated_count": len(known),
        "uncompressed_bytes_estimated_candidates": sum(row["uncompressed_bytes"] for row in known),
        "first_ranked_candidate": known[0] if known else None, "candidates": estimates,
        "coverage_is_footprint_only": True, "overlapping_estimates_are_summed": True,
    }
    print(json.dumps({key: result[key] for key in (
        "sensor", "year", "candidate_count", "estimated_count", "uncompressed_bytes_estimated_candidates",
    )}), flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = Path.cwd()
    evidence = json.loads(args.evidence.read_bytes())
    plans = [row["plan_id"] for row in evidence["bounded_discovery_only"] if row["source"] in ROLES]
    collection = Collection(root)
    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(lambda value: estimate_plan(root, collection, value), plans))
    checkpoint(args.output, encode({
        "schema": "sdss-banten-earth-engine-optical-transfer-estimate/1", "checked_at": utcnow(),
        "boundary_sha256": SNAPSHOT_SHA256, "estimation": "Native-grid windows covering gaps, 16-bit unpacked bands",
        "downloaded_image_bytes": 0, "results": results,
    }))


if __name__ == "__main__":
    main()
