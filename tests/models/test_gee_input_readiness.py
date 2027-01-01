from datetime import date

import pytest

from services.api.lcluc_boundaries import SNAPSHOT_SHA256
from services.models.gee_input_readiness import MODEL_REQUIREMENTS, SPECIALTIES, input_readiness


def catalog_row(key, product=None, **metadata):
    return {
        "id": key, "product_id": product, "sha256": "b" * 64, "asset_count": 1,
        "registered_at": "2027-01-01T00:00:00Z", "version": "test-v1", "access_class": "PRIVATE",
        "provinces": ["Banten"], "quality_status": "PASS", "crs": "EPSG:6933",
        "start_date": "2022-01-01", "end_date": "2022-12-31", **metadata,
    }


def feature(key, kind, default_unit, **overrides):
    return catalog_row(key, model_feature={
        "semantic_type": kind, "record_approval": "APPROVED_FOR_ANALYSIS", "evidence_level": "VERIFIED_REAL",
        "recipe_id": "test", "recipe_version": "v1", "recipe_sha256": "a" * 64,
        "artifact_sha256": "c" * 64, "source_dataset_id": "source", "source_dataset_sha256": "b" * 64,
        "spatial_scope": "PROVINCE", "boundary_sha256": SNAPSHOT_SHA256, "spatial_coverage_ratio": .99,
        "valid_pixel_ratio": .85, "representation": "RASTER", "native_resolution_m": 30, "unit": default_unit,
        "time_kind": "observed", "period_coverage_complete": True, **overrides,
    })


def evaluate(model_id, rows, year=2022):
    return input_readiness(model_id, rows, start=date(year, 1, 1), end=date(year, 12, 31))


def test_canonical_models_policy_specialties_and_empty():
    assert set(MODEL_REQUIREMENTS) == {"lcluc", "climate", "carbon", "biodiversity", "coastal", "flood"}
    assert len(SPECIALTIES) == 10
    for model_id in MODEL_REQUIREMENTS:
        result = input_readiness(model_id, [])
        assert result["status"] == "BLOCKED"
        assert result["required_met"] == 0 < result["required_total"]
        assert not result["execution_started"] and not result["deployment"]["allowed"]
        assert all(row["status"] == "MISSING" for row in result["requirements"])
        assert all(not row["execution_allowed"] for row in result["specialties"])


def test_gap_and_native_samples_do_not_pass_even_with_technical_qc():
    sample_state = "GEE_PRIVATE_NATIVE_SAMPLE_ONLY"
    rows = [
        catalog_row("optical-raw", "gee-sentinel-2-l2a", model_input_status=sample_state),
        catalog_row("ls-gap", "gee-landsat-8-sr", model_input_status="GAP_COMPOSITE_INPUT_READY",
                    gap_eligible_pixels=349, gap_grid_m=100),
        catalog_row("chirps-raw", "gee-chirps", model_input_status=sample_state),
        catalog_row("sst-raw", "gee-modis-lst", model_input_status=sample_state),
        catalog_row("sar-raw", "gee-sentinel-1-grd", model_input_status=sample_state),
        catalog_row("dem-raw", "gee-glo30", model_input_status=sample_state),
        catalog_row("water-raw", "gee-jrc-surface-water", model_input_status=sample_state),
        catalog_row("burn-raw", "gee-modis-burned-area", model_input_status=sample_state),
        catalog_row("projection-raw", "gee-cmip6-ssp245", model_input_status=sample_state),
    ]
    for model_id in MODEL_REQUIREMENTS:
        result = evaluate(model_id, rows)
        assert result["status"] == "BLOCKED" and result["required_met"] == 0
        blocks = [row for row in result["requirements"] if row["status"] == "BLOCKED"]
        assert blocks and all("SAMPLE_OR_GAP_SUPPORT_ONLY" in row["blockers"] for row in blocks)
    coastal = evaluate("coastal", rows)
    assert next(item for item in coastal["requirements"] if item["id"] == "ground-displacement")["status"] == "MISSING"


def test_validated_inputs_can_pass_without_authorizing_deployment():
    rows = [
        catalog_row("source"),
        catalog_row("survey-source", sha256="f" * 64),
        feature("composite", "surface-reflectance-composite", "reflectance"),
        feature("labels", "training-land-cover-label", "class-code"),
        feature("survey", "independent-land-cover-reference", "class-code", independent_reference=True,
                reference_kind="independent_ground_truth", artifact_sha256="d" * 64,
                source_dataset_id="survey-source", source_dataset_sha256="f" * 64),
    ]
    result = evaluate("lcluc", rows)
    assert result["status"] == "READY" and result["required_met"] == result["required_total"] == 3
    assert result["signature"]["id"] == "lcluc_segmentation"
    assert result["independent_validation"] == {"reference_ready": True, "accuracy": None}
    assert result["deployment"]["allowed"] is result["execution_started"] is False


