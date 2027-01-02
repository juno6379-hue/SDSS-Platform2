"""Earth Engine discovery and the bounded Banten MapBiomas intake in DataHub."""

import json
import os
import re
from contextlib import contextmanager
from datetime import date, timedelta
from itertools import combinations
from threading import Lock

from .collection_sources import CollectionBlocked

MAPBIOMAS = "earth-engine-mapbiomas-4-1"
SENTINEL2 = "earth-engine-sentinel-2-gaps"
LANDSAT = "earth-engine-landsat-gaps"
SENTINEL1 = "earth-engine-sentinel-1-flood"
COLLECTIONS = {
    SENTINEL2: ("COPERNICUS/S2_SR_HARMONIZED",),
    LANDSAT: ("LANDSAT/LC08/C02/T1_L2", "LANDSAT/LC09/C02/T1_L2"),
    SENTINEL1: ("COPERNICUS/S1_GRD",),
}
MAPBIOMAS_TERMS = "https://landy.mapbiomas.id/en/termsofuse"
SDK_LOCK = Lock()


@contextmanager
def session():
    project = os.getenv("SDSS_EARTH_ENGINE_PROJECT", "")
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project):
        raise CollectionBlocked("EARTH_ENGINE_PROJECT_REQUIRED")
    try:
        import ee
        from google.auth.exceptions import GoogleAuthError
        from google.auth.transport.requests import AuthorizedSession
        from requests import RequestException
    except ImportError as error:
        raise CollectionBlocked("EARTH_ENGINE_PYTHON_SDK_REQUIRED") from error

    try:
        try:
            credentials = ee.data.get_persistent_credentials().with_quota_project(project)
        except ee.EEException as error:
            raise CollectionBlocked("EARTH_ENGINE_LOCAL_AUTH_REQUIRED") from error
        with AuthorizedSession(credentials) as authorized:
            yield ee, project, credentials, authorized
    except GoogleAuthError as error:
        raise CollectionBlocked("EARTH_ENGINE_LOCAL_AUTH_REQUIRED") from error
    except ee.EEException as error:
        message = str(error).lower()
        code = "EARTH_ENGINE_REQUEST_FAILED"
        if "not registered" in message:
            code = "EARTH_ENGINE_PROJECT_NOT_REGISTERED"
        elif "429" in message or "rate limit" in message:
            code = "PROVIDER_HTTP_429"
        elif "permission" in message or "credential" in message:
            code = "EARTH_ENGINE_LOCAL_AUTH_REQUIRED"
        raise CollectionBlocked(code) from error
    except RequestException as error:
        raise CollectionBlocked("EARTH_ENGINE_REQUEST_FAILED") from error
    except ValueError as error:
        if re.fullmatch(r"(?:MAPBIOMAS_|EARTH_ENGINE_|PROVIDER_HTTP_)[A-Z0-9_]+", str(error)):
            raise CollectionBlocked(str(error)) from error
        raise


def inspect(key, info):
    from services.lcluc.banten_mapbiomas_earth_engine import ASSET_URL

    urls = ([ASSET_URL] if key == MAPBIOMAS else [
        f"https://earthengine.googleapis.com/v1/projects/earthengine-public/assets/{name}"
        for name in COLLECTIONS[key]
    ])
    try:
        with session() as (_, project, _, authorized):
            assets = []
            for url in urls:
                response = authorized.get(url, headers={"x-goog-user-project": project}, timeout=(6, 20))
                if response.status_code != 200:
                    raise CollectionBlocked(http_blocker(response))
                data = response.json()
                assets.append({"id": data["name"], "type": data["type"], "updated_at": data.get("updateTime")})
    except CollectionBlocked as error:
        return info | {"status": "BLOCKED", "blocker": str(error)}
    return info | {"status": "VERIFIED_REAL", "blocker": None,
                   "scope": "PROVIDER_METADATA_RESPONSE", "provider_assets": assets}


def http_blocker(response):
    if response.status_code == 429:
        return "PROVIDER_HTTP_429"
    if response.status_code == 403 and b"not registered" in response.content[:8192].lower():
        return "EARTH_ENGINE_PROJECT_NOT_REGISTERED"
    return f"EARTH_ENGINE_GET_HTTP_{response.status_code}"


