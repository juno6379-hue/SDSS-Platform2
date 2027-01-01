"""Acquire the first Banten optical gap batch using pinned candidates and native QA."""

import argparse
import json
from collections import Counter
from datetime import date
from math import ceil, floor
from pathlib import Path

import numpy as np
import rasterio
from affine import Affine
from rasterio.enums import Resampling
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import Window, bounds
from shapely.geometry import box, mapping
from shapely.ops import unary_union

from services.datahub.collection_pipeline import Collection, checkpoint, encode, pin
from services.datahub.collection_sources import CollectionBlocked, canonical_digest, source_info
from services.datahub.earth_engine_banten import SDK_LOCK, session
from services.datahub.earth_engine_collector import metadata, native_windows, profile_for
from services.lcluc.annual_inputs import Pin
from services.lcluc.banten_optical_intake import STAGING
from services.lcluc.optical_quality import QA_VERSION, usable_quality
from services.lcluc.province_optical_plan import SNAPSHOT_SHA256, boundary

SCOPE = "EARTH_ENGINE_BANTEN_OPTICAL_GAP_PRIORITY"
PROFILE = "earth-engine-optical-gap-priority/1"
NATIVE_EDGE = 1024
CAP = 8 * 1024**2
PRIORITY_YEAR = 2022
WINDOW_EDGE = 48
WINDOWS_PER_SENSOR = 4
ESTIMATES = Path("evidence/lcluc/banten-mapbiomas-4.1/banten-optical-gap-estimates.json")


def seal_plan(collection, key, geo, source, selected, start, end):
    plan = {
        "schema": "sdss-datahub-plan/1", "source": source_info(key) | source, "region": "banten",
        "boundary_sha256": SNAPSHOT_SHA256, "bbox": list(geo.bounds),
        "start": start, "end": end, "selected": selected, "limit": len(selected),
        "additional_candidates_possible": True, "scope": source["scope"],
        "execution_started": False, "status": "PLAN_READY",
    }
    plan_id = canonical_digest(plan)
    path = collection.directory(plan_id) / "plan.json"
    if not path.is_file():
        checkpoint(path, encode(plan))
    return plan_id


def load_support(root, sensor, year):
    path = root / STAGING / "annual" / sensor / str(year) / "receipt.json"
    record = json.loads(path.read_bytes())
    if (record["sensor"], record["year"], record["boundary_sha256"]) != (sensor, year, SNAPSHOT_SHA256):
        raise CollectionBlocked("BANTEN_GEE_PRIORITY_SUPPORT_SCOPE_INVALID")
    return Pin.model_validate(record["mosaics"]["support"])


def quick_quality(ee, name, sensor, raster, roi):
    # Earth Engine accepts the local UTM grid. Move the boolean discovery hint
    # back to the exact regional 100 m support grid for tile ranking only.
    crs = "EPSG:32748"
    west, south, east, north = transform_bounds(raster.crs, crs, *bounds(roi, raster.transform))
    x0, y0 = floor(west/100)*100, ceil(north/100)*100
    local = Affine(100, 0, x0, 0, -100, y0)
    ee_grid = {
        "crsCode": crs, "dimensions": {"width": ceil((east-x0)/100), "height": ceil((y0-south)/100)},
        "affineTransform": dict(zip(("scaleX", "shearX", "translateX", "shearY", "scaleY", "translateY"), local[:6], strict=True)),
    }
    band_ids = ["SCL"] if sensor == "sentinel-2" else ["QA_PIXEL", "QA_RADSAT"]
    image = ee.Image(name).select(band_ids)
    payload = ee.data.computePixels({
        "expression": image.addBands(image.mask().unmask(0).gt(0).rename([f"{name}_valid" for name in band_ids])).uint16(),
        "grid": ee_grid, "fileFormat": "GEO_TIFF",
    })
    with rasterio.MemoryFile(payload) as file, file.open() as src:
        arr = src.read()
        if src.transform != local or src.crs.to_string() != crs or len(arr) != 2 * len(band_ids):
            raise CollectionBlocked("BANTEN_GEE_PRIORITY_PREFLIGHT_GRID_INVALID")
    sat = None if sensor == "sentinel-2" else arr[1]
    valid = usable_quality(sensor, arr[0], sat) & arr[len(band_ids):].astype(bool).all(axis=0)
    inside, already = raster.read((1, 3), window=roi).astype(bool)
    hint = np.zeros(inside.shape, dtype="uint8")
    reproject(valid.astype("uint8"), hint, src_transform=local, src_crs=crs,
              dst_transform=raster.window_transform(roi), dst_crs=raster.crs, resampling=Resampling.nearest)
    return inside & ~already & hint.astype(bool)


