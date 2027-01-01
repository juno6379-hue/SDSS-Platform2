"""Pinned plans, resumable collection and private institutional registration."""

from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
from datetime import date, datetime, timezone
from hashlib import file_digest
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote

from .collection_sources import (
    NATIVE_S2,
    SOURCES,
    CollectionBlocked,
    canonical_digest,
    demnas_window,
    get_bytes,
    inspect,
    read_json,
    science_item,
    source_info,
    stac_rows,
    time_window,
    vector_url,
)
from .collection_vector_protocols import features as protocol_features
from .earth_engine_profiles import CUSTOM, PROFILES

PLAN_ID = re.compile(r"[a-f0-9]{64}")
MAX_VECTOR = 64 * 1024**2
PROVINCE_NAMES = {
    "banten": "BANTEN", "west_java": "JAWA BARAT", "east_java": "JAWA TIMUR",
    "south_sulawesi": "SULAWESI SELATAN", "gorontalo": "GORONTALO",
    "southeast_sulawesi": "SULAWESI TENGGARA",
}


def checkpoint(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        pending = Path(stream.name)
        try:
            stream.write(document)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def pin(path, root):
    with path.open("rb") as stream:
        return {"path": path.relative_to(root).as_posix(), "sha256": file_digest(stream, "sha256").hexdigest(),
                "bytes": os.fstat(stream.fileno()).st_size}


def utcnow():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def worker_lock(path):
    # OS-owned lock is released on process exit, including interrupted transfers.
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise CollectionBlocked("COLLECTION_WORKER_ALREADY_RUNNING") from error
        else:
            import fcntl

            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                raise CollectionBlocked("COLLECTION_WORKER_ALREADY_RUNNING") from error
        yield


class CollectionPaused(Exception):
    """The worker reached a persisted checkpoint after a pause request."""


class Collection:
    def __init__(self, root, workspace=None):
        self.root = Path(root).resolve()
        self.workspace = Path(workspace or self.root / "data/staging/datahub-collection").resolve()

    def directory(self, plan_id):
        if not PLAN_ID.fullmatch(plan_id):
            raise CollectionBlocked("PLAN_ID_INVALID")
        location = (self.workspace / plan_id).resolve()
        if location.parent != self.workspace:
            raise CollectionBlocked("PLAN_PATH_INVALID")
        return location

    def polygon(self, region, expected=None):
        from services.lcluc.province_optical_plan import SNAPSHOT_SHA256, boundary

        if expected is not None and expected != SNAPSHOT_SHA256:
            raise CollectionBlocked("ONE_MAP_BOUNDARY_VERSION_CHANGED")
        try:
            polygon = boundary(self.root, province=region)
        except (OSError, ValueError, StopIteration) as error:
            raise CollectionBlocked("ONE_MAP_BOUNDARY_UNAVAILABLE") from error
        if not polygon.is_valid or polygon.is_empty:
            raise CollectionBlocked("ONE_MAP_BOUNDARY_INVALID")
        return polygon, SNAPSHOT_SHA256

    def plan(self, key, region, start, end, limit):
        time_window(start, end)
        source = SOURCES[key]
        polygon, boundary_hash = self.polygon(region)
        observed = source_info(key) if source.protocol == "Earth Engine" else inspect(key)
        selected = []
        more_possible = False
        if source.protocol == "Earth Engine":
            from .earth_engine_banten import discover

            if key in PROFILES or key == CUSTOM:
                from .earth_engine_collector import profile_discovery

                selected, more_possible, observed = profile_discovery(
                    key, polygon, region, start, end, limit, observed,
                )
            else:
                selected, more_possible, observed = discover(
                    key, self.root, polygon, boundary_hash, region, start, end, limit, observed,
                )
        elif source.protocol == "ArcGIS REST":
            metadata = read_json(get_bytes(source.endpoint, {"f": "json"}))
            if metadata.get("geometryType") not in ("esriGeometryPolygon", "esriGeometryPolyline", "esriGeometryPoint"):
                raise CollectionBlocked("ARCGIS_GEOMETRY_TYPE_UNSUPPORTED")
            provider_names = {row["name"].upper(): row["name"] for row in metadata.get("fields", [])}
            admin_name = provider_names.get("WADMPR") if key.startswith("big-admin") else None
            where = f"UPPER({admin_name}) = '{PROVINCE_NAMES[region]}'" if admin_name else "1=1"
            search_box = polygon
            if key == "big-rbi-toponym-25k":
                search_box = polygon.representative_point().buffer(0.03).intersection(polygon)
            elif key == "big-coastline" and region == "banten":
                from shapely.geometry import box

                # A western Banten coastal pilot window; the precise clip still uses the One Map AOI.
                search_box = box(105.72, -6.50, 106.02, -6.05).intersection(polygon)
            selection = read_json(get_bytes(vector_url(source, search_box, where=where))).get("objectIds")
            object_id_field = next((row["name"] for row in metadata.get("fields", [])
                                    if row.get("type") == "esriFieldTypeOID"), None)
            if not isinstance(selection, list) or any(type(value) is not int for value in selection) or not object_id_field:
                raise CollectionBlocked("ARCGIS_OBJECT_ID_CONTRACT_INVALID")
            selected = [{"id": value} for value in sorted(set(selection))[:limit]]
            more_possible = len(set(selection)) > len(selected)
            observed["object_id_field"] = object_id_field
            observed["where"] = where
            if search_box is not polygon:
                observed["sample_bbox"] = list(search_box.bounds)
                more_possible = True
        elif source.protocol in ("WFS", "OGC API Features") and not observed["blocker"]:
            payload = read_json(protocol_features(source.protocol, observed, polygon, limit, MAX_VECTOR))
            rows = payload.get("features", [])
            ids = [row.get("id") for row in rows]
            if len(rows) > limit or any(type(value) not in (str, int) for value in ids) or len(set(ids)) != len(ids):
                raise CollectionBlocked("VECTOR_PROVIDER_RETURNED_UNSTABLE_IDS")
            selected = [{"id": value} for value in ids]
            observed["search_feature_sha256"] = canonical_digest(rows)
            more_possible = len(rows) == limit or any(link.get("rel") == "next" for link in payload.get("links", []))
        elif source.protocol == "STAC" and source.collection:
            selected, more_possible = stac_rows(key, polygon, start, end, limit)
        elif source.protocol == "ArcGIS ImageServer":
            selected = [demnas_window(polygon, read_json(get_bytes(source.endpoint, {"f": "json"})))]
            more_possible = True
        plan = {
            "schema": "sdss-datahub-plan/1", "source": observed, "region": region,
            "boundary_sha256": boundary_hash, "bbox": list(polygon.bounds), "start": start.isoformat(),
            "end": end.isoformat(), "selected": selected, "limit": limit, "additional_candidates_possible": more_possible,
            "scope": "BOUNDED_CANDIDATE_SAMPLE", "execution_started": False,
            "status": "BLOCKED" if observed["blocker"] or not selected else "PLAN_READY",
        }
        plan_id = canonical_digest(plan)
        checkpoint(self.directory(plan_id) / "plan.json", encode(plan))
        return plan | {"plan_id": plan_id}

    def load(self, plan_id):
        directory = self.directory(plan_id)
        if not (directory / "plan.json").is_file():
            raise CollectionBlocked("PLAN_NOT_FOUND")
        plan = read_json((directory / "plan.json").read_bytes())
        if canonical_digest(plan) != plan_id:
            raise CollectionBlocked("PLAN_PIN_MISMATCH")
        return directory, plan

    def status(self, plan_id):
        directory, plan = self.load(plan_id)
        receipt = directory / "receipt.json"
        if receipt.exists():
            return read_json(receipt.read_bytes())
        return {"plan_id": plan_id, "status": plan["status"], "stage": "SEARCH", "source": plan["source"],
                "selected_count": len(plan["selected"]), "execution_started": False,
                "blockers": [plan["source"]["blocker"] or ("NO_CANDIDATES" if not plan["selected"] else "WORKER_AUTHORIZATION_REQUIRED")]}

    def run(self, plan_id, *, approval, max_bytes, register=False, stop=None):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:/-]{2,120}", approval):
            raise CollectionBlocked("COLLECTION_APPROVAL_REFERENCE_REQUIRED")
        if not 0 < max_bytes <= 2_000_000_000:
            raise CollectionBlocked("INVALID_PILOT_BYTE_BUDGET")
        directory, plan = self.load(plan_id)
        if plan["status"] != "PLAN_READY":
            raise CollectionBlocked(plan["source"]["blocker"] or "NO_CANDIDATES")
        polygon, _ = self.polygon(plan["region"], plan["boundary_sha256"])
        key = plan["source"]["id"]
        source = SOURCES[key]
        with worker_lock(directory / "work.lock"):
            approval_path = directory / "authorization.json"
            scope = {"reference": approval, "plan_id": plan_id, "max_bytes": max_bytes}
            if approval_path.exists() and read_json(approval_path.read_bytes()) != scope:
                raise CollectionBlocked("APPROVAL_SCOPE_MISMATCH")
            checkpoint(approval_path, encode(scope))
            result = {"plan_id": plan_id, "source": plan["source"], "region": plan["region"],
                      "boundary_sha256": plan["boundary_sha256"], "execution_started": True,
                      "approval_reference": approval, "max_bytes": max_bytes, "stages": ["SEARCH"], "blockers": []}

            def stage(name, **details):
                result.update(details, stage=name, checked_at=utcnow())
                if name not in result["stages"]:
                    result["stages"].append(name)
                checkpoint(directory / "receipt.json", encode(result))
                check_pause()

            prior = self.status(plan_id)
            if prior.get("status") == "REGISTERED_PRIVATE":
                return prior

            def check_pause():
                if stop is not None and stop():
                    raise CollectionPaused

            try:
                stage("ACQUIRE", status="RUNNING")
                if source.protocol in ("ArcGIS REST", "WFS", "OGC API Features"):
                    self.vector(directory, plan, polygon, max_bytes, stage)
                elif source.protocol == "Earth Engine":
                    from .earth_engine_banten import MAPBIOMAS, acquire_mapbiomas

                    if key == MAPBIOMAS:
                        acquire_mapbiomas(self.root, directory, plan, max_bytes, stage)
                    elif key in PROFILES or key == CUSTOM:
                        from .earth_engine_collector import acquire

                        acquire(directory, plan, max_bytes, stage, check_pause, root=self.root)
                    else:
                        raise CollectionBlocked("EARTH_ENGINE_PRODUCT_EXECUTION_NOT_READY")
                elif source.protocol == "ArcGIS ImageServer":
                    self.demnas(directory, plan, polygon, max_bytes, stage)
                else:
                    self.optical(directory, plan, polygon, max_bytes, stage, check_pause)
                if register:
                    if result["qc"]["status"] == "PASS_NUMERIC_DATUM_PENDING":
                        raise CollectionBlocked("DEMNAS_VERTICAL_DATUM_NOT_VERIFIED_FOR_REGISTRATION")
                    stage("REGISTER", status="RUNNING")
                    dataset_id = self.register(directory, plan_id, result, plan=plan)
                    stage("MODEL_HANDOFF", status="REGISTERED_PRIVATE", dataset_id=dataset_id)
                else:
                    stage("QC", status="STAGING_VALIDATED", blockers=["INSTITUTIONAL_REGISTRATION_NOT_REQUESTED"])
            except CollectionPaused:
                result.update(status="PAUSED", checked_at=utcnow(), blockers=[])
                checkpoint(directory / "receipt.json", encode(result))
            except Exception as error:
                reason = str(error) if isinstance(error, CollectionBlocked) else type(error).__name__
                result.update(status="BLOCKED", checked_at=utcnow(), blockers=[reason])
                checkpoint(directory / "receipt.json", encode(result))
            return result

    def register_staged(self, plan_id):
        directory, plan = self.load(plan_id)
        with worker_lock(directory / "work.lock"):
            receipt = self.status(plan_id)
            if receipt.get("status") == "REGISTERED_PRIVATE":
                return receipt
            if (receipt.get("status") != "STAGING_VALIDATED"
                    or receipt.get("qc", {}).get("status") not in {"PASS", "PASS_NATIVE_FILES"}
                    or receipt.get("source") != plan["source"]
                    or receipt.get("boundary_sha256") != plan["boundary_sha256"]):
                raise CollectionBlocked("COLLECTION_QC_NOT_ELIGIBLE_FOR_REGISTRATION")
            dataset_id = self.register(directory, plan_id, receipt, plan=plan)
            receipt.update(stage="MODEL_HANDOFF", status="REGISTERED_PRIVATE", dataset_id=dataset_id,
                           checked_at=utcnow(), blockers=[])
            receipt["stages"].extend(("REGISTER", "MODEL_HANDOFF"))
            checkpoint(directory / "receipt.json", encode(receipt))
            return receipt

    def vector(self, directory, plan, polygon, maximum, stage):
        from shapely import force_2d, make_valid
        from shapely.geometry import box, mapping, shape
        from shapely.ops import transform, unary_union
        from shapely.validation import explain_validity

        from services.lcluc.province_optical_plan import PROJECT

        source = SOURCES[plan["source"]["id"]]
        object_ids = [row["id"] for row in plan["selected"]]
        raw_path = directory / "raw.geojson"
        budget = min(maximum, MAX_VECTOR)
        arcgis = source.protocol == "ArcGIS REST"
        if not raw_path.exists():
            refreshed = inspect(plan["source"]["id"])
            if any(refreshed.get(name) != plan["source"].get(name) for name in
                   ("endpoint", "provider_id", "title", "geometry_type", "provider_version", "updated_at")):
                raise CollectionBlocked("SOURCE_METADATA_CHANGED_REPLAN_REQUIRED")
            if arcgis:
                search_box = box(*plan["source"]["sample_bbox"]) if "sample_bbox" in plan["source"] else polygon
                raw = get_bytes(vector_url(source, search_box, ids=object_ids, where=plan["source"]["where"]), maximum=budget)
            else:
                raw = protocol_features(source.protocol, refreshed, polygon, plan["limit"], budget)
                if canonical_digest(read_json(raw).get("features", [])) != plan["source"]["search_feature_sha256"]:
                    raise CollectionBlocked("VECTOR_PROVIDER_FEATURES_CHANGED_REPLAN_REQUIRED")
            checkpoint(raw_path, raw)
        if raw_path.stat().st_size > budget:
            raise CollectionBlocked("LOCAL_RAW_EXCEEDS_APPROVED_LIMIT")
        original_pin = pin(raw_path, directory)
        checksum = directory / "raw.geojson.sha256"
        if checksum.exists() and checksum.read_text() != original_pin["sha256"]:
            raise CollectionBlocked("VECTOR_RAW_PIN_MISMATCH")
        checkpoint(checksum, original_pin["sha256"].encode())
        stage("NORMALIZE", raw_assets={"vector": original_pin}, transferred_bytes=original_pin["bytes"])
        payload = read_json(raw_path.read_bytes())
        if payload.get("type") != "FeatureCollection" or (payload.get("properties") or {}).get("exceededTransferLimit"):
            raise CollectionBlocked("ARCGIS_GEOJSON_INCOMPLETE")
        crs = payload.get("crs")
        if crs and crs.get("properties", {}).get("name") not in (
            "EPSG:4326", "urn:ogc:def:crs:EPSG::4326", "urn:ogc:def:crs:OGC:1.3:CRS84",
        ):
            raise CollectionBlocked("VECTOR_LONGITUDE_LATITUDE_REQUIRED")
        features = []
        repairs = []
        dropped_z = 0
        received_ids = set()
        field = plan["source"].get("object_id_field", "").casefold()
        expected_dimension = {"esriGeometryPolygon": 2, "esriGeometryPolyline": 1, "esriGeometryPoint": 0}.get(plan["source"].get("geometry_type"))
        dimensions = {"Point": 0, "MultiPoint": 0, "LineString": 1, "MultiLineString": 1, "Polygon": 2, "MultiPolygon": 2}
        for row in payload.get("features", []):
            properties = row.get("properties") or {}
            oid = next((value for name, value in properties.items() if name.casefold() == field), row.get("id"))
            if oid not in object_ids or oid in received_ids or not row.get("geometry"):
                raise CollectionBlocked("VECTOR_ID_OR_GEOMETRY_INVALID")
            received_ids.add(oid)
            geometry = shape(row["geometry"])
            if geometry.is_empty:
                raise CollectionBlocked("VECTOR_INVALID_GEOMETRY")
            if geometry.has_z:
                geometry = force_2d(geometry)
                dropped_z += 1
            dimension = expected_dimension if expected_dimension is not None else dimensions.get(geometry.geom_type)
            if dimension is None or dimensions.get(geometry.geom_type) != dimension:
                raise CollectionBlocked("VECTOR_GEOMETRY_TYPE_MISMATCH")
            if not geometry.is_valid:
                if dimension != 2 or geometry.area <= 0:
                    raise CollectionBlocked("VECTOR_INVALID_GEOMETRY")
                fixed = make_valid(geometry)
                parts = fixed.geoms if fixed.geom_type == "GeometryCollection" else [fixed]
                adjusted = unary_union([part for part in parts if dimensions.get(part.geom_type) == 2])
                drift = abs(adjusted.area - geometry.area) / geometry.area
                if adjusted.is_empty or not adjusted.is_valid or drift > 0.0001:
                    raise CollectionBlocked("VECTOR_GEOMETRY_REPAIR_EXCEEDS_TOLERANCE")
                repairs.append({"id": oid, "operation": "GEOS_MAKE_VALID_POLYGON_PARTS",
                                "source_issue": explain_validity(geometry), "relative_planar_area_delta": drift})
                geometry = adjusted
            clipped = geometry.intersection(polygon)
            parts = clipped.geoms if clipped.geom_type == "GeometryCollection" else [clipped]
            match = [part for part in parts if not part.is_empty and dimensions.get(part.geom_type) == dimension]
            if not match:
                continue
            adjusted = unary_union(match)
            if not adjusted.is_valid:
                raise CollectionBlocked("VECTOR_CLIPPED_GEOMETRY_INVALID")
            features.append({"type": "Feature", "id": oid, "properties": properties, "geometry": mapping(adjusted)})
        if received_ids != set(object_ids) or not features:
            raise CollectionBlocked("VECTOR_FEATURE_COUNT_OR_AOI_MISMATCH")
        standard = directory / "standard.geojson"
        checkpoint(standard, encode({"type": "FeatureCollection", "features": sorted(features, key=lambda row: str(row["id"]))}))
        coverage = unary_union([shape(row["geometry"]) for row in features])
        fraction = transform(PROJECT, coverage).area / transform(PROJECT, polygon).area if coverage.area > 0 else None
        stage("QC", coverage=mapping(coverage),
              standard_assets={"geojson": pin(standard, directory)},
              qc={"status": "PASS", "crs": "OGC:CRS84", "bbox_candidates": len(received_ids),
                  "inside_aoi_features": len(features), "complete_source": not plan["additional_candidates_possible"],
                  "covered_aoi_fraction": fraction, "geometry_repairs": repairs,
                  "z_removed_in_standard_copy": dropped_z,
                  "official_admin_code_crosswalk_verified": False},
              model={"id": source.model or None, "status": "REFERENCE_GEOMETRY" if source.model else "NO_MODEL_MAPPING",
                     "boundary_replacement": False, "training_started": False})

    @staticmethod
    def demnas(directory, plan, polygon, maximum, stage):
        import numpy as np
        import rasterio
        from rasterio.shutil import copy as raster_copy
        from shapely.geometry import box, mapping

        sample = plan["selected"][0]
        raw = directory / "demnas-native.tif"
        checksum = directory / "demnas-native.tif.sha256"
        if not raw.exists():
            url = SOURCES[plan["source"]["id"]].endpoint
            refreshed = read_json(get_bytes(url, {"f": "json"}))
            if demnas_window(polygon, refreshed) != sample:
                raise CollectionBlocked("DEMNAS_NATIVE_GRID_CHANGED_REPLAN_REQUIRED")
            original = get_bytes(f"{url}/exportImage", {
                "f": "image", "bbox": ",".join(map(str, sample["bbox"])), "bboxSR": 4326,
                "imageSR": 4326, "size": "256,256", "format": "tiff", "pixelType": "F32",
                "interpolation": "RSP_NearestNeighbor",
            }, maximum=min(maximum, 4 * 1024**2))
            checkpoint(raw, original)
        signed = pin(raw, directory)
        if signed["bytes"] > maximum or (checksum.exists() and checksum.read_text() != signed["sha256"]):
            raise CollectionBlocked("DEMNAS_RAW_PIN_OR_BUDGET_MISMATCH")
        checkpoint(checksum, signed["sha256"].encode())
        stage("NORMALIZE", raw_assets={"demnas": signed}, transferred_bytes=signed["bytes"])
        output = directory / "demnas-standard.tif"
        with rasterio.open(raw) as raster:
            if (raster.crs is None or raster.crs.to_epsg() != 4326 or raster.dtypes != ("float32",)
                    or (raster.width, raster.height) != (256, 256)
                    or not np.allclose(raster.res, sample["pixel_size_degrees"], atol=1e-10, rtol=1e-5)):
                raise CollectionBlocked("DEMNAS_NUMERIC_GRID_MISMATCH")
            values = raster.read(1, masked=True).compressed()
            if not values.size or not np.isfinite(values).all() or np.max(np.abs(values)) > 10000:
                raise CollectionBlocked("DEMNAS_NUMERIC_VALUES_INVALID")
            raster_copy(raster, output, driver="COG", compress="DEFLATE", overview_resampling="NEAREST")
            bounds = mapping(polygon.intersection(box(*raster.bounds)))
            qc = {"status": "PASS_NUMERIC_DATUM_PENDING", "crs": "EPSG:4326", "vertical_datum": None,
                  "minimum": float(values.min()), "maximum": float(values.max()), "valid_pixels": int(values.size),
                  "nodata": raster.nodata, "source_scope": "BOUNDED_IMAGE_SERVER_SAMPLE"}
        stage("QC", qc=qc, coverage=bounds, standard_assets={"cog": pin(output, directory)},
              model={"id": None, "status": "VERTICAL_DATUM_PENDING", "training_started": False})

    def optical(self, directory, plan, polygon, maximum, stage, check_pause=None):
        from shapely.geometry import mapping, shape

        from services.datahub.westjava_native import Provider, ProviderLimit

        key = plan["source"]["id"]
        if len(plan["selected"]) != 1:
            raise CollectionBlocked("OPTICAL_PILOT_REQUIRES_ONE_SCENE")
        source = SOURCES[key]
        metadata = plan["selected"][0]
        if metadata["missing_assets"]:
            raise CollectionBlocked("REQUIRED_ASSETS_MISSING")
        scene_uri = f"{source.endpoint}/collections/{source.collection}/items/{quote(metadata['id'], safe='')}"
        item_path = directory / "stac-item.json"
        if not item_path.exists():
            checkpoint(item_path, get_bytes(scene_uri))
        item = read_json(item_path.read_bytes())
        if canonical_digest(item) != metadata["item_sha256"]:
            # Item and search serializers may differ in their links; pin science and asset fields.
            if canonical_digest(science_item(item)) != metadata.get("science_sha256"):
                raise CollectionBlocked("STAC_ITEM_OR_ASSET_METADATA_CHANGED")
        sensor = "sentinel-2" if key == "sentinel-2-l2a" else "landsat"
        provider = Provider()
        transfer_plan = directory / "transfers.json"
        asset_plan = {}
        try:
            if transfer_plan.exists():
                asset_plan = read_json(transfer_plan.read_bytes())
            else:
                for band in metadata["required_assets"]:
                    uri = item["assets"][band]["href"]
                    with provider.request(sensor, uri, method="HEAD") as reply:
                        size, etag = int(reply.headers.get("Content-Length", "0")), reply.headers.get("ETag")
                    if not 0 < size <= 600_000_000 or not etag:
                        raise CollectionBlocked("PROVIDER_ASSET_SIZE_OR_ETAG_INVALID")
                    asset_plan[band] = {"uri": uri, "bytes": size, "etag": etag}
                checkpoint(transfer_plan, encode(asset_plan))
            if (set(asset_plan) != set(metadata["required_assets"])
                    or any(row["uri"] != item["assets"][band]["href"] for band, row in asset_plan.items())):
                raise CollectionBlocked("OPTICAL_TRANSFER_PLAN_MISMATCH")
            planned_bytes = sum(row["bytes"] for row in asset_plan.values()) + item_path.stat().st_size
            stage("ACQUIRE", planned_bytes=planned_bytes)
            if planned_bytes > maximum:
                raise CollectionBlocked("PLANNED_SOURCE_BYTES_EXCEED_APPROVAL")
            raw_assets = {"stac": pin(item_path, directory)}
            details = {}
            for band, asset in asset_plan.items():
                file = directory / (band + (".xml" if band == "product-metadata" else ".tif"))
                checksum = file.with_suffix(file.suffix + ".sha256")
                if file.exists() and (not checksum.exists() or checksum.read_text() != pin(file, directory)["sha256"]):
                    raise CollectionBlocked("OPTICAL_ASSET_LOCAL_PIN_MISMATCH")
                if not file.exists():
                    self.transfer_optical(provider, sensor, band, asset, file, check_pause)
                details[band] = self.check_optical(file, key, band, asset["bytes"])
                raw_assets[band] = pin(file, directory)
                stage("ACQUIRE", planned_bytes=planned_bytes, raw_assets=raw_assets,
                      transferred_bytes=sum(row["bytes"] for row in raw_assets.values()))
        except ProviderLimit as error:
            raise CollectionBlocked("PROVIDER_HTTP_429") from error
        except RuntimeError as error:
            message = str(error)
            raise CollectionBlocked(message if re.fullmatch(r"HTTP_\d{3}", message) else "OPTICAL_PROVIDER_TRANSFER_FAILED") from error
        output = directory / "optical-manifest.json"
        stage("NORMALIZE")
        checkpoint(output, encode({"schema": "sdss-optical-native-manifest/1", "product": key,
                                  "scene": metadata["id"], "observed_on": metadata["acquired"],
                                  "assets": details, "raw": raw_assets}))
        standard_assets = {"manifest": pin(output, directory)}
        handoff = {"id": source.model or None, "status": "NO_MODEL_MAPPING", "training_started": False}
        if source.model:
            handoff["status"] = "MODEL_REGION_NOT_SUPPORTED"
            if plan["region"] in ("banten", "west_java"):
                standard_assets.update(self.mosaic_input(directory, plan["region"], item, scene_uri, raw_assets, asset_plan, sensor))
                handoff["status"] = "MOSAIC_INPUT_VALIDATED_COVERAGE_PENDING"
        stage("QC", standard_assets=standard_assets,
              coverage=mapping(polygon.intersection(shape(metadata["geometry"]))),
              qc={"status": "PASS_NATIVE_FILES", "asset_details": details, "valid_pixel_coverage_measured": False},
              model=handoff)

    @staticmethod
    def mosaic_input(directory, region, item, uri, assets, asset_plan, sensor):
        from services.lcluc.annual_inputs import Bands
        from services.lcluc.regional_mosaic import MosaicInput, open_provenance
        from services.lcluc.westjava_2020_pilot import LANDSAT_NAMES
        from services.lcluc.westjava_native_intake import parse_calibration

        result = {}
        observed = item["properties"]["datetime"][:10]
        scene = {"source_id": item["id"].lower(), "observed_on": observed, "raw_root": "platform",
                 "provider": "planetary-computer", "uri": uri, "acquired_at": utcnow(),
                 "stac_item": assets["stac"]}
        if sensor == "sentinel-2":
            xml = assets["product-metadata"]
            calibration = parse_calibration(directory / xml["path"], item, asset_plan["product-metadata"]["uri"])
            calibration["source_xml_sha256"] = xml["sha256"]
            target = directory / "calibration.json"
            checkpoint(target, encode(calibration))
            result["calibration"] = pin(target, directory)
            names = {band: band for band in (*Bands[sensor], "SCL")}
            scene.update(calibration=result["calibration"], scale=calibration["scale"], offset=calibration["offset"],
                         version=f"sentinel-2-l2a-{calibration['baseline']}", license="Copernicus Sentinel data terms")
        else:
            names = LANDSAT_NAMES | {"QA_RADSAT": "qa_radsat"}
            scene.update(scale=[0.0000275] * 6, offset=[-0.2] * 6,
                         version="landsat-c2-l2", license="USGS Landsat open data")
        scene["assets"] = {name: assets[key] for name, key in names.items()}
        target = directory / "mosaic-input.json"
        if target.exists():
            scene["acquired_at"] = read_json(target.read_bytes())["scenes"][0]["acquired_at"]
        config = MosaicInput.model_validate({"schema_version": "lcluc-regional-mosaic/1", "region": region,
                                             "year": int(observed[:4]), "sensor": sensor, "evidence": "real",
                                             "scenes": [scene]})
        open_provenance(config.scenes[0], {"platform": directory}, sensor)
        checkpoint(target, encode(config.model_dump(mode="json")))
        return result | {"mosaic-input": pin(target, directory)}

    @staticmethod
    def transfer_optical(provider, sensor, band, asset, file, check_pause=None):
        from services.datahub.westjava_native import RANGE_SIZE

        partial = file.with_suffix(file.suffix + ".part")
        offset = partial.stat().st_size if partial.exists() else 0
        length = asset["bytes"]
        if offset > length:
            raise CollectionBlocked("RESUME_PARTIAL_EXCEEDS_PLAN")
        while offset < length:
            if check_pause is not None:
                check_pause()
            end = min(offset + RANGE_SIZE, length) - 1
            headers = {"If-Match": asset["etag"], "Accept-Encoding": "identity", "Range": f"bytes={offset}-{end}"}
            with provider.request(sensor, asset["uri"], headers=headers) as reply:
                if (reply.status != 206 or reply.headers.get("ETag") != asset["etag"]
                        or reply.headers.get("Content-Range") != f"bytes {offset}-{end}/{length}"
                        or int(reply.headers.get("Content-Length", "0")) != end - offset + 1):
                    raise CollectionBlocked("PROVIDER_OBJECT_DRIFT")
                with partial.open("ab") as stream:
                    remaining = end - offset + 1
                    while remaining:
                        block = reply.read(min(1024**2, remaining))
                        if not block:
                            raise CollectionBlocked("PARTIAL_PROVIDER_TRANSFER_RETRY")
                        stream.write(block)
                        remaining -= len(block)
                    stream.flush()
                    os.fsync(stream.fileno())
                offset = end + 1
        with partial.open("rb") as stream:
            digest = file_digest(stream, "sha256").hexdigest()
        checkpoint(file.with_suffix(file.suffix + ".sha256"), digest.encode())
        partial.replace(file)

    @staticmethod
    def check_optical(file, key, band, size):
        from xml.etree import ElementTree

        if file.stat().st_size != size:
            raise CollectionBlocked("OPTICAL_ASSET_LENGTH_MISMATCH")
        if band == "product-metadata":
            if size > 1_000_000:
                raise CollectionBlocked("OPTICAL_XML_SIZE_LIMIT")
            root = ElementTree.fromstring(file.read_bytes())
            if not any("QUANTIFICATION_VALUE" in node.tag for node in root.iter()):
                raise CollectionBlocked("SENTINEL_CALIBRATION_METADATA_MISSING")
            return {"format": "XML", "calibration_values_present": True}
        import rasterio

        with rasterio.open(file) as raster:
            native = NATIVE_S2[band] if key == "sentinel-2-l2a" else 30
            dtype = "uint8" if band == "SCL" else "uint16"
            if (not raster.crs or not raster.crs.is_projected or raster.count != 1
                    or raster.res != (native, native) or raster.dtypes != (dtype,)):
                raise CollectionBlocked("OPTICAL_NATIVE_GRID_INVALID")
            units = "DN"
            scale, offset = 1.0, 0.0
            if band in {"lwir", "lwir11"}:
                units, scale, offset = "K", 0.00341802, 149.0
            elif key == "landsat-sr" and not band.startswith("qa_"):
                units, scale, offset = "reflectance", 0.0000275, -0.2
            return {"format": "GeoTIFF", "crs": raster.crs.to_string(), "resolution_m": native,
                    "width": raster.width, "height": raster.height, "nodata": raster.nodata,
                    "dtype": dtype, "physical_unit": units, "scale": scale, "offset": offset}

    @staticmethod
    def register(directory, plan_id, result, *, plan=None):
        authorization = directory / "authorization.json"
        if not authorization.is_file():
            raise CollectionBlocked("COLLECTION_APPROVAL_REFERENCE_REQUIRED")
        approved = read_json(authorization.read_bytes())
        expected = {"reference": result.get("approval_reference"), "plan_id": plan_id,
                    "max_bytes": result.get("max_bytes")}
        charged = result.get("charged_bytes", result.get("transferred_bytes"))
        if (approved != expected or not expected["reference"] or type(charged) is not int
                or type(expected["max_bytes"]) is not int or not 0 < charged <= expected["max_bytes"]):
            raise CollectionBlocked("APPROVAL_SCOPE_MISMATCH")
        source = result["source"]["id"]
        if result["source"].get("protocol") == "Earth Engine":
            qc = result.get("qc", {})
            if source == "earth-engine-mapbiomas-4-1":
                if (qc.get("qc") != "PASS_NATIVE_GRID_AND_CODE_DOMAIN"
                        or set(result.get("raw_assets", ())) != {"raster", "provider-metadata", "provider-receipt"}
                        or set(result.get("standard_assets", ())) != {"mapbiomas-2024"}):
                    raise CollectionBlocked("EARTH_ENGINE_PILOT_REGISTRATION_QC_REQUIRED")
            elif (source not in PROFILES and source != CUSTOM
                    or qc.get("status") != "PASS"
                    or qc.get("technical_profile") not in {"earth-engine-native-sample/1", "earth-engine-optical-gap-priority/1"}
                    or qc.get("source_masks_verified") is not True
                    or qc.get("mask_rule") != "provider_mask_gt_zero"
                    or "quality" not in result.get("standard_assets", ())):
                raise CollectionBlocked("EARTH_ENGINE_SAMPLE_REGISTRATION_QC_REQUIRED")
            if result["source"].get("scope") == "EARTH_ENGINE_BANTEN_OPTICAL_GAP_PRIORITY" and (
                qc.get("technical_profile") != "earth-engine-optical-gap-priority/1"
                or type(qc.get("eligible_recovery_pixels")) is not int or qc["eligible_recovery_pixels"] <= 0
                or not {"optic-gap-quality", "recoverable-gap-100m"} <= result["standard_assets"].keys()
            ):
                raise CollectionBlocked("BANTEN_GEE_PRIORITY_NATIVE_QA_REQUIRED")
        if source == "sentinel-1-grd" or source.startswith("sentinel-3-"):
            raise CollectionBlocked("COLLECTION_PRODUCT_QC_AND_AUTHORIZATION_REQUIRED")
        return Collection._store_dataset(directory, plan_id, result, plan=plan)

    @staticmethod
    def _store_dataset(directory, plan_id, result, *, plan=None):
        from services.storage.objects import ObjectStore
        from services.storage.store import LineageStore

        institution = os.getenv("SDSS_STORAGE_INSTITUTION")
        dsn = os.getenv("SDSS_STORAGE_DSN")
        if not institution or not dsn or not os.getenv("SDSS_STORAGE_BUCKET"):
            raise CollectionBlocked("INSTITUTIONAL_STORAGE_NOT_CONFIGURED")
        objects = ObjectStore.from_env()
        assets = {f"raw-{key.lower()}": value for key, value in result["raw_assets"].items()}
        assets.update({f"standard-{key}": value for key, value in result["standard_assets"].items()})
        for item in assets.values():
            objects.put(institution, directory / item["path"], item["sha256"], item["bytes"])
        dataset_id = f"datahub-{plan_id}"
        document = {key: result[key] for key in ("source", "region", "boundary_sha256", "qc", "model", "approval_reference")}
        if plan and document["source"].get("protocol") == "Earth Engine":
            selected = plan.get("selected", [])
            revisions = {scene.get("updated_at") for scene in selected}
            grids = {group["grid"]["crsCode"] for scene in selected for group in scene.get("window_groups", [])}
            if not document["source"].get("provider_version") and len(revisions) == 1 and None not in revisions:
                document["source"] = document["source"] | {"provider_version": revisions.pop()}
            if not document["qc"].get("crs") and len(grids) == 1:
                document["qc"] = document["qc"] | {"crs": grids.pop()}
        document.update(schema="sdss-datahub-dataset/1", access="PRIVATE", publication_state="PENDING_REVIEW", assets=assets)
        with LineageStore(dsn).transaction(institution) as transaction:
            transaction.put_node("dataset", dataset_id, canonical_digest(document), document, result["coverage"])
            for purpose, item in assets.items():
                transaction.bind_asset("dataset", dataset_id, purpose, item["sha256"], item["bytes"])
            if transaction.get_node("dataset", dataset_id) is None:
                raise CollectionBlocked("DATASET_REGISTRATION_READBACK_FAILED")
        return dataset_id


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--workspace", type=Path, default=os.getenv("SDSS_DATAHUB_WORKSPACE"))
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan")
    plan.add_argument("source", choices=SOURCES)
    plan.add_argument("region")
    plan.add_argument("start", type=date.fromisoformat)
    plan.add_argument("end", type=date.fromisoformat)
    plan.add_argument("--limit", type=int, choices=range(1, 13), default=8)
    run = commands.add_parser("run")
    run.add_argument("plan_id")
    run.add_argument("--approval", required=True)
    run.add_argument("--max-bytes", type=int, required=True)
    run.add_argument("--register", action="store_true")
    args = parser.parse_args()
    collection = Collection(args.root, args.workspace)
    try:
        output = (collection.plan(args.source, args.region, args.start, args.end, args.limit)
                  if args.command == "plan" else collection.run(args.plan_id, approval=args.approval,
                                                                max_bytes=args.max_bytes, register=args.register))
    except CollectionBlocked as error:
        output = {"status": "BLOCKED", "blockers": [str(error)]}
    print(json.dumps(output, ensure_ascii=False))
    return int(output["status"] == "BLOCKED")


if __name__ == "__main__":
    raise SystemExit(main())
