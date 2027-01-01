"""Project institution-authorized dataset nodes into a bounded catalog snapshot."""

from collections import Counter
from datetime import datetime, timezone
from math import isfinite
from urllib.parse import urlsplit

from services.datahub.earth_engine_profiles import CUSTOM, PROFILES

from .store import DIGEST, StorageError

MAX_DATASETS = 2000
ACCESS = {"PUBLIC", "PRIVATE", "RESTRICTED", "CONFIDENTIAL"}
QC_RESULTS = {
    "PASS": "PASS", "PASS_NATIVE_FILES": "PASS", "VALIDATED": "PASS", "WARNING": "WARNING",
    "PASS_NUMERIC_DATUM_PENDING": "WARNING", "FAIL": "FAIL", "REJECTED": "FAIL",
}
PROVIDERS = {
    "geoservices.big.go.id": ("id-big", "BIG"),
    "planetarycomputer.microsoft.com": ("microsoft-planetary-computer", "Microsoft Planetary Computer"),
    "stac.dataspace.copernicus.eu": ("copernicus-data-space", "Copernicus Data Space Ecosystem"),
}
SOURCE_HOSTS = {
    **dict.fromkeys(("big-admin-province", "big-admin-district", "big-admin-subdistrict", "big-admin-village",
                    "big-rbi", "big-rbi-toponym-25k", "big-coastline", "big-demnas"), "geoservices.big.go.id"),
    **dict.fromkeys(("landsat-sr", "landsat-st", "sentinel-2-l2a"), "planetarycomputer.microsoft.com"),
    **dict.fromkeys(("sentinel-1-grd", "sentinel-3-lst", "sentinel-3-sst", "sentinel-3-olci", "sentinel-3-frp",
                     "sentinel-3-olci-water"),
                    "stac.dataspace.copernicus.eu"),
}
PROVINCES = {"banten": "Banten", "west_java": "West Java", "east_java": "East Java",
             "south_sulawesi": "South Sulawesi", "gorontalo": "Gorontalo", "southeast_sulawesi": "Southeast Sulawesi"}
EARTH_ENGINE_PRODUCERS = {
    "COPERNICUS": "Copernicus", "LANDSAT": "USGS", "MODIS": "NASA LP DAAC",
    "FIRMS": "NASA LANCE", "JRC": "European Commission JRC and Google", "UCSB-CHG": "UCSB Climate Hazards Center",
    "NASA": "NASA", "ECMWF": "ECMWF Copernicus Climate Change Service", "ESA": "European Space Agency",
    "GOOGLE": "Google", "USGS": "USGS", "OpenLandMap": "OpenLandMap",
}
UNREGISTERED = {"PLAN_READY", "BLOCKED", "PARTIAL", "QUEUED", "RUNNING", "STAGING_VALIDATED"}


def record(value):
    return value if isinstance(value, dict) else {}


def text(value):
    return value[:320] if isinstance(value, str) and value.strip() else None


def official_source(source):
    """Identify providers through the sealed source profile ID and its service hostname."""
    endpoint = source.get("endpoint")
    source_id = text(source.get("id"))
    if not source_id:
        return None, None
    if source.get("protocol") == "Earth Engine":
        profile = PROFILES.get(source_id)
        if ((profile and endpoint == profile.docs and record(source.get("profile")).get("asset") == profile.asset)
                or (source_id == CUSTOM and record(source.get("profile")).get("asset"))
                or (source_id == "earth-engine-mapbiomas-4-1-province"
                    and source.get("asset") == PROFILES["gee-mapbiomas-4-1"].asset)
                or (source_id == "earth-engine-mapbiomas-4-1" and endpoint == "https://github.com/mapbiomas/user-toolkit")):
            return "google-earth-engine", "Google Earth Engine"
    if not isinstance(endpoint, str):
        return None, None
    try:
        url = urlsplit(endpoint)
    except ValueError:
        return None, None
    host = SOURCE_HOSTS.get(source_id)
    if host and url.scheme == "https" and url.hostname == host and not url.username and not url.password:
        return PROVIDERS[host]
    return None, None


def observed_on(qc, field="acquired"):
    value = text(qc.get(field))
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    return stamp.astimezone(timezone.utc).date().isoformat() if stamp.tzinfo else None


