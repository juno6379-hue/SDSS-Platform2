"""Read-only eligibility for existing GeoAI inputs in an authorized institution catalog."""

from dataclasses import dataclass
from datetime import date
from re import compile

from services.api.lcluc_boundaries import SNAPSHOT_SHA256
from services.mlops.gates import MLOpsPolicy

from .catalog import default_catalog

SAFE_ID = compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,159}$")
SHA256 = compile(r"^[a-f0-9]{64}$")
ACCESS_CLASSES = {"PUBLIC", "PRIVATE", "RESTRICTED", "CONFIDENTIAL"}
POLICY = MLOpsPolicy()


@dataclass(frozen=True)
class Requirement:
    id: str
    label: str
    products: tuple[str, ...] = ()
    units: tuple[str, ...] = ()
    time_kind: str = "observed"
    required: bool = True
    independent: bool = False


OPTICAL = Requirement("surface-reflectance-composite", "권한 검수된 동년 광학 반사도 합성",
                      ("gee-sentinel-2-l2a", "gee-landsat-8-sr", "gee-landsat-9-sr", "sentinel-2-l2a", "landsat-sr"),
                      ("reflectance",))
ELEVATION = Requirement("terrain-elevation", "기준면이 확인된 지형 표고",
                        ("gee-glo30", "gee-srtm", "big-demnas"), ("m",), "static")
LAND_COVER = Requirement("land-cover-map", "클래스 정의가 고정된 동년 토지피복",
                         ("gee-mapbiomas-4-1", "gee-worldcover-2020", "gee-worldcover-2021",
                          "gee-dynamic-world", "esri-land-cover", "klhk-land-cover"), ("class-code",))
PRECIPITATION = Requirement("observed-precipitation", "관측·재분석 기반 강수 시계열",
                            ("gee-chirps", "gee-era5-hourly", "gee-era5-daily"), ("mm/day", "mm/month"))
WATER_HISTORY = Requirement("surface-water-history", "등록 수체 이력",
                            ("gee-jrc-monthly-water", "gee-jrc-surface-water"), ("class-code",), required=False)

MODEL_REQUIREMENTS = {
    "lcluc": (
        OPTICAL,
        Requirement("training-land-cover-label", "사용 승인된 동년 학습 라벨", units=("class-code",)),
        Requirement("independent-land-cover-reference", "공간적으로 분리된 독립 판독·현장 참조",
                    units=("class-code",), independent=True),
        Requirement("comparison-land-cover", "동년 기관·외부 제품 비교자료", LAND_COVER.products,
                    LAND_COVER.units, required=False),
    ),
    "climate": (
        PRECIPITATION,
        Requirement("observed-air-temperature", "관측·재분석 기반 기온 시계열",
                    ("gee-era5-hourly", "gee-era5-daily"), ("K", "°C")),
        ELEVATION,
        Requirement("climate-station-reference", "BMKG 등 독립 기상 관측", independent=True),
        Requirement("climate-projection", "모델·SSP가 고정된 미래 전망",
                    ("gee-cmip6-ssp245", "gee-cmip6-ssp585"), time_kind="projected", required=False),
        Requirement("land-surface-temperature", "지표온도 보조자료",
                    ("gee-modis-lst", "gee-landsat-8-st", "gee-landsat-9-st", "landsat-st"),
                    ("K", "°C"), required=False),
    ),
    "carbon": (
        LAND_COVER,
        Requirement("biomass-density", "단위·불확실성이 검수된 생물량",
                    ("gee-gedi-biomass",), ("Mg/ha", "tC/ha")),
        Requirement("emission-factor", "부문별 공식 배출계수", units=("tCO2e/activity",), time_kind="static"),
        Requirement("carbon-inventory-reference", "독립 현장 플롯 또는 공식 인벤토리", independent=True),
        Requirement("soil-carbon", "토양 탄소 보조자료", ("gee-soil-organic-carbon", "gee-soil-carbon"), required=False),
        Requirement("burned-area", "확정 소실면적 보조자료", ("gee-modis-burned-area",), ("ha",), required=False),
    ),
    "biodiversity": (
        Requirement("vegetation-phenology", "식생 계절 변동 피처",
                    ("gee-modis-vegetation", "gee-modis-lai-fpar", "gee-sentinel-2-l2a")),
        ELEVATION,
        Requirement("official-protected-area", "공식 보호구역 경계", time_kind="static"),
        Requirement("species-occurrence-reference", "사용범위가 승인된 독립 종 관측", independent=True),
        WATER_HISTORY,
    ),
    "coastal": (
        Requirement("official-shoreline", "공식 해안선", ("big-coastline",), time_kind="static"),
        Requirement("tidal-datum-observation", "수직기준면이 정합된 조위 관측", units=("m",)),
        Requirement("ground-displacement", "InSAR/GNSS 지반변위 시계열", units=("mm/year",)),
        ELEVATION,
        Requirement("coastal-survey-reference", "독립 해안 측량·변위 관측", independent=True),
        WATER_HISTORY,
        Requirement("sar-backscatter", "GRD 레이더 후방산란 보조자료",
                    ("gee-sentinel-1-grd", "sentinel-1-grd"), ("dB",), required=False),
    ),
    "flood": (
        Requirement("sar-flood-pair", "궤도·관측 조건을 고정한 전후 SAR",
                    ("gee-sentinel-1-grd", "sentinel-1-grd"), ("dB",)),
        PRECIPITATION,
        ELEVATION,
        Requirement("hydrologic-observation", "유량·수위 등 수문 관측"),
        Requirement("flood-event-reference", "독립 침수 경계·사건 판독", independent=True),
        WATER_HISTORY,
    ),
}

