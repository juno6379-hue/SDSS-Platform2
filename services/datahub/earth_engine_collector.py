"""Shared Banten discovery and bounded native-grid sample collection for Earth Engine."""

import argparse
import json
from collections import defaultdict
from dataclasses import replace
from datetime import timedelta
from itertools import product
from math import ceil, floor, hypot
from pathlib import Path

from .collection_sources import CollectionBlocked, canonical_digest, read_json
from .earth_engine_banten import SDK_LOCK, http_blocker, session
from .earth_engine_profiles import CUSTOM, PROFILES, PROVIDER, custom_profile

CAP = 2 * 1024**2
EDGE = 256
AFFINE = ("scaleX", "shearX", "translateX", "shearY", "scaleY", "translateY")
HIGH_RES_BOUNDS = (106.133, -6.147, 106.143, -6.137)
WATER_BOUNDS = (106.690431, -6.067182, 106.706431, -6.051182)
HIGH_RES = {"gee-sentinel-2-l2a", "gee-sentinel-2-cloud-score", "gee-sentinel-1-grd", "gee-dynamic-world",
            "gee-worldcover-2020", "gee-worldcover-2021"}


def local_crs(grid):
    from rasterio.crs import CRS

    if grid.get("crsCode") == "SR-ORG:6974":
        # MODIS sinusoidal native pixel grid. The request retains the provider code.
        return CRS.from_string("+proj=sinu +R=6371007.181 +units=m +no_defs")
    return CRS.from_user_input(grid.get("crsCode") or grid["crsWkt"])


def profile_for(key, year=None):
    profile = custom_profile() if key == CUSTOM else PROFILES[key]
    if key == "gee-mapbiomas-4-1" and year is not None:
        return replace(profile, bands=(f"classification_{year}",))
    return profile


def response_bytes(response, maximum):
    if maximum <= 0:
        raise CollectionBlocked("EARTH_ENGINE_SAMPLE_BUDGET_EXCEEDED")
    if response.status_code != 200:
        # The streamed error body is small and never reaches a public receipt.
        code = http_blocker(response)
        raise CollectionBlocked(code)
    result = bytearray()
    for block in response.iter_content(chunk_size=64 * 1024):
        result.extend(block)
        if len(result) > maximum:
            raise CollectionBlocked("EARTH_ENGINE_SAMPLE_RESPONSE_EXCEEDS_LIMIT")
    if not result:
        raise CollectionBlocked("EARTH_ENGINE_EMPTY_RESPONSE")
    return bytes(result)


def metadata(authorized, project, name, allowed, maximum=4 * 1024**2):
    if name != allowed and not name.startswith(allowed + "/"):
        raise CollectionBlocked("EARTH_ENGINE_ASSET_OUTSIDE_PROFILE")
    with authorized.get(PROVIDER + "projects/" + name.removeprefix("projects/"),
                        headers={"x-goog-user-project": project}, timeout=(8, 35), stream=True,
                        allow_redirects=False) as response:
        raw = response_bytes(response, maximum)
    document = read_json(raw)
    if document.get("name") != name:
        raise CollectionBlocked("EARTH_ENGINE_ASSET_ID_MISMATCH")
    return document, raw


def inventory(key, info, *, client=None):
    from contextlib import nullcontext

    try:
        profile = profile_for(key)
        if profile is None:
            raise CollectionBlocked("EARTH_ENGINE_CUSTOM_PROFILE_REQUIRED")
        with (nullcontext(client) if client else session()) as (_, project, _, authorized):
            doc, _ = metadata(authorized, project, profile.asset, profile.asset)
        if doc.get("type") != profile.kind:
            raise CollectionBlocked("EARTH_ENGINE_PROFILE_ASSET_TYPE_MISMATCH")
    except CollectionBlocked as error:
        return info | {"status": "BLOCKED", "blocker": str(error)}
    return info | {
        "status": "VERIFIED_REAL", "blocker": None, "scope": "PROVIDER_METADATA_RESPONSE",
        "provider_assets": [{"id": doc["name"], "type": doc["type"], "updated_at": doc.get("updateTime"),
                             "start_at": doc.get("startTime"), "end_at": doc.get("endTime")}],
    }


