"""Bounded collection profiles for the SDSS DataHub."""

from dataclasses import dataclass
from datetime import date
from urllib.parse import urlencode

import httpx

from .earth_engine_profiles import CUSTOM, PROFILES, custom_profile

PC = "https://planetarycomputer.microsoft.com/api/stac/v1"
CDSE = "https://stac.dataspace.copernicus.eu/v1"
BIG = "https://geoservices.big.go.id/rbi/rest/services"
DEM = "https://geoservices.big.go.id/raster/rest/services/DEMNAS/DEM_Indonesia/ImageServer"
ADMIN = f"{BIG}/BATASWILAYAH/BATAS_WILAYAH/MapServer"


class CollectionBlocked(ValueError):
    pass


@dataclass(frozen=True)
class Source:
    name: str
    protocol: str
    endpoint: str = ""
    collection: str = ""
    model: str = ""
    blocker: str = ""


SOURCES = {
    "earth-engine-mapbiomas-4-1": Source(
        "MapBiomas 4.1 · 반텐 2024", "Earth Engine", "https://github.com/mapbiomas/user-toolkit",
        model="lcluc-product-comparison",
    ),
    "earth-engine-sentinel-2-gaps": Source(
        "Sentinel-2 · 반텐 연차 공백", "Earth Engine",
        "https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED",
        model="regional-optical-mosaic",
    ),
    "earth-engine-landsat-gaps": Source(
        "Landsat · 반텐 연차 공백", "Earth Engine",
        "https://developers.google.com/earth-engine/datasets/catalog/LANDSAT_LC08_C02_T1_L2",
        model="regional-optical-mosaic",
    ),
    "earth-engine-sentinel-1-flood": Source(
        "Sentinel-1 · 반텐 침수 후보", "Earth Engine",
        "https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S1_GRD",
        model="flood-observation",
    ),
    "big-admin-province": Source("BIG 주 경계", "ArcGIS REST", f"{ADMIN}/12", model="lcluc-aoi"),
    "big-admin-district": Source("BIG 군·시 경계", "ArcGIS REST", f"{ADMIN}/13", model="lcluc-aoi"),
    "big-admin-subdistrict": Source("BIG 읍·면 경계", "ArcGIS REST", f"{ADMIN}/14"),
    "big-admin-village": Source("BIG 마을 경계", "ArcGIS REST", f"{ADMIN}/15"),
    "big-rbi": Source("BIG RBI 기본도", "ArcGIS MapServer", f"{BIG}/BASEMAP/Rupabumi_Indonesia/MapServer", blocker="RBI_LAYER_MUST_BE_PINNED"),
    "big-rbi-toponym-25k": Source("BIG RBI 지명 1:25,000", "ArcGIS REST", f"{BIG}/BASEMAP/Rupabumi_Indonesia/MapServer/7"),
    "big-coastline": Source("BIG 1:25,000 해안선", "ArcGIS REST", f"{BIG}/GARISPANTAI/GarisPantai_25K/MapServer/0"),
    "big-demnas": Source("BIG DEMNAS 수치 표본", "ArcGIS ImageServer", DEM),
    "kemendagri": Source("Kemendagri 행정구역 코드", "File", blocker="KEMENDAGRI_DATED_CODES_UNVERIFIED"),
    "landsat-sr": Source("Landsat Level-2 SR", "STAC", PC, "landsat-c2-l2", "regional-optical-mosaic"),
    "landsat-st": Source("Landsat Level-2 ST", "STAC", PC, "landsat-c2-l2"),
    "sentinel-1-grd": Source("Sentinel-1 GRD", "STAC", CDSE, "sentinel-1-grd", blocker="SAR_NORMALIZATION_UNVERIFIED"),
    "sentinel-2-l2a": Source("Sentinel-2 L2A", "STAC", PC, "sentinel-2-l2a", "regional-optical-mosaic"),
    "sentinel-3-lst": Source("Sentinel-3 SLSTR LST", "STAC", CDSE, "sentinel-3-sl-2-lst-ntc", blocker="S3_LST_NATIVE_QC_UNVERIFIED"),
    "sentinel-3-sst": Source("Sentinel-3 SLSTR SST", "STAC", CDSE, "sentinel-3-sl-2-wst-ntc", blocker="S3_SST_NATIVE_QC_UNVERIFIED"),
    "sentinel-3-olci": Source("Sentinel-3 OLCI LFR", "STAC", CDSE, "sentinel-3-olci-2-lfr-ntc", blocker="S3_OLCI_NATIVE_QC_UNVERIFIED"),
    "sentinel-3-frp": Source("Sentinel-3 SLSTR FRP", "STAC", CDSE, "sentinel-3-sl-2-frp-ntc", blocker="S3_FRP_NATIVE_QC_UNVERIFIED"),
    "wfs": Source("WFS 벡터", "WFS", blocker="OFFICIAL_WFS_LAYER_NOT_CONFIGURED"),
    "ogc-features": Source("OGC API Features 벡터", "OGC API Features", blocker="OFFICIAL_OGC_COLLECTION_NOT_CONFIGURED"),
    "map-preview": Source("지도 미리보기", "WMS/WMTS", blocker="PREVIEW_ONLY"),
}

