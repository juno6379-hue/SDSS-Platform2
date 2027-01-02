import json
import runpy
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.api.mlops_lifecycle import KNOWN_ROLES, mount_mlops_lifecycle

FIXTURE = runpy.run_path(str(Path(__file__).with_name("lifecycle_fixture.py")))
TOKENS = {role: (role + "-") * 12 for role in KNOWN_ROLES}
API = "/api/mlops"


def client(root):
    app = FastAPI()
    mount_mlops_lifecycle(app, SimpleNamespace(root=root))
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 31415))


def configure(monkeypatch, environment="development"):
    monkeypatch.setenv("SDSS_MLOPS_LIFECYCLE_STORE", "sqlite")
    monkeypatch.setenv("SDSS_MLOPS_LIFECYCLE_ENV", environment)
    monkeypatch.setenv("SDSS_STORAGE_INSTITUTION", "")
    for role, secret in TOKENS.items():
        monkeypatch.setenv(f"SDSS_MLOPS_{role.upper()}_TOKEN", secret)
        monkeypatch.setenv(f"SDSS_MLOPS_{role.upper()}_AUTHORITY", role)


def auth(role):
    return {"Authorization": "Bearer " + TOKENS[role]}


def change(http, candidate, action, revision, role, *, evidence=None, request_id=None, **other):
    return http.post(
        API + "/candidates/" + candidate + "/transitions",
        headers=auth(role),
        json={
            "action": action,
            "request_id": request_id or action + str(revision),
            "reason": "fixture policy check",
            "expected_revision": revision,
            "evidence": evidence,
            **other,
        },
    )


def test_pinned_registration_technical_evaluation_and_unapproved_candidate_survive_reopen(
    tmp_path, monkeypatch
):
    configure(monkeypatch)
    put = FIXTURE["writer"](tmp_path)
    assets = FIXTURE["candidate_assets"](put, "raster-test", "v1", 1, evidence_kind="real")
    with client(tmp_path) as http:
        assert (
            http.post(API + "/candidates", json={"manifest": assets["manifest"]}).status_code == 403
        )
        reply = http.post(
            API + "/candidates", json={"manifest": assets["manifest"]}, headers=auth("registrar")
        )
        assert reply.status_code == 201, reply.text
        candidate = reply.json()["candidate"]
        key = candidate["id"]
        assert candidate["region_scope"] == ["west-java"] and candidate["revision"] == 1
        assert candidate["blockers"] == ["INDEPENDENT_SCIENTIFIC_EVALUATION_REQUIRED"]
        assert change(http, key, "start_evaluation", 1, "evaluator").status_code == 200
        assert change(http, key, "validate", 2, "evaluator").status_code == 409
        a = FIXTURE["evaluation"](put, key, assets, "A", evidence_kind="real")
        wrong_year = json.loads((tmp_path / a["path"]).read_bytes())
        wrong_year["year"] = 2021
        drift = put("wrong-year.json", wrong_year)
        assert change(http, key, "record_evaluation", 2, "evaluator", evidence=drift).json() == {
            "detail": "ML_EVALUATION_YEAR_MISMATCH"
        }
        recorded = change(http, key, "record_evaluation", 2, "evaluator", evidence=a)
        assert recorded.status_code == 200
        assert (
            change(http, key, "record_evaluation", 2, "evaluator", evidence=a).json()
            == recorded.json()
        )
        assert (
            change(
                http, key, "start_evaluation", 2, "evaluator", request_id="record_evaluation2"
            ).json()["detail"]
            == "ML_IDEMPOTENCY_REQUEST_CONFLICT"
        )
        assert (
            change(http, key, "validate", 2, "evaluator").json()["detail"]
            == "ML_CANDIDATE_REVISION_CONFLICT"
        )
        assert change(http, key, "validate", 3, "evaluator").status_code == 200
        assert (
            change(http, key, "scientific_approve", 4, "scientific").json()["detail"]
            == "ML_INDEPENDENT_EVALUATION_REQUIRED"
        )
        assert change(http, key, "activate", 4, "operator").status_code == 409
        durable = http.get(API + "/candidates/" + key).json()
        assert durable["candidate"]["evaluations"][0]["reference_kind"] == "weak_reference"
    with client(tmp_path) as reopened:
        assert reopened.get(API + "/candidates/" + key).json() == durable
        assert reopened.get(API + "/lifecycle?region=banten").json()["counts"]["candidates"] == 0
        assert reopened.get(API + "/lifecycle?region=west-java").json()["counts"]["validated"] == 1
        assert reopened.get(API + "/lifecycle?environment=synthetic").json()["candidates"] == []


def test_synthetic_and_real_stores_are_separated_and_pins_required(tmp_path, monkeypatch):
    configure(monkeypatch)
    put = FIXTURE["writer"](tmp_path)
    assets = FIXTURE["candidate_assets"](put, "raster-test", "v1", 1)
    with client(tmp_path) as http:
        reply = http.post(
            API + "/candidates", json={"manifest": assets["manifest"]}, headers=auth("registrar")
        )
        assert reply.json()["detail"] == "ML_EVIDENCE_ENVIRONMENT_MISMATCH"
    configure(monkeypatch, "synthetic")
    monkeypatch.delenv("SDSS_MLOPS_SYNTHETIC_ENABLED", raising=False)
    with client(tmp_path) as http:
        assert http.get(API + "/lifecycle").status_code == 503
    monkeypatch.setenv("SDSS_MLOPS_SYNTHETIC_ENABLED", "1")
    with client(tmp_path) as http:
        (tmp_path / assets["artifact"]["path"]).write_bytes(b"altered")
        reply = http.post(
            API + "/candidates", json={"manifest": assets["manifest"]}, headers=auth("registrar")
        )
        assert reply.status_code == 409
        assert reply.json()["detail"] == "MODEL_EVIDENCE_SIZE_DRIFT"
    assert (tmp_path / "data/curated/models/development-lifecycle.sqlite3").is_file()
    assert (tmp_path / "data/curated/models/synthetic-lifecycle.sqlite3").is_file()