def top_windows(usable, roi):
    windows = []
    for row in range(0, int(roi.height), WINDOW_EDGE):
        for col in range(0, int(roi.width), WINDOW_EDGE):
            overlap = int(usable[row:row+WINDOW_EDGE, col:col+WINDOW_EDGE].sum())
            if overlap:
                patch = Window(roi.col_off + col, roi.row_off + row,
                               min(WINDOW_EDGE, int(roi.width)-col), min(WINDOW_EDGE, int(roi.height)-row))
                windows.append((overlap, patch))
    return sorted(windows, key=lambda item: (-item[0], item[1].row_off, item[1].col_off))[:WINDOWS_PER_SENSOR]


def plan_priority(collection, root, sensor):
    geo = boundary(root, province="banten")
    estimate_file = root / ESTIMATES
    evidence = json.loads(estimate_file.read_bytes())
    if evidence["boundary_sha256"] != SNAPSHOT_SHA256:
        raise CollectionBlocked("BANTEN_GEE_PRIORITY_ESTIMATE_SCOPE_INVALID")
    row = next(item for item in evidence["results"] if (item["sensor"], item["year"]) == (sensor, PRIORITY_YEAR))
    first = row["first_ranked_candidate"]
    candidates = [first, *(candidate for candidate in row["candidates"] if candidate["id"] != first["id"])]
    support = load_support(root, sensor, PRIORITY_YEAR)
    skipped = []
    rows = []
    with SDK_LOCK, session() as (ee, project, credentials, authorized):
        ee.Initialize(credentials=credentials, project=project)
        with rasterio.open(support.local(root)) as src:
            for candidate in candidates:
                name = candidate["id"]
                key = "gee-sentinel-2-l2a" if sensor == "sentinel-2" else (
                    "gee-landsat-9-sr" if "/LC09/" in name else "gee-landsat-8-sr"
                )
                profile = profile_for(key)
                doc, _ = metadata(authorized, project, name, profile.asset)
                acquired = doc["startTime"][:10]
                if date.fromisoformat(acquired).year != PRIORITY_YEAR:
                    raise CollectionBlocked("BANTEN_GEE_PRIORITY_ACQUISITION_YEAR_INVALID")
                corner = rasterio.windows.from_bounds(
                    *candidate["window_epsg6933"], transform=src.transform
                ).round_offsets().round_lengths()
                roi = corner.intersection(Window(0, 0, src.width, src.height))
                qa = quick_quality(ee, name, sensor, src, roi)
                for count, tile in top_windows(qa, roi):
                    geographic = list(transform_bounds(src.crs, "EPSG:4326", *bounds(tile, src.transform), densify_pts=21))
                    groups = native_windows(doc, profile, geographic, edge=NATIVE_EDGE)
                    rows.append({
                        "id": name, "acquired": doc["startTime"], "updated_at": doc.get("updateTime"),
                        "sample_bbox": geographic, "window_groups": groups, "preflight_gap_pixels": count,
                        "support_window": list(tile.flatten()),
                        "transfer_byte_cap": len(groups)*CAP*2,
                    })
                if rows:
                    break
                skipped.append({"id": name, "reason": "NO_CLEAR_GAP_IN_PREFLIGHT"})
                print(json.dumps(skipped[-1]), flush=True)
    if not rows:
        raise CollectionBlocked("BANTEN_GEE_PRIORITY_SCENE_NO_CLEAR_GAPS")
    plan_source = {
        "scope": SCOPE, "profile": profile.summary(), "sample_bbox": list(geo.bounds),
        "support_sha256": support.sha256, "estimate_sha256": pin(estimate_file, root)["sha256"],
        "sensor": sensor, "qa_policy": QA_VERSION, "reference_year": PRIORITY_YEAR,
        "name": f"{profile.label} · 반텐 {PRIORITY_YEAR} 공백 우선 배치",
        "provider_version": doc.get("updateTime"),
    }
    if skipped:
        plan_source["skipped_candidates"] = skipped
    plan_id = seal_plan(collection, key, geo, plan_source, rows, acquired, acquired)
    print(json.dumps({"sensor": sensor, "plan_id": plan_id, "asset": name,
         "patches": len(rows), "provisional_clear_gaps_100m": sum(item["preflight_gap_pixels"] for item in rows)}), flush=True)
    return plan_id


def nearest_band(source, shape, transform, crs, fill):
    data = source.read(1, masked=True).filled(fill)
    result = np.full(shape, fill, dtype=data.dtype)
    reproject(data, result, src_transform=source.transform, src_crs=source.crs,
              src_nodata=fill, dst_transform=transform, dst_crs=crs, dst_nodata=fill,
              resampling=Resampling.nearest)
    return result


