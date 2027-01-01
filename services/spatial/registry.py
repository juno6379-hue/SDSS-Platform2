"""Pinned study inputs and the allowlisted WebGIS tool catalogue."""

import json
from hashlib import sha256

from services.storage.store import StorageError

BOUNDARY = "banten-geollm-20261127-v1:banten-boundary"
ESRI = "banten-geollm-20261127-v1:esri"
DISTRICTS = "datahub-1543f34e6d4ea8cdac7253fdd2ffd6fb259781731483da6de1f7136eb7e19de8"
THERMAL = "datahub-e4432953f5f15251cfd816e61f24f83559f45ab9466cfaefd5399a221cf1e769"
DISTRICT_CODES = {
    "36.01": "Pandeglang", "36.02": "Lebak", "36.03": "Tangerang",
    "36.04": "Serang", "36.71": "Kota Tangerang", "36.72": "Kota Cilegon",
    "36.73": "Kota Serang", "36.74": "Kota Tangerang Selatan",
}
OPERATIONS = {
    "intersect": ("vector", "교집합 (Intersect)", "vector", "vector"),
    "clip": ("vector", "벡터 자르기 (Clip)", "vector", "vector"),
    "union": ("vector", "영역 합집합 (Union)", "vector", "vector"),
    "difference": ("vector", "차집합 (Difference)", "vector", "vector"),
    "buffer": ("vector", "완충구역 (Buffer)", "vector", None),
    "dissolve": ("vector", "영역 병합 (Dissolve)", "vector", None),
    "spatial-join": ("vector", "공간 조인 (Intersects)", "vector", "vector"),
    "vector-metrics": ("statistics", "면적·둘레 (Vector metrics)", "vector", None),
    "raster-clip": ("raster", "지표온도 Native Grid 자르기", "thermal", None),
    "zonal-statistics": ("statistics", "지표온도 구역 통계", "thermal", None),
    "class-area": ("statistics", "Esri 클래스별 면적", "classification", None),
    "cross-tab": ("statistics", "Esri 연차 전이행렬", "classification", "classification"),
}
SCENARIOS = [
    ("lcluc", "토지피복 변화", "READY", "Esri v003 동년 격자 및 반텐 경계"),
    ("climate", "기후 다운스케일링", "BLOCKED", "승인된 반텐 시나리오 격자와 단위·기간 증거 필요"),
    ("carbon", "순탄소 발자국", "BLOCKED", "산정계수·단위·기간이 고정된 결과 레이어 필요"),
    ("biodiversity", "생물다양성", "BLOCKED", "승인된 보호구역·서식지 레이어와 공개 범위 필요"),
    ("coast", "해수면 상승·지반침하", "BLOCKED", "수직 기준면과 시나리오가 검증된 DEM·침하 결과 필요"),
    ("flood", "홍수·가뭄", "BLOCKED", "승인된 위험도·노출 레이어 및 기간 필요"),
    ("wildfire", "산불 위험", "BLOCKED", "관측·예측을 구분하는 승인된 위험도 레이어 필요"),
    ("suitability", "토지적성·수용력 / RDTR", "BLOCKED", "유효한 공식 RDTR/RTRW 원본과 가중치·제약 근거 필요"),
]


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def digest(value):
    return sha256(encoded(value)).hexdigest()


class SpatialError(ValueError):
    """An actionable analysis validation or execution error."""


def published_layers(tx):
    seeds = [
        ("banten", "One Map / BIG · 반텐주", "vector", BOUNDARY, "source", None, "OGC:CRS84"),
        *[(code, name + " · BIG", "vector", DISTRICTS, "standard-geojson", None, "OGC:CRS84")
          for code, name in DISTRICT_CODES.items()],
        ("landsat-st", "Landsat 8 지표온도 · 반텐 표본", "thermal", THERMAL,
         "standard-surface-temperature", 2025, "EPSG:32648"),
        *[(f"esri-{year}", f"Esri v003 토지피복 {year}", "classification", ESRI, f"raster-{year}",
           year, "EPSG:6933") for year in range(2020, 2026)],
    ]
    nodes = {key: tx.get_node("dataset", key) for key in (BOUNDARY, DISTRICTS, THERMAL, ESRI)}
    result = {}
    for layer_id, title, kind, key, purpose, year, crs in seeds:
        node = nodes[key]
        asset = tx.get_asset("dataset", key, purpose) if node else None
        if not asset:
            continue
        doc = node["document"]
        source = doc.get("source", {})
        if kind == "classification":
            source = doc["rasters"].get(str(year), {}).get("source", {})
        source_url = source.get("endpoint") or source.get("dataset_uri") or source.get("uri")
        if not source_url and kind == "classification":
            source_url = "https://livingatlas.arcgis.com/landcover/"
        preview = tx.get_asset("dataset", key, f"preview-{year}") if kind == "classification" else None
        result[layer_id] = {
            "id": layer_id, "title": title, "kind": kind, "dataset_id": key,
            "dataset_sha256": node["sha256"], "asset_sha256": asset["sha256"],
            "byte_count": asset["byte_count"], "purpose": purpose,
            "version": str(source.get("provider_version") or ("v003" if kind == "classification"
                           else doc.get("qc", {}).get("scene") or node["sha256"][:16])),
            "source": source_url, "license": source.get("license"), "year": year, "crs": crs,
            "resolution_m": {"classification": 10, "thermal": 30}.get(kind),
            "qc": doc.get("qc", {}).get("status") or "PINNED_STUDY_INPUT",
            "preview": {"bounds": doc["display"]["bounds"], "sha256": preview["sha256"]} if preview else None,
        }
    return result


def resolve(layers, payload):
    operation = payload["operation"]
    group, label, required_a, required_b = OPERATIONS[operation]
    plan = {"operation": operation, "group": group, "label": label, "schema": "sdss-webgis-plan/1"}
    for name, expected in (("a", required_a), ("b", required_b), ("aoi", "vector")):
        value = payload.get(name)
        if not expected:
            if value:
                raise SpatialError("UNEXPECTED_INPUT")
            continue
        layer = layers.get(value["id"]) if value else None
        if not layer or layer["kind"] != expected:
            raise SpatialError("LAYER_UNAVAILABLE_OR_WRONG_TYPE")
        if layer["asset_sha256"] != value["asset_sha256"]:
            raise SpatialError("LAYER_VERSION_MISMATCH")
        plan[name] = layer
    if operation == "cross-tab" and plan["a"]["year"] >= plan["b"]["year"]:
        raise SpatialError("YEARS_MUST_INCREASE")
    distance = payload.get("distance_m")
    if operation == "buffer":
        if distance is None or not 1 <= distance <= 5000:
            raise SpatialError("BUFFER_DISTANCE_OUT_OF_RANGE")
        plan["distance_m"] = distance
    elif distance is not None:
        raise SpatialError("UNEXPECTED_DISTANCE")
    return plan


def verify_asset(objects, institution, layer, output):
    if not 0 < layer["byte_count"] <= 32 * 1024**2:
        raise StorageError("WEBGIS_INPUT_BYTES_LIMIT")
    objects.verify(institution, layer["asset_sha256"], layer["byte_count"], output)
