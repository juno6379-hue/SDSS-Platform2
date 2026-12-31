"""Read content-pinned optical display assets through the common province contract."""

import json
from pathlib import Path as FilePath
from typing import Annotated, Literal

from fastapi import HTTPException, Path, Request, Response

from services.datahub.connectors.onemap.boundary import PROVINCES
from services.lcluc.province_optical_contract import (
    LAYERS,
    SCHEMA,
    WEST_JAVA_LEGACY_SCHEMA,
    index_path,
)

from .lcluc_boundaries import SNAPSHOT_SHA256
from .lcluc_sentinel_explorer import _thumbnail
from .results import check_local

PREFIX = "/api/lcluc/province-optical"
LEGACY = "/api/lcluc/west-java-province/optical"
Sensor = Literal["sentinel-2", "landsat"]
Year = Annotated[int, Path(ge=2020, le=2025)]


def read_json(store, relative):
    with store.safe_path(relative.as_posix()).open("rb") as stream:
        payload = stream.read(2 * 1024 * 1024 + 1)
    if len(payload) > 2 * 1024 * 1024:
        raise ValueError("Province evidence exceeds size limit")
    return json.loads(payload)


def optical_index(store, region):
    if region not in PROVINCES:
        raise HTTPException(404, detail="LCLUC_PROVINCE_NOT_SUPPORTED")
    try:
        index = read_json(store, index_path(region))
    except FileNotFoundError as error:
        raise HTTPException(404, detail="LCLUC_PROVINCE_OPTICAL_NOT_PUBLISHED") from error
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise HTTPException(409, detail="LCLUC_PROVINCE_OPTICAL_UNAVAILABLE") from error
    try:
        from services.lcluc.province_esri_preview import OUTPUT as ESRI_DISPLAY

        annual_map = read_json(store, ESRI_DISPLAY / region / "index.json")
        valid_schemas = {SCHEMA, WEST_JAVA_LEGACY_SCHEMA} if region == "west_java" else {SCHEMA}
        if (
            index["schema_version"] not in valid_schemas
            or index["region"] != region
            or annual_map["region"] != region
            or index["boundary_sha256"] != SNAPSHOT_SHA256
            or annual_map["boundary_sha256"] != SNAPSHOT_SHA256
            or index["bounds"] != annual_map["bounds"]
            or not index["sensors"]
            or not set(index["sensors"]) <= LAYERS.keys()
        ):
            raise ValueError("Province optical and land-cover display identity mismatch")
        return index
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise HTTPException(409, detail="LCLUC_PROVINCE_OPTICAL_UNAVAILABLE") from error


def metadata(store, region, url):
    index = optical_index(store, region)
    return {
        "region": region,
        "coverage_scope": index.get("coverage_scope", "province_composite"),
        "preview_resolution_map_m": index["preview_resolution_map_m"],
        "sensors": {
            sensor: {
                year: {
                    **{key: value for key, value in row.items() if key != "layers"},
                    "layers": {
                        "infrared" if name == "cir" and url != LEGACY else name:
                            f"{url}/{sensor}/{year}/{name}"
                        for name in row["layers"]
                    },
                }
                for year, row in years.items()
            }
            for sensor, years in index["sensors"].items()
        },
        "changes": {
            sensor: {pair: f"{url}/{sensor}/change/{pair}" for pair in pairs}
            for sensor, pairs in index.get("changes", {}).items()
        },
    }


def mount_province_optical(app, store, pinned_bytes):
    def png(region, pin, thumbnail=False):
        if pin is None:
            raise HTTPException(404, detail="LCLUC_PROVINCE_OPTICAL_LAYER_NOT_READY")
        if (
            FilePath(pin["path"]).parent != index_path(region).parent
            or not 0 < pin["bytes"] <= 8 * 1024 * 1024
        ):
            raise HTTPException(409, detail="LCLUC_PROVINCE_OPTICAL_PIN_INVALID")
        raw = pinned_bytes(store, pin)
        if thumbnail:
            raw = _thumbnail(store.safe_path(pin["path"]), pin["sha256"])
        return Response(raw, media_type="image/png")

    def asset(region, sensor, year, layer, thumbnail):
        name = "cir" if layer == "infrared" and sensor == "sentinel-2" else layer
        if name not in LAYERS[sensor]:
            raise HTTPException(404, detail="LCLUC_PROVINCE_OPTICAL_LAYER_NOT_SUPPORTED")
        index = optical_index(store, region)
        return png(region, index["sensors"].get(sensor, {}).get(str(year), {}).get("layers", {}).get(name), thumbnail)

    @app.get(f"{PREFIX}/{{region}}")
    def catalog(request: Request, region: str):
        check_local(request)
        return metadata(store, region, f"{PREFIX}/{region}")

    @app.get(f"{PREFIX}/{{region}}/{{sensor}}/change/{{pair}}")
    def sensor_change(request: Request, region: str, sensor: Sensor, pair: str):
        check_local(request)
        return png(region, optical_index(store, region).get("changes", {}).get(sensor, {}).get(pair))

    @app.get(f"{PREFIX}/{{region}}/{{sensor}}/{{year}}/{{layer}}")
    def sensor_layer(request: Request, region: str, sensor: Sensor, year: Year, layer: str, thumbnail: bool = False):
        check_local(request)
        return asset(region, sensor, year, layer, thumbnail)

    @app.get(LEGACY)
    def west_java_catalog(request: Request):
        check_local(request)
        return metadata(store, "west_java", LEGACY)

    @app.get(f"{LEGACY}/{{sensor}}/change/{{pair}}")
    def west_java_change(request: Request, sensor: Sensor, pair: str):
        check_local(request)
        return png("west_java", optical_index(store, "west_java").get("changes", {}).get(sensor, {}).get(pair))

    @app.get(f"{LEGACY}/{{sensor}}/{{year}}/{{layer}}")
    def west_java_layer(request: Request, sensor: Sensor, year: Year, layer: str, thumbnail: bool = False):
        check_local(request)
        return asset("west_java", sensor, year, layer, thumbnail)
