import pytest
from pydantic import ValidationError

from services.api.webgis_spatial import SpatialRequest, csv_rows, question_request
from services.spatial.registry import SpatialError, resolve

PIN = "a" * 64


@pytest.fixture
def layers():
    return {
        label: {"id": label, "asset_sha256": PIN, "kind": kind, "year": year}
        for label, kind, year in [
            ("banten", "vector", None), ("esri-2020", "classification", 2020),
            ("esri-2025", "classification", 2025), ("landsat-st", "thermal", 2025),
        ]
    }


def pin(key, sha=PIN):
    return {"id": key, "asset_sha256": sha}


@pytest.mark.parametrize("question", [
    "반텐 Esri 2020~2025 토지피복 변화",
    "Perubahan tutupan lahan Esri Banten 2020 sampai 2025",
    "Esri Banten land cover change from 2020 to 2025",
])
def test_multilingual_plan_keeps_ids_and_pins(layers, question):
    result = question_request(question, layers)
    assert result["status"] == "OPERATOR_CONFIRMATION_REQUIRED"
    assert result["request"]["operation"] == "cross-tab"
    assert result["request"]["a"] == pin("esri-2020")
    assert result["request"]["b"] == pin("esri-2025")


def test_rag_and_protected_overlap_do_not_fall_through(layers):
    assert question_request("What is ATBD?", layers)["status"] == "RAG"
    plan = question_request("반텐 2020~2025년 산림 감소지역 중 보호구역 면적", layers)
    assert plan == {"status": "BLOCKED", "reason": "APPROVED_OVERLAY_LAYER_REQUIRED"}


def test_input_version_type_and_period_fail_closed(layers):
    base = {"operation": "cross-tab", "aoi": pin("banten"), "a": pin("esri-2020"), "b": pin("esri-2025")}
    with pytest.raises(SpatialError, match="LAYER_VERSION_MISMATCH"):
        resolve(layers, {**base, "a": pin("esri-2020", "b" * 64)})
    with pytest.raises(SpatialError, match="WRONG_TYPE"):
        resolve(layers, {**base, "a": pin("landsat-st")})
    with pytest.raises(SpatialError, match="YEARS_MUST_INCREASE"):
        resolve(layers, {**base, "a": base["b"], "b": base["a"]})
    with pytest.raises(ValidationError):
        SpatialRequest.model_validate({**base, "asset_url": "https://example.invalid/"})
    with pytest.raises(ValidationError):
        SpatialRequest.model_validate({**base, "operation": "SELECT *"})


def test_csv_formula_guard_keeps_numeric_types():
    assert csv_rows([{"name": "=test", "value": -1}]).decode("utf-8-sig").splitlines() == [
        "name,value", "'=test,-1",
    ]