def native_windows(document, profile, bbox, *, edge=EDGE):
    from affine import Affine
    from rasterio.warp import transform_bounds

    source_bands = {item["id"]: item for item in document.get("bands", [])}
    buckets = defaultdict(list)
    grids = {}
    precisions = {}
    for name in profile.bands:
        try:
            source = source_bands[name]
            descriptor = source["dataType"]
            native = source["grid"]
            crs = local_crs(native)
            affine = Affine(*(native["affineTransform"].get(key, 0) for key in AFFINE))
            if affine.is_degenerate:
                raise ValueError("grid")
            west, south, east, north = transform_bounds("EPSG:4326", crs, *bbox, densify_pts=21)
            inverse = ~affine
            x_values, y_values = zip(*(inverse * corner for corner in product((west, east), (south, north))), strict=True)
            columns = native.get("dimensions", {}).get("width")
            rows = native.get("dimensions", {}).get("height")
            x, y = max(0, floor(min(x_values))), max(0, floor(min(y_values)))
            xmax, ymax = ceil(max(x_values)), ceil(max(y_values))
            right = min(columns, xmax) if columns else xmax
            bottom = min(rows, ymax) if rows else ymax
            width, height = right-x, bottom-y
            if not (0 < width <= edge and 0 < height <= edge):
                raise ValueError("dimensions")
            shifted = affine @ Affine.translation(x, y)
            grid = {
                **({"crsCode": native["crsCode"]} if native.get("crsCode") else {"crsWkt": native["crsWkt"]}),
                "dimensions": {"width": width, "height": height},
                "affineTransform": dict(zip(AFFINE, shifted[:6], strict=True)),
            }
        except (KeyError, TypeError, ValueError) as error:
            raise CollectionBlocked("EARTH_ENGINE_SAMPLE_BAND_GRID_UNAVAILABLE") from error
        # Mixed integer/float GeoTIFFs can promote QA bits to floating point.
        # Keep precision families separate on each unchanged pixel lattice.
        identity = canonical_digest({"grid": grid, "precision": descriptor["precision"]})
        buckets[identity].append(name)
        grids[identity] = grid
        precisions[name] = descriptor["precision"]
    return [{"grid": grids[key], "bands": names, "precisions": [precisions[name] for name in names]}
            for key, names in buckets.items()]


def profile_discovery(key, polygon, region, start, end, limit, info):
    from shapely.geometry import box, mapping, shape

    from services.lcluc.banten_mapbiomas_pilot import BOUNDS

    if region != "banten":
        return [], False, info | {"blocker": "EARTH_ENGINE_BANTEN_ONLY"}
    sample = WATER_BOUNDS if key.startswith("gee-jrc-") else HIGH_RES_BOUNDS if key in HIGH_RES else BOUNDS
    bbox = list(sample)
    if not polygon.covers(box(*bbox)):
        return [], False, info | {"blocker": "EARTH_ENGINE_SAMPLE_OUTSIDE_ONEMAP"}
    if key == "gee-mapbiomas-4-1" and (start.year != end.year or not 1990 <= start.year <= 2024):
        return [], False, info | {"blocker": "EARTH_ENGINE_HISTORICAL_YEAR_REQUIRED"}
    profile = profile_for(key, start.year)
    if profile is None:
        return [], False, info | {"blocker": "EARTH_ENGINE_CUSTOM_PROFILE_REQUIRED"}
    if profile.reference_year and (start.year != profile.reference_year or end.year != profile.reference_year):
        return [], False, info | {"blocker": "EARTH_ENGINE_PROFILE_REFERENCE_YEAR_REQUIRED"}
    info = info | {"profile": profile.summary()}
    try:
        with SDK_LOCK, session() as client:
            ee, project, credentials, authorized = client
            observed = inventory(key, info, client=client)
            if observed["blocker"]:
                return [], False, observed
            if profile.kind == "IMAGE_COLLECTION":
                ee.Initialize(credentials=credentials, project=project)
                arguments = {
                    "parent": profile.asset, "region": json.dumps(mapping(box(*bbox))),
                    "pageSize": min(limit * 3, 12), "view": "FULL",
                }
                filters = list(profile.filters)
                if key != "gee-glo30":
                    before = start.isoformat() + "T00:00:00Z"
                    after = (end + timedelta(days=1)).isoformat() + "T00:00:00Z"
                    # Select by acquisition start, including daily/composite products
                    # whose temporal support ends after the requested acquisition day.
                    filters += [f'startTime >= "{before}"', f'startTime < "{after}"']
                if filters:
                    arguments["filter"] = " AND ".join(filters)
                page = ee.data.listImages(arguments)
                names = [item["name"] for item in page.get("images") or []]
                more = bool(page.get("nextPageToken"))
            else:
                names, more = [profile.asset], False
            rows, excluded = [], []
            for name in names:
                doc, raw = metadata(authorized, project, name, profile.asset)
                try:
                    if doc.get("geometry") and not shape(doc["geometry"]).intersects(box(*bbox)):
                        raise CollectionBlocked("EARTH_ENGINE_SAMPLE_OUTSIDE_SCENE")
                    groups = native_windows(doc, profile, bbox)
                    props = doc.get("properties", {})
                    if key == "gee-sentinel-1-grd" and not (
                        props.get("instrumentMode") == "IW" and props.get("resolution_meters") == 10
                        and {"VV", "VH"} <= set(props.get("transmitterReceiverPolarisation", []))
                    ):
                        raise CollectionBlocked("EARTH_ENGINE_VV_VH_IW_REQUIRED")
                except CollectionBlocked as error:
                    excluded.append({"id": name, "reason": str(error)})
                    continue
                limit_bytes = len(raw) + len(groups) * (CAP * 2)
                rows.append({"id": name, "acquired": doc.get("startTime"), "updated_at": doc.get("updateTime"),
                             "window_groups": groups, "transfer_byte_cap": limit_bytes,
                             "properties": {k: props[k] for k in ("model", "scenario", "version",
                                             "PROCESSING_LEVEL", "orbitProperties_pass",
                                             "relativeOrbitNumber_start") if k in props}})
    except CollectionBlocked as error:
        return [], False, info | {"blocker": str(error)}
    return rows[:limit], more or len(rows) > limit, observed | {"scope": "EARTH_ENGINE_BANTEN_NATIVE_SAMPLE",
                                    "sample_bbox": bbox, "excluded": excluded,
                                    "blocker": None if rows else "EARTH_ENGINE_SAMPLE_NO_ELIGIBLE_ASSET"}