MODEL_TASKS = {"lcluc": "lcluc_segmentation", "climate": "structured_climate_features"}

SPECIALTIES = (
    ("wildfire-risk", "산불 위험", ("climate", "lcluc", "carbon", "flood"),
     ("기상·식생 장기 피처", "공식 산불 이력", "독립 사건 표본")),
    ("wildfire-burned-area", "산불 피해면적", ("carbon", "lcluc"),
     ("동계절 전후 dNBR", "MODIS 소실면적·QA", "독립 피해면적 확인")),
    ("land-suitability", "토지 적성", ("lcluc", "biodiversity", "flood", "climate"),
     ("지형·토양·기후", "공식 RDTR·보호구역", "법정 제한 및 가중치 근거")),
    ("crop-rice", "논·농경지 분류", ("lcluc", "climate", "flood"),
     ("광학·SAR 다계절 피처", "동년 승인 논 라벨", "독립 공간 표본")),
    ("mangrove-aquaculture", "맹그로브·양식장 분류", ("lcluc", "biodiversity", "coastal", "carbon"),
     ("SWIR·NDWI·조위", "동년 해안·서식지 라벨", "독립 분류 표본")),
    ("oil-palm-pulpwood", "팜유·목재조림 분류", ("lcluc", "carbon"),
     ("다계절 분광·레이더 피처", "공식 승인 특화 라벨", "독립 공간 표본")),
    ("urban-growth-urban-heat", "도시 확장·열환경", ("lcluc", "climate"),
     ("Landsat 지표온도·NDBI", "동년 도시·RDTR", "동시각 독립 관측")),
    ("shoreline-change", "해안선 변화", ("coastal", "lcluc"),
     ("광학 수역·SAR", "공식 해안선·조위", "동기준면 독립 측량")),
    ("extreme-climate-drought", "극한기후·가뭄", ("climate", "flood"),
     ("관측 강수·기온 시계열", "기준기간 및 공식 관측", "SSP 전망 앙상블")),
    ("policy-scenario", "정책 시나리오", tuple(MODEL_REQUIREMENTS),
     ("승인 Result ID", "공식 공간계획·법령", "민감도·독립 근거")),
)


def feature_of(row):
    feature = row.get("model_feature")
    return feature if isinstance(feature, dict) else {}


def scope_matches(row):
    provinces = row.get("provinces")
    return isinstance(provinces, (tuple, list)) and "Banten" in provinces


def has_digest(value):
    return isinstance(value, str) and bool(SHA256.fullmatch(value))


