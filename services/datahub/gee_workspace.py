"""Read-only, institution-scoped view of the GEE acceptance evidence."""

import json
import re
from pathlib import Path

from services.datahub.banten_gap_review import latest_report
from services.datahub.banten_same_scene_review import comparison_report
from services.datahub.collection_pipeline import Collection
from services.datahub.collection_sources import (
    CollectionBlocked,
    canonical_digest,
    source_info,
    time_window,
)
from services.datahub.earth_engine_collector import profile_discovery
from services.datahub.earth_engine_profiles import CUSTOM, PROFILES
from services.datahub.gee_workflow import recipe_descriptor
from services.storage.dataset_catalog import catalog_snapshot

REGION = "banten"
YEARS = (2021, 2022, 2025)
SCOPE = "EARTH_ENGINE_BANTEN_NATIVE_SAMPLE"
DOC = "docs/data/GEE_COLLECTOR_PROCESSOR_ACCEPTANCE.md"
UNIFIED = "docs/data/BANTEN_GEE_UNIFIED_COLLECTOR.md"
B3 = "evidence/gee/banten/b3-same-scene-comparison.json"
B3_LANDSAT = "evidence/gee/banten/b3-landsat-same-scene.json"
B4 = "evidence/gee/banten/b4-held-coverage.json"
B5 = "evidence/gee/banten/b5-reference-audit.json"
WORKER = "evidence/gee/banten/b4-2022-gcs-worker-recheck.json"
SOURCE = "evidence/gee/banten/source-probe.json"
CLIMATE = "evidence/gee/banten/daily-climate-samples.json"
NATIVE_QC = "evidence/gee/banten/native-product-qc.json"
TOOLBOX = "docs/data/GEE_TOOLBOX_INPUT_READINESS.md"
BROWSER = "evidence/gee/banten/browser-staging.json"
K8S = "evidence/gee/banten/kubernetes-restart.json"
DELIVERABLES = "evidence/gee/banten/deliverable.unknown.json"
STATUS_CODE = re.compile(r"(?:EARTH_ENGINE|MAPBIOMAS|ONE_MAP|PROVIDER_HTTP)_[A-Z0-9_]{1,110}")

STAGES = (
    ("B0", "기준선과 저장소", "VERIFIED_REAL",
     "운영 자료와 분리한 저장소·기존 화면 기준선을 기록했다.", DOC),
    ("B1", "소스와 메타데이터", "PARTIAL",
     "공개 자산의 실제 응답을 확인했다. 기관 자산과 실행 권한은 자료별로 확인한다.", SOURCE),
    ("B2", "반텐 원천 표본 수집", "PARTIAL",
     "등록된 광학·열·SAR·지형 표본은 카탈로그에서 확인한다. 표본 QC는 전역 승인 근거와 구분한다.", UNIFIED),
    ("B3", "GEE·STAC 동일 장면", "PARTIAL",
     "Sentinel-2 기술 검증 표본 1건을 확인했다. Landsat 동일 장면 대조와 독립 정확도는 미확보다.", B3),
    ("B4", "반텐 Sentinel-2 전역 공백", "PARTIAL",
     "보유 자료의 2021·2022·2025년 전후 감사와 승인된 2022년 새 Export의 상태를 구분한다.", B4),
    ("B5", "연차 토지피복 참조", "PARTIAL",
     "MapBiomas 4.1·Esri는 확보 범위에서 비교한다. WorldCover는 동년 약한 참조이며 KLHK 원본이 필요하다.", DOC),
    ("B6", "기후·지형·강수", "PARTIAL",
     "CHIRPS·ERA5-Land·CMIP6의 일별 원천 표본을 확인했다. 지역 시계열과 독립 관측이 추가로 필요하다.", CLIMATE),
    ("B7", "GeoAI 모델 입력", "PARTIAL",
     "기존 스테이징의 6개 모델 입력 준비도 조회 이력이다. 신규 모델 실행·독립검증·사람 승인은 별도다.", TOOLBOX),
    ("B8", "화면·API·배포 검증", "PARTIAL",
     "기존 스테이징의 동일 ID 연계와 Pod 재시작 기록이다. 신규 작업공간 브라우저와 외부 작업 복구는 별도 검증한다.", K8S),
)