def science_quality(directory, root, plan, assets):
    sensor = plan["source"]["sensor"]
    support = load_support(root, sensor, plan["source"]["reference_year"])
    if plan["source"]["support_sha256"] != support.sha256:
        raise CollectionBlocked("BANTEN_GEE_PRIORITY_SUPPORT_CHANGED")
    summary, polygons, prefixes = [], [], []
    totals = Counter()
    with rasterio.open(support.local(root)) as base:
        inside, physical, clear = base.read((1, 2, 3)).astype(bool)
        result = np.zeros(base.shape, dtype="uint8")
        for index, item in enumerate(plan["selected"], 1):
            region = Window(*item["support_window"])
            prefix = f"scene-{index:02d}"
            file_by_band = {
                band: directory / assets[f"{prefix}-g{step:02d}-{band.lower().replace('_', '-')}"]["path"]
                for step, group in enumerate(item["window_groups"], 1) for band in group["bands"]
            }
            meaningful = verify_optical_window(file_by_band, sensor, region, base)
            row, col = region.toslices()
            gaps = inside[row, col] & ~clear[row, col]
            recovered = gaps & meaningful
            result[row, col][recovered] = 1
            counts = {"patch": prefix, "supported_gap_pixels": int(gaps.sum()),
                      "eligible_recovery_pixels": int(recovered.sum()),
                      "physical_gap_recovery_pixels": int((recovered & ~physical[row, col]).sum()),
                      "qa_gap_recovery_pixels": int((recovered & physical[row, col]).sum())}
            summary.append(counts)
            totals.update({key: value for key, value in counts.items() if key != "patch"})
            if recovered.any():
                polygons.append(box(*item["sample_bbox"]))
                prefixes.append(prefix)
        if not totals["eligible_recovery_pixels"]:
            raise CollectionBlocked("BANTEN_GEE_PRIORITY_NATIVE_QA_NO_GAP_GAIN")
        target = directory / "earth-engine/recoverable-gap-100m.tif"
        with rasterio.open(target, "w", **(base.profile | {"count": 1, "dtype": "uint8", "nodata": 0})) as output:
            output.write(result, 1)
    qa_doc = directory / "earth-engine/optical-gap-quality.json"
    report = {"scope": SCOPE, "qa_policy": QA_VERSION, "registered_mosaic_changed": False,
              "baseline_support_sha256": support.sha256, "grid_m": 100, "patches": summary,
              "patches_with_positive_gain": prefixes, **totals}
    checkpoint(qa_doc, encode(report))
    return (
        {"recoverable-gap-100m": pin(target, directory), "optic-gap-quality": pin(qa_doc, directory)},
        report, mapping(unary_union(polygons).intersection(boundary(root, province="banten"))),
    )


def verify_optical_window(files, sensor, region, base):
    from contextlib import ExitStack

    is_s2 = sensor == "sentinel-2"
    roles = ("B2", "B3", "B4", "B8", "B11", "B12") if is_s2 else ("SR_B2", "SR_B3", "SR_B4", "SR_B5", "SR_B6", "SR_B7")
    target_shape = (int(region.height), int(region.width))
    target_transform = base.window_transform(region)
    result = np.ones(target_shape, dtype=bool)
    with ExitStack() as stack:
        qa = stack.enter_context(rasterio.open(files["SCL" if is_s2 else "QA_PIXEL"]))
        sat = None if is_s2 else stack.enter_context(rasterio.open(files["QA_RADSAT"]))
        for band in roles:
            source = stack.enter_context(rasterio.open(files[band]))
            shape = source.shape
            qa_native = nearest_band(qa, shape, source.transform, source.crs, 0 if is_s2 else 1)
            sat_native = None if is_s2 else nearest_band(sat, shape, source.transform, source.crs, 65535)
            array = source.read(1, masked=True)
            valid = (~np.ma.getmaskarray(array)) & (array.data > 0) & usable_quality(sensor, qa_native, sat_native)
            aligned = np.zeros(target_shape, dtype="uint8")
            reproject(valid.astype("uint8"), aligned, src_transform=source.transform, src_crs=source.crs,
                      dst_transform=target_transform, dst_crs=base.crs, resampling=Resampling.nearest)
            result &= aligned.astype(bool)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sensor", choices=("sentinel-2", "landsat"))
    parser.add_argument("--plan-only", action="store_true")
    args = parser.parse_args()
    root = Path.cwd()
    collection = Collection(root)
    plan_id = plan_priority(collection, root, args.sensor)
    if not args.plan_only:
        report = collection.run(plan_id, approval="operator-banten-gee-optical-priority-2022",
                                max_bytes=(64 if args.sensor == "sentinel-2" else 32) * 1024**2)
        print(json.dumps({k: report.get(k) for k in ("plan_id", "status", "blockers", "transferred_bytes", "qc")}),
              flush=True)


if __name__ == "__main__":
    main()