def band_arrays(path, mask_path, group):
    import numpy as np
    import rasterio
    from affine import Affine
    from rasterio.crs import CRS

    grid = group["grid"]
    transform = Affine(*(grid["affineTransform"][key] for key in AFFINE))
    crs = local_crs(grid)
    allowed_crs = [crs]
    if grid.get("crsCode") == "SR-ORG:6974":
        # Earth Engine's GeoTIFF writer can tag this particular CRS with an
        # ellipsoidal WGS84 datum. Keep the TIFF, but normalize the analysis CRS
        # using the documented MODIS sphere after verifying its exact affine.
        allowed_crs.append(CRS.from_string("+proj=sinu +datum=WGS84 +units=m +no_defs"))
    shape = (grid["dimensions"]["height"], grid["dimensions"]["width"])
    tolerance = min(hypot(transform.a, transform.d), hypot(transform.b, transform.e)) * 1e-6
    with (rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"),
          rasterio.open(path) as src, rasterio.open(mask_path) as mask):
        for dataset in (src, mask):
            if (dataset.driver != "GTiff" or dataset.shape != shape or dataset.crs not in allowed_crs
                    or dataset.count != len(group["bands"])
                    or not dataset.transform.almost_equals(transform, precision=tolerance)):
                raise CollectionBlocked("EARTH_ENGINE_SAMPLE_RASTER_GRID_MISMATCH")
        values, masks = src.read(), mask.read()
        if not np.all((masks == 0) | (masks == 1)):
            raise CollectionBlocked("EARTH_ENGINE_SAMPLE_MASK_INVALID")
        return src.profile | {"crs": crs}, values, masks.astype(bool)