CHECKS = (
    ("소스 미설정", "TESTED_SYNTHETIC", "소스 미설정 시 차단 및 기존 수집 경로 회귀 시험.", DOC),
    ("인증과 권리", "PARTIAL", "공개 메타데이터 접근 실측. Export 및 기관 권리는 별도.", SOURCE),
    ("소스 등록부", "PARTIAL", "등록 프로필과 실제 메타데이터 확인. 미검증 제품은 별도 표시.", SOURCE),
    ("AOI 계획 고정", "PARTIAL", "One Map 경계 및 원천 개정본을 고정한 시험 계획.", B4),
    ("비용·역할", "PARTIAL", "기관 인증과 승인 상한을 검사한다. 실제 외부 작업 실행 권한은 별도.", DOC),
    ("원격 Export", "BLOCKED", "실제 원격 태스크 ID 및 객체 generation·readback 증거가 없다.", WORKER),
    ("멱등과 복구", "TESTED_SYNTHETIC", "429·응답 모호성·재시도·원격 조정 로직의 합성 시험.", DOC),
    ("취소·중지·재개", "TESTED_SYNTHETIC", "중지·취소 상태 전이의 합성 시험. 원격 실작업 증거가 필요하다.", DOC),
    ("입고 바이트·해시", "PARTIAL", "기등록 자산의 해시·계보를 확인했다. 신규 Export 객체 검증은 대기한다.", B4),
    ("기관별 접근 통제", "PARTIAL", "기관 조회를 인증 후 제공한다. 운영 환경의 기관 간 격리 실증은 별도.", DOC),
    ("카탈로그 KPI", "VERIFIED_REAL", "기관 Dataset 수와 기존 6 KPI를 스테이징에서 검증했다.", BROWSER),
    ("Sentinel-2 동일 장면", "VERIFIED_REAL", "동일 장면 표본의 6밴드·SCL과 10m/20m 그리드를 대조했다.", B3),
    ("Landsat SR 동일 장면", "BLOCKED", "동일 장면 GEE·STAC 원본 쌍의 대조 증거가 필요하다.", "docs/data/BANTEN_GEE_B3_SAME_SCENE.md"),
    ("Landsat ST", "PARTIAL", "보유 표본 QC 증거. 추가 동일시점 표본 검산이 필요하다.", DOC),
    ("Sentinel-1 GRD", "PARTIAL", "IW 표본과 품질 메타데이터를 확인했다. 독립 침수 검증은 별도.", UNIFIED),
    ("DEM", "PARTIAL", "GLO-30 표본과 DEMNAS 검수 실패를 구분한다. 수직 기준 검증이 남았다.", DOC),
    ("연차 광학 공백", "PARTIAL", "같은 100m 격자의 실측과 신설 Export 차단을 구분한다.", B4),
    ("센서별 독립 적격", "PARTIAL", "센서별 QA 상태를 유지한다. 공통 분석 자격은 별도 판정한다.", DOC),
    ("MapBiomas 4.1", "PARTIAL", "반텐 2024 확보 범위의 실자료. 2020~2023 추가 검수가 필요하다.", UNIFIED),
    ("Esri·WorldCover·KLHK", "PARTIAL", "동년 제품 비교와 독립 정확도를 분리한다. KLHK 원본 수급이 필요하다.", DOC),
    ("파일·격자·QC", "PARTIAL", "해시·크기·CRS·NoData 오류 시험과 기등록 파일 재검사를 구분한다.", DOC),
    ("기후 단위 검수", "PARTIAL", "일별 native 표본과 단위 확인. 장기 통계 및 관측 검증은 별도.", CLIMATE),
    ("6대 Toolbox 모델", "PARTIAL", "기존 모델 ID와 입력 준비도의 조회를 확인했다. 필수 조건이 빠지면 실행을 막는다.", TOOLBOX),
    ("특화분석", "BLOCKED", "실제 사건·공식·독립 참조와 입력 계보가 함께 필요하다.", TOOLBOX),
    ("MLOps", "PARTIAL", "후보 입력과 배포 승인 가드를 구분한다. 독립 표본 없는 운영 활성화는 차단한다.", DOC),
    ("WebGIS", "PARTIAL", "등록 수치와 감사 지도 연결 증거. 새 전역 COG와 공간 연산 검증은 별도.", BROWSER),
    ("GeoLLM·보고서", "PARTIAL", "같은 자료 계보를 조회한다. 등록 결과의 3개 언어 재현 검증은 별도.", BROWSER),
    ("UI·접근성", "PARTIAL", "기존 브라우저 기록과 새 작업공간의 후속 검증을 구분한다.", BROWSER),
    ("Docker·Kubernetes", "PARTIAL", "격리 Pod 재시작 뒤 동일 등록 자료를 재조회했다. 실제 원격 작업 복구는 별도.", K8S),
    ("D1~D21", "BLOCKED", "계약 원문과 개별 수용 기준 확보 후 증거를 연결할 수 있다.", DELIVERABLES),
)