def project_dataset(row):
    """Allowlist catalog fields so receipts, asset paths and signed URLs stay server-side."""
    doc = row["document"]
    if text(doc.get("status")) in UNREGISTERED:
        return None
    key = row["node_key"]
    schema = doc.get("schema")
    source = record(doc.get("source"))
    qc = record(doc.get("qc"))
    model = record(doc.get("model"))
    region = text(doc.get("region"))
    year = doc.get("year")
    provider_id, provider = official_source(source) if schema == "sdss-datahub-dataset/1" else (None, None)
    title = text(doc.get("title")) or text(doc.get("name")) or text(source.get("name")) or key
    file_format = text(doc.get("file_format"))
    data_type = text(doc.get("data_type"))
    theme = text(doc.get("theme"))
    crs = text(doc.get("crs"))
    from_date = text(doc.get("start_date"))
    to_date = text(doc.get("end_date"))
    product_id = None
    receipt_id = None
    receipt_sha256 = None
    qa_policy = None
    qa_valid_fraction = None
    gap_pixels, gap_grid = None, None
    pipeline, producer = None, None
    publication = text(doc.get("publication_state"))
    if schema == "sdss-datahub-dataset/1":
        product_id = text(source.get("id")) if provider_id else None
        if text(source.get("geometry_type")) in {"esriGeometryPolygon", "esriGeometryPolyline", "esriGeometryPoint"}:
            file_format, data_type, crs = "GeoJSON", "벡터", "OGC:CRS84"
        elif source.get("protocol") == "STAC":
            data_type = "위성영상"
        elif provider_id == "google-earth-engine":
            profile = record(source.get("profile"))
            pipeline = "Google Earth Engine"
            known_profile = PROFILES.get(product_id)
            if known_profile and not known_profile.collection.startswith("projects/"):
                producer = EARTH_ENGINE_PRODUCERS.get(known_profile.collection.split("/", 1)[0])
            elif product_id in {"gee-mapbiomas-4-1", "earth-engine-mapbiomas-4-1", "earth-engine-mapbiomas-4-1-province"}:
                producer = "MapBiomas Indonesia"
            data_type, file_format = "위성·공간 래스터", "GeoTIFF"
            theme = text(profile.get("group")) or "토지피복"
            crs = text(qc.get("crs"))
            from_date = observed_on(qc)
            to_date = observed_on(qc, "acquired_end") or from_date
            if qc.get("technical_profile") == "earth-engine-optical-gap-priority/1":
                data_type, theme = "광학 공백 보완", "광학영상"
                assets = record(doc.get("assets"))
                evidence = (record(assets.get(f"standard-{role}")) for role in ("recoverable-gap-100m", "optic-gap-quality"))
                count = qc.get("eligible_recovery_pixels")
                if (qc.get("status") == "PASS" and model.get("status") == "GAP_COMPOSITE_INPUT_READY"
                        and type(count) is int and count > 0 and qc.get("grid_m") == 100
                        and all(DIGEST.fullmatch(str(item.get("sha256", ""))) for item in evidence)):
                    gap_pixels, gap_grid = count, 100
            elif not from_date and type(source.get("year")) is int:
                from_date = to_date = str(source["year"])
        thermal = record(record(doc.get("assets")).get("standard-surface-temperature"))
        if (product_id == "landsat-st" and qc.get("technical_profile") == "landsat-c2-l2sp-st-window/1"
                and qc.get("status") == "PASS" and DIGEST.fullmatch(str(thermal.get("sha256", "")))):
            data_type, theme, file_format = "위성영상", "지표온도", "GeoTIFF"
            crs = text(qc.get("crs"))
            from_date = to_date = observed_on(qc)
        sar = record(record(doc.get("assets")).get("standard-sigma0-vv-vh"))
        if (product_id == "sentinel-1-grd" and qc.get("technical_profile") == "sentinel1-grd-sigma0-30m/1"
                and qc.get("status") == "PASS" and DIGEST.fullmatch(str(sar.get("sha256", "")))):
            data_type, theme, file_format = "위성영상", "SAR 후방산란", "GeoTIFF"
            crs = text(qc.get("crs"))
            from_date = to_date = observed_on(qc)
        if key.startswith("datahub-") and len(key) == 72:
            receipt_id = key[len("datahub-"):]
    if schema == "sdss-banten-optical-annual/1":
        region = "banten"
        product_id = {"sentinel-2": "sentinel-2-l2a", "landsat": "landsat-sr"}.get(text(doc.get("sensor")))
        if type(year) is int and 1900 <= year <= 2200:
            title = f"Banten {text(doc.get('sensor')) or '광학 합성'} {year}"
            from_date, to_date = str(year), str(year)
        data_type = "광학 합성"
        publication = text(doc.get("production_publication"))
        bound_receipt = row.get("receipt_sha256")
        fraction = doc.get("clear_fraction")
        if (isinstance(bound_receipt, str) and DIGEST.fullmatch(bound_receipt) and key.endswith(bound_receipt[:20])
                and doc.get("qa_policy") == "native-mask-before-resampling-v2"
                and type(fraction) in (int, float) and 0 <= fraction <= 1 and isfinite(fraction)):
            receipt_sha256, qa_policy, qa_valid_fraction = bound_receipt, doc["qa_policy"], fraction
    if schema == "sdss-regional-optical-annual/1":
        product_id = {"sentinel-2": "sentinel-2-l2a", "landsat": "landsat-sr"}.get(text(doc.get("sensor")))
        data_type, theme, file_format = "광학 합성", "표면반사도", "GeoTIFF"
        crs = text(record(doc.get("grid")).get("crs"))
        if type(year) is int:
            from_date = to_date = str(year)
        bound_receipt = row.get("receipt_sha256")
        total, valid = doc.get("inside_pixels"), doc.get("valid_pixels")
        if (type(total) is type(valid) is int and 0 < valid <= total and doc.get("qc") == "PASS"
                and doc.get("qa_policy") == "native-mask-before-resampling-v2"
                and isinstance(bound_receipt, str) and DIGEST.fullmatch(bound_receipt)
                and key.endswith(bound_receipt[:20])):
            receipt_sha256, qa_policy, qa_valid_fraction = bound_receipt, doc["qa_policy"], valid/total
    access = text(doc.get("access_class")) or text(doc.get("access"))
    qc_status = text(qc.get("status")) or text(doc.get("quality_status"))
    if qa_policy:
        qc_status = "QA_COVERAGE_MEASURED"
    version = doc.get("version") or source.get("provider_version") or source.get("revision")
    if type(version) in (int, float):
        version = str(version)
    feature_count = qc.get("inside_aoi_features")
    return {
        "id": key, "name": title, "data_type": data_type, "theme": theme,
        "provider": provider, "provider_institution_id": provider_id,
        "acquisition_platform": pipeline, "data_producer": producer,
        "source_id": text(source.get("id")), "product_id": product_id,
        "provinces": [PROVINCES[region]] if region in PROVINCES else [],
        "start_date": from_date, "end_date": to_date, "access_class": access if access in ACCESS else None,
        "quality_status": "MEASURED" if qa_policy else QC_RESULTS.get(qc_status), "quality_check_status": qc_status,
        "publication_state": publication, "model_input_status": text(model.get("status")),
        "file_format": file_format, "crs": crs, "version": text(version), "sha256": row["sha256"],
        "license": text(doc.get("license")) or text(source.get("license")) or text(record(source.get("profile")).get("license")),
        "registered_at": row["created_at"].astimezone(timezone.utc).isoformat(), "receipt_id": receipt_id,
        "receipt_sha256": receipt_sha256, "qa_policy": qa_policy, "qa_valid_fraction": qa_valid_fraction,
        "gap_eligible_pixels": gap_pixels, "gap_grid_m": gap_grid,
        "asset_count": row["asset_count"],
        "feature_count": feature_count if type(feature_count) is int and feature_count >= 0 else None,
    }