def test_independent_reference_cannot_reuse_training_label_origin_or_asset():
    rows = [
        catalog_row("source"),
        catalog_row("duplicate-label-origin"),
        feature("labels", "training-land-cover-label", "class-code"),
        feature("survey", "independent-land-cover-reference", "class-code", independent_reference=True,
                reference_kind="independent_ground_truth", artifact_sha256="d" * 64,
                source_dataset_id="duplicate-label-origin"),
    ]
    result = evaluate("lcluc", rows)
    independent = next(row for row in result["requirements"] if row["independent"])
    assert "INDEPENDENT_REFERENCE_OVERLAPS_TRAINING_SOURCE" in independent["blockers"]
    assert result["independent_validation"]["reference_ready"] is False


@pytest.mark.parametrize(("mutation", "blocker"), [
    ({"boundary_sha256": "f" * 64}, "PROVINCE_COVERAGE_EVIDENCE_REQUIRED"),
    ({"spatial_coverage_ratio": .94}, "PROVINCE_COVERAGE_EVIDENCE_REQUIRED"),
    ({"valid_pixel_ratio": .79}, "PROVINCE_COVERAGE_EVIDENCE_REQUIRED"),
    ({"physical_coverage_ratio": 1, "spatial_coverage_ratio": None}, "PROVINCE_COVERAGE_EVIDENCE_REQUIRED"),
    ({"record_approval": "PENDING_REVIEW"}, "ANALYSIS_RIGHTS_REQUIRED"),
    ({"evidence_level": "TESTED_SYNTHETIC"}, "REAL_FEATURE_QC_REQUIRED"),
    ({"native_resolution_m": None}, "NATIVE_GRID_REQUIRED"),
    ({"period_coverage_complete": False}, "REQUESTED_PERIOD_NOT_COVERED"),
    ({"time_kind": "projected"}, "TIME_KIND_MISMATCH"),
    ({"unit": "DN"}, "EXPECTED_INPUT_UNIT_REQUIRED"),
    ({"recipe_sha256": None}, "VERSIONED_FEATURE_PINS_REQUIRED"),
    ({"source_dataset_sha256": "e" * 64}, "AUTHORIZED_SOURCE_LINEAGE_REQUIRED"),
])
def test_reflectance_missing_evidence_blocks_candidate(mutation, blocker):
    row = feature("optical", "surface-reflectance-composite", "reflectance", **mutation)
    result = evaluate("lcluc", [catalog_row("source"), row])
    optical = result["requirements"][0]
    assert optical["status"] == "BLOCKED" and blocker in optical["blockers"]


def test_cross_year_weak_reference_and_missing_catalog_source_stay_blocked():
    weak = feature("optical", "independent-land-cover-reference", "class-code", independent_reference=True,
                   reference_kind="weak_reference")
    old_optic = feature("previous-year", "surface-reflectance-composite", "reflectance")
    result = evaluate("lcluc", [weak, old_optic, catalog_row("foreign", "gee-sentinel-2-l2a", provinces=["West Java"])],
                      year=2023)
    optical = result["requirements"][0]
    independent = next(row for row in result["requirements"] if row["independent"])
    assert optical["dataset_ids"] == ["previous-year"] and "REQUESTED_PERIOD_NOT_COVERED" in optical["blockers"]
    assert "AUTHORIZED_SOURCE_LINEAGE_REQUIRED" in optical["blockers"]
    assert "INDEPENDENT_REFERENCE_REQUIRED" in independent["blockers"]
    assert result["independent_validation"]["reference_ready"] is False


def test_projected_rain_cannot_replace_observed_rain():
    source = catalog_row("source")
    row = feature("future-rain", "observed-precipitation", "mm/day", time_kind="projected")
    result = evaluate("climate", [source, row])
    assert result["requirements"][0]["status"] == "BLOCKED"
    assert "TIME_KIND_MISMATCH" in result["requirements"][0]["blockers"]


def test_missing_registry_binding_cannot_be_replaced_by_planning_row():
    row = feature("candidate", "surface-reflectance-composite", "reflectance")
    row.pop("registered_at")
    result = evaluate("lcluc", [catalog_row("source"), row])
    assert result["requirements"][0]["status"] == "MISSING"


def test_unknown_scope_model_and_reversed_period():
    with pytest.raises(ValueError, match="UNKNOWN_TOOLBOX_MODEL"):
        input_readiness("wildfire-risk", [])
    with pytest.raises(ValueError, match="UNSUPPORTED_READINESS_REGION"):
        input_readiness("lcluc", [], region="other")
    with pytest.raises(ValueError, match="INVALID_ASSESSMENT_PERIOD"):
        input_readiness("lcluc", [], start=date(2022, 1, 1))
    with pytest.raises(ValueError, match="INVALID_ASSESSMENT_PERIOD"):
        input_readiness("lcluc", [], start=date(2023, 1, 1), end=date(2022, 1, 1))