def read_evidence(root, ref):
    repo = Path(__file__).resolve().parents[2]
    for base in dict.fromkeys((Path(root), repo, repo / 'verified-gee-evidence')):
        try:
            with (base / ref).open("rb") as file:
                data = json.loads(file.read(2_000_000))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            return data
    return {}


def source_registry(root):
    probe = read_evidence(root, SOURCE)
    observed = {row["source"]: row for row in probe.get("products", []) if isinstance(row.get("source"), str)}
    sources = []
    for key, profile in PROFILES.items():
        record = observed.get(key, {})
        sources.append({
            "id": key, "title": profile.label, "category": profile.group, "provider": "Google Earth Engine",
            "asset_ids": [profile.asset], "asset_kind": profile.kind, "bands": list(profile.bands),
            "status": record.get("metadata_status", "IMPLEMENTED_UNVERIFIED"),
            "blocker": record.get("blocker"),
            "checked_at": probe.get("checked_at") if record else None,
            "resolution_m": [10, 20] if key == "gee-sentinel-2-l2a" else None,
            "temporal": profile.cadence, "suggested_start": profile.start, "suggested_end": profile.end,
            "reference_year": profile.reference_year, "license": profile.license,
            "license_url": profile.license if profile.license.startswith("https://") else None,
            "docs_url": profile.docs, "units": profile.units, "access": "PRIVATE",
            "scope": "RECORDED_PROVIDER_METADATA", "searchable": True,
        })
    sources.append({
        "id": CUSTOM, "title": "기관 전용 Earth Engine 자산", "category": "기관 자산",
        "provider": "Google Earth Engine", "asset_ids": [], "bands": [], "resolution_m": None,
        "temporal": "기관 승인 버전별", "license_url": None, "docs_url": None, "checked_at": None,
        "status": "BLOCKED", "blocker": "EARTH_ENGINE_CUSTOM_ASSET_REVIEW_REQUIRED",
        "access": "RESTRICTED", "searchable": False,
    })
    return sources


def boundary_view(root):
    try:
        polygon, digest = Collection(root).polygon(REGION)
    except CollectionBlocked as error:
        return {"region": REGION, "status": "BLOCKED", "blocker": str(error),
                "crs": "EPSG:4326", "bbox": None, "sha256": None}
    return {"region": REGION, "status": "VERIFIED_REAL", "blocker": None,
            "crs": "EPSG:4326", "bbox": list(polygon.bounds), "sha256": digest}


def workload_review(root):
    report = read_evidence(root, WORKER)
    if report.get("schema") != "sdss-banten-b4-gcs-worker-recheck/1":
        report = {}
    approval, execution = report.get("approval", {}), report.get("execution", {})
    if (approval.get("region"), approval.get("sensor"), approval.get("year")) != (REGION, "sentinel-2", 2022):
        approval = {}
    observed_status = report.get("status")
    blocker = observed_status if observed_status == "BLOCKED_WORKER_GCS_OBJECT_PERMISSIONS" else None
    latest_probe = report.get("latest_read_only_recheck", {})
    return {
        "status": "BLOCKED" if blocker else "UNVERIFIED", "scope": "RECORDED_BANTEN_2022_EXPORT_PREFLIGHT",
        "approval_status": approval.get("state"), "external_state": (
            "NO_OPERATIONS_CREATED" if execution.get("remote_operations_created") == 0 else "UNCONFIRMED"
        ),
        "checked_at": latest_probe.get("checked_at") or report.get("recorded_at"),
        "prefix_list_http": latest_probe.get("prefix_list_http"),
        "blockers": [blocker] if blocker else [],
        "windows": approval.get("windows"), "tasks": approval.get("max_tasks"),
        "max_bytes": approval.get("max_transfer_bytes"), "submitted": execution.get("remote_operations_created"),
        "received_bytes": execution.get("pixel_payload_bytes"), "new_qc": execution.get("new_qc_results"),
        "new_registrations": execution.get("new_data_lake_registrations"),
    }