def discover(key, root, polygon, boundary_sha, region, start, end, limit, info):
    if region != "banten":
        return [], False, info | {"blocker": "EARTH_ENGINE_BANTEN_ONLY"}
    if key == MAPBIOMAS:
        if not date(2024, 1, 1) <= start <= end <= date(2024, 12, 31):
            return [], False, info | {"blocker": "EARTH_ENGINE_MAPBIOMAS_2024_ONLY"}
        return mapbiomas_plan(root, info)

    observed = inspect(key, info)
    if observed["blocker"]:
        return [], False, observed
    if key in {SENTINEL2, LANDSAT} and start.year != end.year:
        return [], False, observed | {"blocker": "EARTH_ENGINE_OPTICAL_SAME_YEAR_REQUIRED"}
    images, more = bounded_images(key, polygon, start, end, limit)
    if key == SENTINEL1:
        pairs = flood_pairs(images, polygon)
        return pairs[:limit], more or len(pairs) > limit, observed | {
            "blocker": "EARTH_ENGINE_FLOOD_EVENT_AND_QC_REQUIRED",
            "scope": "METADATA_SAME_ORBIT_PAIRS_ONLY",
        }

    sensor = "sentinel-2" if key == SENTINEL2 else "landsat"
    try:
        candidates, support = gap_candidates(root, images, sensor, start.year, boundary_sha)
    except (OSError, ValueError, KeyError) as error:
        return [], more, observed | {"blocker": "EARTH_ENGINE_OPTICAL_SUPPORT_QC_REQUIRED",
                                     "support_error": type(error).__name__}
    return candidates[:limit], more or len(candidates) > limit, observed | {
        "blocker": "EARTH_ENGINE_OPTICAL_EXPORT_QC_REQUIRED",
        "scope": "METADATA_FOOTPRINT_OVERLAP_ONLY", "support": support,
    }


def mapbiomas_plan(root, info):
    from services.lcluc.banten_mapbiomas_earth_engine import run
    from services.lcluc.banten_mapbiomas_pilot import ASSET, BAND, BOUNDS, MAX_BYTES, PRODUCT

    try:
        with session() as (_, project, _, authorized):
            report = run(authorized, project, root)
    except CollectionBlocked as error:
        return [], False, info | {"blocker": str(error)}
    item = {"id": ASSET, "band": BAND, "sample_bbox": list(BOUNDS), "version": PRODUCT,
            "source_update_time": report["source_update_time"], "pixel_request": report["pixel_request"],
            "transfer_byte_cap": 2 * MAX_BYTES}
    return [item], False, info | {"blocker": None, "sample_bbox": list(BOUNDS),
                                  "scope": "MAPBIOMAS_2024_NATIVE_WINDOW", "terms": MAPBIOMAS_TERMS}


def bounded_images(key, polygon, start, end, limit):
    from shapely.geometry import box, mapping

    before = f"{start.isoformat()}T00:00:00Z"
    after = f"{(end + timedelta(days=1)).isoformat()}T00:00:00Z"
    # The SDK session is global. Serialize initialization and calls from the API's worker threads.
    with SDK_LOCK, session() as (ee, project, credentials, _):
        ee.Initialize(credentials=credentials, project=project)
        images, more = [], False
        for parent in COLLECTIONS[key]:
            page = ee.data.listImages({
                "parent": parent, "startTime": before, "endTime": after,
                "region": json.dumps(mapping(box(*polygon.bounds))),
                "pageSize": limit, "view": "FULL",
            })
            images.extend(page.get("images") or [])
            more |= bool(page.get("nextPageToken"))
        return images, more


def scene_identity(sensor, name):
    """Normalize the supplier product ID and the corresponding Earth Engine asset ID."""
    if sensor == "sentinel-2":
        date_tile = re.search(r"(20\d{6})T\d+_\d+T\d+_T(\d{2}[A-Z]{3})$", name)
        stac = re.search(r"(\d{2}[A-Z]{3})_(20\d{6})_", name)
        if date_tile:
            return date_tile[1], date_tile[2]
        if stac:
            return stac[2], stac[1]
    else:
        scene = re.search(r"(LC0[89])_(?:L2S[PR]_)?(\d{6})_(20\d{6})", name)
        if scene:
            return scene[1], scene[2], scene[3]
    return None


def gap_candidates(root, images, sensor, year, boundary_sha):
    import numpy as np
    import rasterio
    from rasterio.features import geometry_mask
    from shapely.geometry import mapping, shape
    from shapely.ops import transform

    from services.lcluc.annual_inputs import Pin
    from services.lcluc.banten_optical_intake import STAGING
    from services.lcluc.province_optical_plan import PROJECT

    path = root / STAGING / "annual" / sensor / str(year) / "receipt.json"
    data = json.loads(path.read_bytes())
    if (data["sensor"], data["year"], data["boundary_sha256"]) != (sensor, year, boundary_sha):
        raise ValueError("BANTEN_OPTICAL_RECEIPT_SCOPE_MISMATCH")
    support = Pin.model_validate(data["mosaics"]["support"])
    with rasterio.open(support.local(root)) as raster:
        if raster.crs.to_epsg() != 6933 or raster.count != 4 or raster.res != (100, 100):
            raise ValueError("BANTEN_SUPPORT_GRID_MISMATCH")
        inside, physical, clear = raster.read([1, 2, 3]).astype(bool)
        if (np.any(physical & ~inside) or np.any(clear & ~physical)
                or tuple(int(mask.sum()) for mask in (inside, physical, clear))
                != tuple(data[k] for k in ("aoi_pixels", "physical_pixels", "clear_pixels"))):
            raise ValueError("BANTEN_SUPPORT_COUNTER_MISMATCH")
        remaining = inside & ~clear
        held = {scene_identity(sensor, name) for name in data["native_receipts"]}
        candidates = []
        for image in images:
            name = image["name"]
            identity = scene_identity(sensor, name)
            if identity is None or identity in held or not image.get("geometry"):
                continue
            geometry = shape(image["geometry"])
            if geometry.is_empty or not geometry.is_valid:
                continue
            covered = geometry_mask([mapping(transform(PROJECT, geometry))], remaining.shape,
                                    raster.transform, invert=True)
            gap_pixels = int((covered & remaining).sum())
            if gap_pixels:
                candidates.append({"id": name, "acquired": image.get("startTime"),
                                   "potential_gap_pixels": gap_pixels})
    return sorted(candidates, key=lambda row: (-row["potential_gap_pixels"], row["id"])), {
        "sha256": support.sha256, "grid_m": 100, "year": year, "residual_gap_pixels": int(remaining.sum()),
    }