def acquire(directory, plan, maximum, stage, stop, *, root):
    from services.datahub.collection_pipeline import checkpoint, encode, pin, utcnow
    from services.lcluc.annual_inputs import Pin

    key = plan["source"]["id"]
    profile = profile_for(key, int(plan["start"][:4]))
    if profile is None:
        raise CollectionBlocked("EARTH_ENGINE_CUSTOM_PROFILE_REQUIRED")
    if plan["source"]["profile"] != profile.summary():
        raise CollectionBlocked("EARTH_ENGINE_PROFILE_CHANGED_REPLAN_REQUIRED")

    from services.datahub import banten_gee_priority_optical as priority

    optical = plan["scope"] == priority.SCOPE
    native_edge = priority.NATIVE_EDGE if optical else EDGE
    response_cap = priority.CAP if optical else CAP
    raw_assets, standard_assets, checks = {}, {}, []
    total = 0
    with SDK_LOCK, session() as (ee, project, credentials, authorized):
        ee.Initialize(credentials=credentials, project=project)
        for index, item in enumerate(plan["selected"], 1):
            stop()
            name = item["id"]
            prefix = f"scene-{index:02d}"
            folder = directory / "earth-engine" / prefix
            folder.mkdir(parents=True, exist_ok=True)
            meta_file = folder / "asset.json"
            doc, raw = metadata(authorized, project, name, profile.asset, max(0, maximum - total))
            windows = native_windows(doc, profile, item.get("sample_bbox", plan["source"]["sample_bbox"]), edge=native_edge)
            if doc.get("updateTime") != item["updated_at"] or windows != item["window_groups"]:
                raise CollectionBlocked("EARTH_ENGINE_ASSET_CHANGED_REPLAN_REQUIRED")
            if meta_file.exists():
                if read_json(meta_file.read_bytes()) != doc:
                    raise CollectionBlocked("EARTH_ENGINE_ASSET_CHANGED_REPLAN_REQUIRED")
            else:
                checkpoint(meta_file, raw)
            total += meta_file.stat().st_size
            raw_assets[f"{prefix}-metadata"] = pin(meta_file, directory)
            for index_group, group in enumerate(windows, 1):
                role = f"{prefix}-g{index_group:02d}"
                source_path, mask_path = folder / f"{role}-raw.tif", folder / f"{role}-mask-positive.tif"
                seal_path = folder / f"{role}-pins-positive.json"
                raw_seal = folder / f"{role}-source-pin.json"
                legacy_seal = folder / f"{role}-pins.json"
                if seal_path.is_file():
                    sealed = read_json(seal_path.read_bytes())
                    for role_key, path in (("raw", source_path), ("mask", mask_path)):
                        if Pin.model_validate(sealed[role_key]).local(directory) != path:
                            raise CollectionBlocked("EARTH_ENGINE_SAMPLE_PIN_MISMATCH")
                    total += source_path.stat().st_size + mask_path.stat().st_size
                else:
                    if total >= maximum:
                        raise CollectionBlocked("EARTH_ENGINE_SAMPLE_BUDGET_EXCEEDED")
                    request = {"fileFormat": "GEO_TIFF", "grid": group["grid"]}
                    if raw_seal.is_file() or legacy_seal.is_file():
                        raw_record = read_json(raw_seal.read_bytes()) if raw_seal.is_file() else read_json(legacy_seal.read_bytes())["raw"]
                        if Pin.model_validate(raw_record).local(directory) != source_path:
                            raise CollectionBlocked("EARTH_ENGINE_SAMPLE_PIN_MISMATCH")
                    else:
                        with authorized.post(PROVIDER + name + ":getPixels",
                                             headers={"x-goog-user-project": project}, stream=True,
                                             timeout=(8, 40), allow_redirects=False,
                                             json=request | {"bandIds": group["bands"]}) as response:
                            data = response_bytes(response, min(response_cap, maximum-total))
                        checkpoint(source_path, data)
                        checkpoint(raw_seal, encode(pin(source_path, directory)))
                    total += source_path.stat().st_size
                    if total >= maximum:
                        raise CollectionBlocked("EARTH_ENGINE_SAMPLE_BUDGET_EXCEEDED")
                    # EE masks can be fractional (for example JRC water occurrence).
                    # Preserve all positive validity weights before integer encoding.
                    mask_request = request | {
                        "expression": ee.Image(name).select(group["bands"]).mask().unmask(0).gt(0).uint8(),
                    }
                    mask_bytes = ee.data.computePixels(mask_request)
                    if not mask_bytes or len(mask_bytes) > min(response_cap, maximum-total):
                        raise CollectionBlocked("EARTH_ENGINE_SAMPLE_BUDGET_EXCEEDED")
                    total += len(mask_bytes)
                    checkpoint(mask_path, mask_bytes)
                    checkpoint(seal_path, encode({"raw": pin(source_path, directory), "mask": pin(mask_path, directory)}))
                if total > maximum:
                    raise CollectionBlocked("EARTH_ENGINE_SAMPLE_BUDGET_EXCEEDED")
                stage("ACQUIRE", status="RUNNING", transferred_bytes=total)
                raw_assets[f"{role}-source"] = pin(source_path, directory)
                raw_assets[f"{role}-mask"] = pin(mask_path, directory)
                raster_profile, arrays, masks = band_arrays(source_path, mask_path, group)
                stats, pins = normalize_bands(folder, directory, role, group, raster_profile, arrays, masks)
                checks.extend(stats)
                standard_assets.update(pins)

    missing = [band for band in profile.bands
               if not any(row["valid_pixels"] for row in checks if row["band"] == band)]
    evidence = directory / "earth-engine" / "quality.json"
    checkpoint(evidence, encode({"checked_at": utcnow(), "source": profile.summary(),
                                "per_band": checks, "mask_rule": "provider_mask_gt_zero", "missing_valid_bands": missing,
                                "scope": "PRIVATE_NATIVE_SAMPLE_QC"}))
    if missing:
        stage("QC", status="RUNNING", qc={"status": "BLOCKED", "technical_profile": "earth-engine-native-sample/1",
                                        "missing_valid_bands": missing})
        raise CollectionBlocked("EARTH_ENGINE_SAMPLE_NO_VALID_PIXELS")
    standard_assets["quality"] = pin(evidence, directory)
    from shapely.geometry import box, mapping

    coverage = mapping(box(*plan["source"]["sample_bbox"]))
    model = {"status": "GEE_PRIVATE_NATIVE_SAMPLE_ONLY"}
    timestamps = sorted(item["acquired"] for item in plan["selected"] if item.get("acquired"))
    grid_ids = sorted({group["grid"].get("crsCode") or "WKT" for item in plan["selected"] for group in item["window_groups"]})
    qc = {"status": "PASS", "technical_profile": "earth-engine-native-sample/1",
          "crs": " · ".join(grid_ids),
          "bands": len(checks), "scene_count": len(plan["selected"]), "source_masks_verified": True,
          "mask_rule": "provider_mask_gt_zero", "scientific_scope": "PRIVATE_NATIVE_SAMPLE_QC",
          "acquired": timestamps[0] if timestamps else None, "acquired_end": timestamps[-1] if timestamps else None}
    if optical:
        overlay, optical_qc, coverage = priority.science_quality(directory, root, plan, standard_assets)
        standard_assets.update(overlay)
        qc.update(optical_qc, technical_profile=priority.PROFILE,
                  scientific_scope="BANTEN_GAP_ELIGIBLE_NATIVE_QA")
        model = {"status": "GAP_COMPOSITE_INPUT_READY"}
    stage("NORMALIZE", transferred_bytes=total, transfer_scope="EARTH_ENGINE_NATIVE_SAMPLE_PLUS_VALIDITY")
    stage("QC", raw_assets=raw_assets, standard_assets=standard_assets, coverage=coverage, model=model, qc=qc)