NATIVE_METRICS = {
    "gee-landsat-8-st": ("temperature", "uncertainty"),
    "gee-sentinel-1-grd": ("vv_db", "vh_db", "vv_sigma0_linear", "vh_sigma0_linear", "incidence_angle_native_grid"),
    "gee-srtm": ("elevation",),
    "gee-glo30": ("elevation", "provider_height_error"),
    "gee-jrc-surface-water": ("occurrence", "recurrence", "seasonality"),
}


def native_metrics(source, results):
    if source in NATIVE_METRICS:
        values = [(key, results.get(key, {})) for key in NATIVE_METRICS[source]]
        columns = ("count", "min", "max")
    else:
        values = list(results.get("bands", {}).items())
        columns = ("valid_pixels", "minimum", "maximum")
    return [
        {"id": key, "unit": metric["unit"], "pixels": metric[columns[0]],
         "min": metric[columns[1]], "max": metric[columns[2]], "mean": metric["mean_unweighted_native_pixels"]}
        for key, metric in values
        if {"unit", "mean_unweighted_native_pixels", *columns} <= metric.keys()
    ]


def native_qc_view(root):
    report = read_evidence(root, NATIVE_QC)
    if (report.get("schema"), report.get("region"), report.get("evidence_level")) != (
        "sdss-gee-native-product-qc/1", REGION, "VERIFIED_REAL"
    ):
        return None
    products = []
    for item in report.get("products", []):
        source = item.get("source")
        if source not in PROFILES:
            continue
        samples = []
        for sample in item.get("samples", []):
            results = sample.get("results", {})
            samples.append({
                "observed_at": sample.get("provider_acquisition_stamp"), "version": sample.get("provider_updated_at"),
                "status": results.get("status"), "metrics": native_metrics(source, results),
            })
        if samples:
            products.append({
                "source_id": source, "title": PROFILES[source].label, "samples": samples,
                "local_intake_status": item.get("local_intake_status"),
                "independent_validation": None,
            })
    return {
        "status": "VERIFIED_REAL", "scope": report["scope"], "evidence": NATIVE_QC,
        "product_count": len(products), "sample_count": sum(len(item["samples"]) for item in products),
        "products": products,
    } if products else None


def landsat_comparison(root):
    report = read_evidence(root, B3_LANDSAT)
    if (report.get("schema"), report.get("status")) != (
        "sdss-banten-gee-b3-landsat-same-scene/1", "VERIFIED_NATIVE_SAME_SCENE"
    ):
        return None
    identity, comparison = report.get("identity", {}), report.get("comparison", {})
    return {
        "status": "VERIFIED_REAL", "scope": report.get("scope"), "evidence": B3_LANDSAT,
        "checked_at": report.get("verified_at"), "scene": identity.get("producer_product_id"),
        "observed_at": identity.get("observed_at"), "native_pixels": comparison.get("sample_native_pixels"),
        "common_clear_pixels": comparison.get("common_clear_native_pixels"),
        "clear_mask_disagreements": comparison.get("clear_mask_disagreements"),
        "qa_pixel_match": comparison.get("qa_equality", {}).get("QA_PIXEL", {}).get("equal_dn"),
        "qa_radsat_match": comparison.get("qa_equality", {}).get("QA_RADSAT", {}).get("equal_dn"),
        "bands_compared": sorted(comparison.get("reflectance", {})),
        "metadata_limitation": report.get("usgs_mtl", {}).get("status"),
        "independent_accuracy": None,
    }