def flood_pairs(images, polygon):
    from shapely.geometry import shape

    scenes = []
    for image in images:
        props = image.get("properties", {})
        track = props.get("relativeOrbitNumber_start")
        orbit = props.get("orbitProperties_pass")
        pol = props.get("transmitterReceiverPolarisation")
        if (props.get("instrumentMode") == "IW" and props.get("resolution_meters") == 10
                and isinstance(pol, list) and {"VV", "VH"} <= set(pol)
                and type(track) is int and orbit in {"ASCENDING", "DESCENDING"}
                and image.get("startTime") and image.get("geometry")):
            geometry = shape(image["geometry"])
            if not geometry.is_empty and geometry.is_valid and geometry.intersects(polygon):
                scenes.append((image["startTime"], image["name"], orbit, track, geometry.intersection(polygon)))
    pairs = []
    for earlier, later in combinations(sorted(scenes, key=lambda scene: scene[:2]), 2):
        if (earlier[0][:10] != later[0][:10] and earlier[2:4] == later[2:4]
                and earlier[4].intersection(later[4]).area > 0):
            pairs.append({"id": f"{earlier[1]} + {later[1]}", "before": earlier[0], "after": later[0],
                          "acquired": later[0], "pass": later[2], "relative_orbit": later[3],
                          "product": "EARTH_ENGINE_CALIBRATED_GRD_DB"})
    return pairs


def acquire_mapbiomas(root, directory, plan, maximum, stage):
    from shapely.geometry import box, mapping

    from services.datahub.collection_pipeline import pin
    from services.lcluc.annual_inputs import Pin
    from services.lcluc.banten_mapbiomas_earth_engine import run
    from services.lcluc.banten_mapbiomas_pilot import PRODUCT, check_handoff

    item, = plan["selected"]
    folder = directory / "earth-engine"
    if not folder.exists():
        with session() as (_, project, _, authorized):
            run(authorized, project, root, folder, expected=item, max_bytes=maximum)
    try:
        receipt = json.loads((folder / "receipt.json").read_bytes())
        raw = Pin(path="raw.tif", sha256=receipt["raw"]["sha256"], bytes=receipt["raw"]["bytes"])
    except (OSError, KeyError, ValueError) as error:
        raise CollectionBlocked("EARTH_ENGINE_PILOT_RECEIPT_INVALID") from error
    qc = receipt["analysis_qc"]
    metadata = folder / "asset.json"
    analysis_name = receipt["analysis_file"]
    if analysis_name not in {"raw.tif", "native-qc.tif"}:
        raise CollectionBlocked("EARTH_ENGINE_PILOT_RECEIPT_INVALID")
    analysis = folder / analysis_name
    if (receipt["status"] != "NATIVE_QC_PASSED" or receipt["asset"] != item["id"]
            or receipt["source_update_time"] != item["source_update_time"]
            or receipt["pixel_request"] != item["pixel_request"]):
        raise CollectionBlocked("EARTH_ENGINE_ASSET_CHANGED_REPLAN_REQUIRED")
    raw_path = raw.local(folder)
    verified_qc = check_handoff(root, metadata, analysis, metadata_sha256=qc["source_metadata_sha256"],
                                raster_sha256=qc["sha256"])
    transferred = metadata.stat().st_size + raw_path.stat().st_size
    if transferred > maximum:
        raise CollectionBlocked("EARTH_ENGINE_PILOT_TRANSFER_BUDGET_EXHAUSTED")
    stage("NORMALIZE", transferred_bytes=transferred, transfer_scope="EARTH_ENGINE_NATIVE_GRID_PIXEL_RESPONSE")
    stage("QC", raw_assets={"raster": pin(raw_path, directory), "provider-metadata": pin(metadata, directory),
                             "provider-receipt": pin(folder / "receipt.json", directory)},
          standard_assets={"mapbiomas-2024": pin(analysis, directory)},
          qc=verified_qc | {"status": "PASS", "source_pixel_response": True, "terms": MAPBIOMAS_TERMS,
                            "scientific_scope": "BANTEN_PILOT_PRODUCT_COMPARISON"},
          coverage=mapping(box(*item["sample_bbox"])),
          model={"status": "PRODUCT_COMPARISON_REFERENCE_ONLY", "version": PRODUCT})