def period_date(value, *, annual=False, end=False):
    if not isinstance(value, str):
        return None
    if annual and len(value) == 4:
        value += "-12-31" if end else "-01-01"
    try:
        return date.fromisoformat(value) if len(value) == 10 else None
    except ValueError:
        return None


def is_valid_ratio(value, minimum):
    return type(value) in (int, float) and minimum <= value <= 1


def overlaps_training_label_source(feature, available):
    for row in available.values():
        training = feature_of(row)
        if training.get("semantic_type") == "training-land-cover-label" and scope_matches(row):
            if any(feature.get(pin) and feature[pin] == training.get(pin)
                   for pin in ("source_dataset_id", "source_dataset_sha256", "artifact_sha256")):
                return True
    return False


def proof_blockers(requirement, row, available, start, end):
    feature = feature_of(row)
    blockers = []
    typed = feature.get("semantic_type") == requirement.id
    if not typed or feature.get("representation") in {"SAMPLE", "GAP_SUPPORT", "NATIVE_EXTRACT"}:
        blockers.append("VALIDATED_FEATURE_REQUIRED")
    if (row.get("model_input_status") in {"GEE_PRIVATE_NATIVE_SAMPLE_ONLY", "GAP_COMPOSITE_INPUT_READY"}
            or row.get("gap_eligible_pixels") is not None):
        blockers.append("SAMPLE_OR_GAP_SUPPORT_ONLY")
    if row.get("quality_status") != "PASS" or feature.get("evidence_level") != "VERIFIED_REAL":
        blockers.append("REAL_FEATURE_QC_REQUIRED")
    if row.get("access_class") not in ACCESS_CLASSES or feature.get("record_approval") != "APPROVED_FOR_ANALYSIS":
        blockers.append("ANALYSIS_RIGHTS_REQUIRED")
    if (not has_digest(row.get("sha256")) or not row.get("version") or not feature.get("recipe_id")
            or not feature.get("recipe_version") or not has_digest(feature.get("recipe_sha256"))
            or not has_digest(feature.get("artifact_sha256"))
            or type(row.get("asset_count")) is not int or row["asset_count"] < 1):
        blockers.append("VERSIONED_FEATURE_PINS_REQUIRED")
    source_id = feature.get("source_dataset_id")
    source = available.get(source_id) if isinstance(source_id, str) and source_id != row["id"] else None
    if (source is None or not has_digest(feature.get("source_dataset_sha256"))
            or source.get("sha256") != feature["source_dataset_sha256"]):
        blockers.append("AUTHORIZED_SOURCE_LINEAGE_REQUIRED")
    if (feature.get("spatial_scope") != "PROVINCE" or feature.get("boundary_sha256") != SNAPSHOT_SHA256
            or not is_valid_ratio(feature.get("spatial_coverage_ratio"), POLICY.min_spatial_coverage)
            or not is_valid_ratio(feature.get("valid_pixel_ratio"), POLICY.min_valid_pixel_ratio)):
        blockers.append("PROVINCE_COVERAGE_EVIDENCE_REQUIRED")
    if feature.get("representation") == "RASTER":
        resolution = feature.get("native_resolution_m")
        if not row.get("crs") or type(resolution) not in (int, float) or not 0 < resolution < float("inf"):
            blockers.append("NATIVE_GRID_REQUIRED")
    elif feature.get("representation") not in {"VECTOR", "TABLE"}:
        blockers.append("FEATURE_REPRESENTATION_REQUIRED")
    if not feature.get("unit") or requirement.units and feature.get("unit") not in requirement.units:
        blockers.append("EXPECTED_INPUT_UNIT_REQUIRED")
    if feature.get("time_kind") != requirement.time_kind:
        blockers.append("TIME_KIND_MISMATCH")
    if requirement.time_kind != "static":
        annual = feature.get("cadence") == "annual"
        recorded_start = period_date(row.get("start_date"), annual=annual)
        recorded_end = period_date(row.get("end_date"), annual=annual, end=True)
        if (not start or not end or not recorded_start or not recorded_end
                or not recorded_start <= start <= end <= recorded_end
                or feature.get("period_coverage_complete") is not True):
            blockers.append("REQUESTED_PERIOD_NOT_COVERED")
    if requirement.independent and (
        feature.get("independent_reference") is not True or feature.get("reference_kind") != "independent_ground_truth"
    ):
        blockers.append("INDEPENDENT_REFERENCE_REQUIRED")
    if requirement.id == "independent-land-cover-reference" and overlaps_training_label_source(feature, available):
        blockers.append("INDEPENDENT_REFERENCE_OVERLAPS_TRAINING_SOURCE")
    if requirement.id == "climate-projection" and not (feature.get("climate_model") and feature.get("scenario")):
        blockers.append("MODEL_AND_SCENARIO_REQUIRED")
    if requirement.id == "sar-flood-pair" and not (feature.get("event_pair") is True and feature.get("orbit_match") is True):
        blockers.append("MATCHED_EVENT_SAR_PAIR_REQUIRED")
    return blockers