def normalize_bands(folder, directory, role, group, profile, arrays, masks):
    import numpy as np
    import rasterio

    from services.datahub.collection_pipeline import pin

    stats, pins = [], {}
    for band, precision, values, mask in zip(group["bands"], group["precisions"], arrays, masks, strict=True):
        valid = values[mask]
        if not np.isfinite(valid).all() or (precision == "INT" and values.dtype.kind not in "iu"):
            raise CollectionBlocked("EARTH_ENGINE_SAMPLE_BAND_DOMAIN_INVALID")
        key = f"{role}-{band.lower().replace('_', '-')}"
        output = folder / f"{key}.tif"
        # An internal mask preserves valid numeric zero and keeps validity in the hashed TIFF.
        with (rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True),
              rasterio.open(output, "w", **(profile | {"count": 1, "nodata": None, "compress": "DEFLATE"})) as file):
            file.write(values, 1)
            file.write_mask(mask.astype("uint8") * 255)
        pins[key] = pin(output, directory)
        stats.append({"role": key, "band": band, "valid_pixels": int(valid.size), "total_pixels": int(values.size),
                      "native_dtype": str(values.dtype),
                      "minimum": valid.min().item() if valid.size else None,
                      "maximum": valid.max().item() if valid.size else None})
    return stats, pins


def main():
    from services.datahub.collection_pipeline import checkpoint, encode, utcnow
    from services.datahub.collection_sources import source_info

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with session() as client:
        records = [inventory(key, source_info(key), client=client) for key in PROFILES]
    checkpoint(args.output, encode({"schema": "sdss-gee-banten-catalog/1", "region": "banten",
                                    "checked_at": utcnow(), "products": records}))
    print(json.dumps({"verified": sum(row["status"] == "VERIFIED_REAL" for row in records),
                      "blocked": [{"id": row["id"], "reason": row["blocker"]}
                                  for row in records if row["status"] == "BLOCKED"]}))


if __name__ == "__main__":
    main()