SOURCES.update({
    key: Source(product.label, "Earth Engine", product.docs, model="GEE_PRIVATE_NATIVE_SAMPLE_ONLY")
    for key, product in PROFILES.items()
})
SOURCES[CUSTOM] = Source("기관 승인 Earth Engine 자산", "Earth Engine")

SR = ("blue", "green", "red", "nir08", "swir16", "swir22", "qa_pixel", "qa_radsat")
S2 = ("B01", "B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B09", "B11", "B12", "SCL", "product-metadata")
NATIVE_S2 = dict.fromkeys(("B02", "B03", "B04", "B08"), 10) | dict.fromkeys(
    ("B05", "B06", "B07", "B8A", "B11", "B12", "SCL"), 20
) | dict.fromkeys(("B01", "B09"), 60)
MAX_JSON = 12 * 1024**2


def get_bytes(url, params=None, *, maximum=MAX_JSON):
    try:
        with httpx.stream("GET", url, params=params, timeout=httpx.Timeout(25, connect=6), trust_env=False) as reply:
            if reply.status_code != 200:
                raise CollectionBlocked(f"PROVIDER_HTTP_{reply.status_code}")
            if int(reply.headers.get("content-length", "0")) > maximum:
                raise CollectionBlocked("PROVIDER_RESPONSE_EXCEEDS_LIMIT")
            raw = bytearray()
            for block in reply.iter_bytes():
                raw.extend(block)
                if len(raw) > maximum:
                    raise CollectionBlocked("PROVIDER_RESPONSE_EXCEEDS_LIMIT")
            return bytes(raw)
    except httpx.HTTPError as error:
        raise CollectionBlocked("PROVIDER_CONNECTION_UNAVAILABLE") from error


def read_json(raw):
    import json

    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError) as error:
        raise CollectionBlocked("PROVIDER_JSON_INVALID") from error
    if not isinstance(value, dict) or value.get("error"):
        raise CollectionBlocked("PROVIDER_QUERY_FAILED")
    return value


def source_info(key):
    source = SOURCES[key]
    endpoint = source.endpoint
    blocker = source.blocker
    if source.protocol in {"WFS", "OGC API Features"}:
        from .collection_vector_protocols import configuration

        try:
            configured = configuration(source.protocol)
        except CollectionBlocked as error:
            configured = None
            blocker = str(error)
        if configured:
            endpoint, _ = configured
            blocker = ""
    if source.protocol == "STAC":
        endpoint = f"{endpoint}/collections/{source.collection}" if source.collection else ""
    name = source.name
    product = PROFILES.get(key)
    if key == CUSTOM:
        try:
            product = custom_profile()
        except CollectionBlocked as error:
            blocker = str(error)
        if product:
            name, endpoint = product.label, product.docs
        elif not blocker:
            blocker = "EARTH_ENGINE_CUSTOM_PROFILE_REQUIRED"
    return {
        "id": key, "name": name, "protocol": source.protocol, "endpoint": endpoint or None,
        "model": source.model or None, "blocker": blocker or None,
        **({"profile": product.summary()} if product else {"profile": {
            "group": "기관 자산", "cadence": "기관 승인 버전별", "usage": "승인된 전용 자산",
            "asset": None, "bands": [], "units": "기관 계약에 따름",
            "suggested_start": "2024-01-01", "suggested_end": "2024-12-31",
        }} if key == CUSTOM else {}),
    }


def inspect(key):
    info = source_info(key)
    endpoint = info["endpoint"]
    if key in PROFILES or key == CUSTOM:
        from .earth_engine_collector import inventory

        return inventory(key, info)
    if not endpoint:
        return info | {"status": "BLOCKED"}
    if info["protocol"] == "Earth Engine":
        from .earth_engine_banten import inspect as inspect_earth_engine

        return inspect_earth_engine(key, info)
    if info["protocol"] in {"WFS", "OGC API Features"}:
        from .collection_vector_protocols import metadata

        return info | metadata(info["protocol"]) | {"status": "VERIFIED_REAL", "scope": "PROVIDER_METADATA_RESPONSE"}
    payload = read_json(get_bytes(endpoint, None if info["protocol"] == "STAC" else {"f": "json"}))
    return info | {
        "status": "VERIFIED_REAL", "scope": "PROVIDER_METADATA_RESPONSE",
        "provider_id": payload.get("id"), "title": payload.get("title") or payload.get("name"),
        "license": payload.get("license"), "geometry_type": payload.get("geometryType"),
        "provider_version": payload.get("version") or payload.get("currentVersion"),
        "updated_at": (payload.get("editingInfo") or {}).get("lastEditDate"),
        "layers": [{"id": layer["id"], "name": layer["name"]} for layer in payload.get("layers", [])],
    }