def input_readiness(model_id, rows, *, region="banten", start: date | None = None, end: date | None = None):
    """Evaluate projected catalog rows already scoped by the caller to the authenticated institution."""
    if model_id not in MODEL_REQUIREMENTS:
        raise ValueError("UNKNOWN_TOOLBOX_MODEL")
    if region != "banten":
        raise ValueError("UNSUPPORTED_READINESS_REGION")
    if (start is None) != (end is None) or start and end and start > end:
        raise ValueError("INVALID_ASSESSMENT_PERIOD")
    available = {
        row["id"]: row for row in rows
        if isinstance(row, dict) and isinstance(row.get("id"), str) and SAFE_ID.fullmatch(row["id"])
        and row.get("access_class") in ACCESS_CLASSES and row.get("registered_at")
    }
    results = []
    for requirement in MODEL_REQUIREMENTS[model_id]:
        candidates = [
            (key, row) for key, row in available.items()
            if scope_matches(row)
            and (feature_of(row).get("semantic_type") == requirement.id or row.get("product_id") in requirement.products)
        ]
        checked = [(key, proof_blockers(requirement, row, available, start, end)) for key, row in candidates]
        passed = [key for key, blocked in checked if not blocked]
        reasons = [] if passed else sorted({code for _, checks in checked for code in checks})
        status = "ELIGIBLE" if passed else "BLOCKED" if checked else "MISSING"
        results.append({
            "id": requirement.id, "label": requirement.label, "required": requirement.required,
            "independent": requirement.independent, "status": status,
            "blockers": reasons or (["REGISTERED_FEATURE_MISSING"] if not checked else []),
            "dataset_ids": (passed or [key for key, _ in checked])[:8],
            "eligible_count": len(passed), "candidate_count": len(checked),
        })
    required = [row for row in results if row["required"]]
    met = sum(row["status"] == "ELIGIBLE" for row in required)
    contract = next((row for row in default_catalog() if row.model_id == MODEL_TASKS.get(model_id)), None)
    independent = any(row["independent"] and row["status"] == "ELIGIBLE" for row in required)
    return {
        "schema": "sdss-toolbox-input-readiness/1", "model_id": model_id, "region": region,
        "period": {"start": start.isoformat() if start else None, "end": end.isoformat() if end else None},
        "status": "READY" if met == len(required) else "BLOCKED",
        "required_total": len(required), "required_met": met, "requirements": results,
        "signature": {"id": contract.model_id, "version": contract.version, "sha256": contract.signature_sha256}
        if contract else None,
        "independent_validation": {"reference_ready": independent, "accuracy": None},
        "deployment": {"allowed": False, "status": "BLOCKED", "blockers": [
            "INDEPENDENT_EVALUATION_REQUIRED", "DEPLOYMENT_APPROVAL_REQUIRED",
        ]},
        "specialties": [
            {"id": key, "label": label, "parent_models": list(parents), "inputs": list(inputs),
             "status": "BLOCKED", "execution_allowed": False, "blockers": ["SPECIALTY_EXECUTION_EVIDENCE_REQUIRED"]}
            for key, label, parents, inputs in SPECIALTIES if model_id in parents
        ],
        "execution_started": False,
    }