def reference_review(root):
    report = read_evidence(root, B5)
    if report.get("schema") != "sdss-banten-gee-b5-reference-audit/1":
        return None
    worldcover = report.get("worldcover_2021_vs_esri_2021", {})
    crosswalk = worldcover.get("crosswalk", {})
    mapbiomas = report.get("mapbiomas_4_1", {})
    spatial = mapbiomas.get("2024_spatial_readback", {})
    return {
        "status": "PARTIAL", "scope": report.get("scope"), "evidence": B5,
        "checked_at": report.get("verified_at"), "independent_accuracy": None,
        "worldcover_2021": {"year": worldcover.get("year"), "resolution_m": worldcover.get("grid_resolution_m"),
                            "weak_agreement_pct": crosswalk.get("overall_map_agreement_pct"),
                            "mapped_ha": crosswalk.get("semantically_mapped_ha"),
                            "common_thematic_ha": worldcover.get("common_thematic_ha")},
        "mapbiomas_2024": {"status": spatial.get("status"), "native_pixels": spatial.get("native_source_pixels"),
                          "common_thematic_ha": spatial.get("area_ha", {}).get("common_thematic"),
                          "missing_native_years": mapbiomas.get("priority_years_missing_held_native_raster", [])},
        "dynamic_world_status": report.get("dynamic_world", {}).get("status"),
        "klhk_status": report.get("klhk", {}).get("status"),
    }


def acceptance(native_qc=None, landsat=None, reference=None, sentinel=None):
    def row(code, entry):
        title, status, detail, evidence = entry
        return {"id": code, "title": title, "status": status, "detail": detail, "evidence": [evidence]}

    stages = [row(stage, entry) for stage, *entry in STAGES]
    checks = [row(f"GEE-{number:02d}", entry) for number, entry in enumerate(CHECKS, 1)]
    if native_qc:
        count, samples = native_qc["product_count"], native_qc["sample_count"]
        stages[2].update(detail=f"보유 원천 {count}개 제품, {samples}개 소형 표본의 QC를 재검사했다. "
                                "표본 범위와 전역 등록을 구분한다.", evidence=[NATIVE_QC, UNIFIED])
        stages[6].update(detail="CHIRPS·ERA5-Land·CMIP6 일별 표본, 지형 및 JRC 원천창 검증을 확인했다. "
                                "지역 시계열·독립 관측·앙상블은 별도다.", evidence=[NATIVE_QC, CLIMATE])
        native_checks = {
            14: "L2SP 두 장면의 온도와 불확실성 원천 QC를 재검사했다. 별도 동일시점 검산은 대기한다.",
            15: "IW VV/VH 두 장면의 궤도·입사각·dB/선형 값을 확인했다. 침수 해석은 독립 검증이 필요하다.",
            16: "SRTM·GLO-30의 정상값과 명세상 수직 기준을 확인했다. DEMNAS와 지상 기준은 별도다.",
            22: "CHIRPS·ERA5-Land·CMIP6의 원천 격자와 일 단위를 검산했다. 장기 집계·앙상블은 별도다.",
        }
        for number, detail in native_checks.items():
            checks[number - 1].update(detail=detail, evidence=[NATIVE_QC])
    if landsat:
        stages[3].update(detail="Sentinel-2와 Landsat의 GEE·STAC 동일 장면 표본을 검증했다. "
                                "기술 대조이며 독립 정확도와 구분한다.", evidence=[B3, B3_LANDSAT],
                         status="VERIFIED_REAL" if (sentinel or {}).get("evidence_level") == "VERIFIED_REAL"
                         else "PARTIAL")
        checks[12].update(status="VERIFIED_REAL",
                          detail="동일 장면 Landsat SR 6밴드와 QA_PIXEL·QA_RADSAT 원천 격자를 대조했다. "
                                 "공통 100m 격자와 제공자 메타데이터 제한을 함께 기록했다.", evidence=[B3_LANDSAT])
    if reference:
        stages[5].update(detail="같은 반텐 격자의 Esri·WorldCover 2021 교차분류와 MapBiomas 4.1 2024를 확인했다. "
                                "KLHK·Dynamic World 연차 원본과 나머지 MapBiomas 연차의 검수가 필요하다.",
                         evidence=[B5])
        checks[18].update(evidence=[B5])
        checks[19].update(detail="Esri·WorldCover 2021의 30m 격자 약한 참조 일치도와 동년 범위를 기록했다. "
                                 "KLHK 원본과 독립 검증자료는 별도다.", evidence=[B5])
    return stages, checks