def time_window(start, end):
    if start > end or (end - start).days > 366:
        raise CollectionBlocked("DATE_RANGE_MUST_BE_WITHIN_ONE_YEAR")
    return f"{start.isoformat()}T00:00:00Z/{end.isoformat()}T23:59:59.999999Z"


def science_item(item):
    return {key: item.get(key) for key in ("id", "collection", "geometry", "properties", "assets")}


def stac_rows(key, polygon, start, end, limit):
    from shapely.geometry import shape

    src = SOURCES[key]
    assets = SR if key == "landsat-sr" else S2 if key == "sentinel-2-l2a" else ()
    params = {"collections": src.collection, "bbox": ",".join(map(str, polygon.bounds)),
              "limit": 40, "datetime": time_window(start, end)}
    result = read_json(get_bytes(f"{src.endpoint}/search", params))
    rows = []
    for item in result.get("features", []):
        properties = item.get("properties") or {}
        item_id = item.get("id")
        timestamp = properties.get("datetime") or properties.get("start_datetime") or ""
        if not isinstance(item_id, str) or item.get("collection") != src.collection or not item.get("geometry"):
            continue
        try:
            acquired = date.fromisoformat(timestamp[:10])
            footprint = shape(item["geometry"])
            if not start <= acquired <= end or not footprint.is_valid or polygon.intersection(footprint).area <= 0:
                continue
        except (ValueError, TypeError, KeyError):
            continue
        platform = properties.get("platform")
        requirements = assets
        if key == "landsat-st":
            level = properties.get("landsat:processing_level")
            if level not in ("L2SP", "l2sp") and "_L2SP_" not in item_id:
                continue
            requirements = ("lwir11" if platform in ("landsat-8", "landsat-9") else "lwir", "qa", "qa_pixel", "qa_radsat")
        available = item.get("assets", {})
        missing = sorted(set(requirements).difference(available))
        if key in ("landsat-sr", "landsat-st") and platform not in ("landsat-8", "landsat-9"):
            missing.append("LEGACY_SENSOR_BAND_MAPPING_UNVERIFIED")
        if key == "sentinel-1-grd":
            mode = properties.get("sar:instrument_mode")
            pol = set(properties.get("sar:polarizations") or ())
            if mode != "IW" or not {"VV", "VH"} <= pol:
                continue
        rows.append({
            "id": item_id, "acquired": timestamp, "platform": platform, "license": properties.get("license"),
            "cloud_cover": properties.get("eo:cloud_cover"), "required_assets": list(requirements),
            "missing_assets": missing, "assets_found": sorted(available), "geometry": item["geometry"],
            "item_sha256": canonical_digest(item),
            "science_sha256": canonical_digest(science_item(item)),
        })
    return rows[:limit], len(rows) > limit or any(link.get("rel") == "next" for link in result.get("links", []))


def vector_url(source, polygon, *, ids=None, where="1=1"):
    import json

    xmin, ymin, xmax, ymax = polygon.bounds
    base = {
        "where": where, "geometry": json.dumps({"xmin": xmin, "ymin": ymin, "xmax": xmax, "ymax": ymax,
                                                 "spatialReference": {"wkid": 4326}}),
        "geometryType": "esriGeometryEnvelope", "inSR": 4326, "spatialRel": "esriSpatialRelIntersects",
    }
    if ids is None:
        base.update(f="json", returnIdsOnly="true")
    else:
        base.update(f="geojson", outSR=4326, outFields="*", objectIds=",".join(map(str, ids)))
    return f"{source.endpoint}/query?{urlencode(base)}"


def demnas_window(polygon, metadata):
    from math import floor, isclose

    extent = metadata.get("extent", {})
    spatial = extent.get("spatialReference", {})
    if (spatial.get("latestWkid", spatial.get("wkid")) != 4326 or metadata.get("pixelType") != "F32"
            or any(not isinstance(metadata.get(key), (int, float)) for key in ("pixelSizeX", "pixelSizeY"))):
        raise CollectionBlocked("DEMNAS_NATIVE_GRID_UNVERIFIED")
    dx, dy = metadata["pixelSizeX"], metadata["pixelSizeY"]
    if not 0 < dx < 0.001 or not isclose(dx, dy, rel_tol=1e-6):
        raise CollectionBlocked("DEMNAS_NATIVE_PIXEL_SIZE_UNVERIFIED")
    center = polygon.representative_point()
    half = 128
    xmin = extent["xmin"] + (floor((center.x - extent["xmin"]) / dx) - half) * dx
    ymin = extent["ymin"] + (floor((center.y - extent["ymin"]) / dy) - half) * dy
    return {"id": "demnas-native-grid-256", "bbox": [xmin, ymin, xmin + dx * 256, ymin + dy * 256],
            "pixel_size_degrees": [dx, dy], "width": 256, "height": 256}


def canonical_digest(value):
    import json
    from hashlib import sha256

    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()).hexdigest()