def catalog_snapshot(transaction):
    nodes = transaction.connection.execute(
        """
        SELECT n.node_key, n.sha256, n.document, n.created_at, receipt.sha256 AS receipt_sha256,
            (SELECT count(*) FROM sdss_storage.asset_binding b
                WHERE b.institution = n.institution AND b.kind = n.kind AND b.node_key = n.node_key) AS asset_count
          FROM sdss_storage.lineage_node n
          LEFT JOIN sdss_storage.asset_binding receipt
            ON receipt.institution = n.institution AND receipt.kind = n.kind AND receipt.node_key = n.node_key
           AND receipt.purpose = 'receipt'
         WHERE n.institution = %s AND n.kind = 'dataset'
         ORDER BY n.created_at DESC, n.node_key
         LIMIT %s
        """,
        (transaction.institution, MAX_DATASETS + 1),
    ).fetchall()
    if len(nodes) > MAX_DATASETS:
        raise StorageError("CATALOG_SNAPSHOT_LIMIT_EXCEEDED")
    items = [item for node in nodes if (item := project_dataset(node)) is not None]
    access = Counter(row["access_class"] for row in items)
    qc = Counter(row["quality_status"] for row in items)
    return {
        "schema": "sdss-institution-dataset-catalog/1", "scope": "AUTHORIZED_INSTITUTION", "complete": True,
        "items": items,
        "summary": {
            "total": len(items), "latest_registered_at": items[0]["registered_at"] if items else None,
            "public": access["PUBLIC"], "restricted": sum(access[key] for key in ("PRIVATE", "RESTRICTED", "CONFIDENTIAL")),
            "access_counts": {key: access[key] for key in sorted(ACCESS)}, "unclassified_access": access[None],
            "providers": len({row["provider_institution_id"] for row in items if row["provider_institution_id"]}),
            "quality_checked": sum(qc[key] for key in ("PASS", "WARNING", "FAIL", "MEASURED")),
            "quality_counts": {key: qc[key] for key in ("PASS", "WARNING", "FAIL", "MEASURED")},
        },
    }