def workspace_view(root, tx):
    catalog = catalog_snapshot(tx)
    datasets = [
        {"id": row["id"], "title": row["name"], "product_id": row["product_id"],
         "provider_id": row["provider_institution_id"], "quality_status": row["quality_status"],
         "access": row["access_class"], "version": row["version"], "sha256": row["sha256"],
         "receipt_id": row["receipt_id"], "source_id": row["source_id"],
         "publication_state": row["publication_state"], "model_input_status": row["model_input_status"]}
        for row in catalog["items"]
        if row["acquisition_platform"] == "Google Earth Engine" and "Banten" in row["provinces"]
    ]
    native_qc = native_qc_view(root)
    landsat, reference = landsat_comparison(root), reference_review(root)
    sentinel = comparison_report(tx)
    stages, checks = acceptance(native_qc, landsat, reference, sentinel)
    return {
        "schema": "sdss-gee-workspace/1", "region": REGION, "sources": source_registry(root),
        "recipes": [recipe_descriptor()], "boundary": boundary_view(root), "workload": workload_review(root),
        "datasets": datasets, "summary": catalog["summary"], "stages": stages, "checks": checks,
        "results": {"b3": sentinel, "b3_landsat": landsat, "b5": reference, "native_qc": native_qc,
                    "b4": [report for year in YEARS if (report := latest_report(tx, year)) is not None]},
    }


def search_preview(root, key, start, end, limit):
    time_window(start, end)
    base = {
        "source_id": key, "region": REGION, "start": start.isoformat(), "end": end.isoformat(),
        "scope": SCOPE, "candidates": [], "excluded": [], "truncated": False, "sample_bbox": None,
        "plan_id": None, "execution_started": False, "status": "BLOCKED",
    }
    try:
        polygon, boundary = Collection(root).polygon(REGION)
        rows, truncated, observed = profile_discovery(key, polygon, REGION, start, end, limit, source_info(key))
    except CollectionBlocked as error:
        code = str(error) if STATUS_CODE.fullmatch(str(error)) else "EARTH_ENGINE_METADATA_SEARCH_FAILED"
        return base | {"blocker": code}
    except (OSError, ValueError, KeyError, TypeError):
        return base | {"blocker": "EARTH_ENGINE_METADATA_SEARCH_FAILED"}

    asset = PROFILES[key].asset

    def candidate_id(row):
        key = row.get("id")
        return isinstance(key, str) and (key == asset or key.startswith(asset + "/"))

    allowed = [row for row in rows[:limit] if candidate_id(row)]
    candidates = [
        {"id": row["id"], "observed_at": row.get("acquired"), "version": row.get("updated_at"),
         "cloud_cover": None, "transfer_byte_cap": row.get("transfer_byte_cap")}
        for row in allowed
    ]
    excluded = [{"id": row["id"], "reason": row["reason"]} for row in observed.get("excluded", [])[:12]
                if candidate_id(row) and STATUS_CODE.fullmatch(row.get("reason") or "")]
    code = observed.get("blocker")
    if code and not STATUS_CODE.fullmatch(code):
        code = "EARTH_ENGINE_METADATA_SEARCH_FAILED"
    if not code and not candidates:
        code = "EARTH_ENGINE_SAMPLE_NO_ELIGIBLE_ASSET"
    bbox = observed.get("sample_bbox")
    fingerprint = {"source": key, "boundary_sha256": boundary, "region": REGION,
                   "start": base["start"], "end": base["end"], "bbox": bbox, "selected": allowed}
    return base | {
        "status": "BLOCKED" if code else "PLAN_READY", "blocker": code, "boundary_sha256": boundary,
        "candidates": candidates, "excluded": excluded, "truncated": truncated, "sample_bbox": bbox,
        "plan_id": canonical_digest(fingerprint) if not code else None,
    }
