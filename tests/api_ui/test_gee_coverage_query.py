from contextlib import contextmanager
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.api import gee_coverage_query, operation_lineage

ENDPOINT = "/api/v1/datahub/gee/coverage/query"


def test_three_languages_use_same_registered_result_and_reject_out_of_scope(monkeypatch):
    document = {
        "year": 2022, "result_id": "registered-audit", "recipe": "registered-recipe",
        "aoi_cells": 935591, "before": {"valid_cells": 559705}, "after": {"valid_cells": 568457},
        "boundary_sha256": "a" * 64, "independent_accuracy": None,
    }
    queried = []

    @contextmanager
    def transaction(owner):
        yield SimpleNamespace(institution=owner)

    def latest_report(tx, year):
        queried.append((tx.institution, year))
        return document

    monkeypatch.setenv("SDSS_STORAGE_READ_TOKEN", "fixture-read-token")
    monkeypatch.setenv("SDSS_STORAGE_DSN", "fixture-dsn")
    monkeypatch.setenv("SDSS_STORAGE_INSTITUTION", "fixture-institution")
    monkeypatch.setattr(operation_lineage, "check_local", lambda request: None)
    monkeypatch.setattr(operation_lineage, "LineageStore", lambda dsn: SimpleNamespace(transaction=transaction))
    monkeypatch.setattr(gee_coverage_query, "latest_report", latest_report)
    app = FastAPI()
    gee_coverage_query.mount_gee_coverage_query(app)
    headers = {"Authorization": "Bearer fixture-read-token"}
    samples = {
        "ko": "반텐 2022년 유효 피복률과 공백",
        "id": "Cakupan valid Sentinel-2 Banten 2022",
        "en": "Banten 2022 Sentinel-2 coverage",
    }
    with TestClient(app) as web:
        assert web.post(ENDPOINT, json={"locale": "ko", "question": samples["ko"]}).status_code == 403
        for locale, question in samples.items():
            response = web.post(ENDPOINT, headers=headers, json={"locale": locale, "question": question})
            assert response.status_code == 200
            assert response.headers["vary"] == "Authorization"
            assert response.json()["locale"] == locale and response.json()["result"] == document
            assert "59.82% → 60.76%" in response.json()["summary"]
        for question in ("Banten 2022 and 2023 coverage", "Banten 2022 Landsat coverage", "Banten 2022 accuracy"):
            assert web.post(ENDPOINT, headers=headers, json={"locale": "en", "question": question}).status_code == 422
    assert queried == [("fixture-institution", 2022)] * 3
