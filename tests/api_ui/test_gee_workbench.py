from contextlib import contextmanager
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from services.api import gee_workbench
from services.datahub.gee_workflow import processor_plan

SOURCE = "datahub-" + "a" * 64
SHA = "b" * 64
ROLES = {"standard-quality", "standard-recoverable-gap-100m", "standard-optic-gap-quality", "raw-1", "raw-2"}


class FakeTransaction:
    institution = "fixture"

    def __init__(self):
        self.document = {
            "schema": "sdss-datahub-dataset/1", "region": "banten", "access": "PRIVATE",
            "source": {"id": "gee-sentinel-2-l2a", "protocol": "Earth Engine", "provider_version": "revision-1"},
            "qc": {"technical_profile": "earth-engine-optical-gap-priority/1", "status": "PASS",
                   "source_masks_verified": True, "eligible_recovery_pixels": 3, "acquired": "2022-07-03T03:19:48Z",
                   "acquired_end": "2022-07-03T03:19:48Z", "crs": "EPSG:32748"},
            "boundary_sha256": SHA,
            "assets": {name: {"sha256": SHA, "bytes": 12, "path": "private-test-path"} for name in ROLES},
        }

    def get_node(self, kind, key):
        if kind != "dataset" or key != SOURCE:
            return None
        return {"sha256": SHA, "document": self.document,
                "coverage": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}}

    @staticmethod
    def get_asset(kind, key, purpose):
        assert kind == "dataset" and key == SOURCE
        return {"sha256": SHA, "byte_count": 12} if purpose in ROLES else None


def client(monkeypatch, tx):
    @contextmanager
    def transaction(institution):
        assert institution == tx.institution
        yield tx

    def principal(request):
        if request.headers.get("Authorization") != "Bearer fixture":
            raise HTTPException(403, detail="STORAGE_AUTHORITY_REQUIRED")
        return SimpleNamespace(transaction=transaction), tx.institution

    monkeypatch.setattr(gee_workbench, "_principal", principal)
    app = FastAPI()
    gee_workbench.mount_gee_workbench(app)
    return TestClient(app)


def test_processor_plan_is_private_and_stable_and_does_not_dispatch(monkeypatch):
    tx = FakeTransaction()
    with client(monkeypatch, tx) as web:
        url = "/api/v1/datahub/gee/processor/plans"
        headers = {"Authorization": "Bearer fixture"}
        assert web.post(url, json={"dataset_id": SOURCE}).status_code == 403
        response = web.post(url, headers=headers, json={"dataset_id": SOURCE, "resolution_m": 30})
        assert response.status_code == 200 and response.headers["Cache-Control"] == "private, no-store"
        plan = response.json()
        assert plan["plan_id"] == processor_plan(tx, SOURCE)["plan_id"]
        assert plan["result_id"] == "gee-result-" + plan["plan_id"]
        assert plan["eligible_gap_cells_100m"] == 3 and plan["registered_input_bytes"] == 60
        assert plan["cloud_tasks"] == 0 and plan["execution_started"] is False
        assert "private-test-path" not in response.text
        changed = web.post(url, headers=headers, json={"dataset_id": SOURCE, "resolution_m": 100}).json()
        assert changed["plan_id"] != plan["plan_id"]
        assert web.post(url, headers=headers, json={"dataset_id": SOURCE, "asset": "override"}).status_code == 422
        assert web.get("/api/v1/datahub/gee/processor/results/" + plan["result_id"], headers=headers).status_code == 404
        tx.document["assets"]["standard-optic-gap-quality"]["bytes"] = 200
        assert web.post(url, headers=headers, json={"dataset_id": SOURCE}).status_code == 409


def test_unready_model_and_missing_input_fail_closed(monkeypatch):
    tx = FakeTransaction()
    monkeypatch.setattr(gee_workbench, "catalog_snapshot", lambda tx: {"items": [{"id": SOURCE, "sha256": SHA}]})
    monkeypatch.setattr(gee_workbench, "evaluate",
                        lambda *args: {"required_total": 2, "required_met": 0, "requirements": []})
    with client(monkeypatch, tx) as web:
        headers = {"Authorization": "Bearer fixture"}
        path = "/api/v1/toolbox/models/lcluc/input-plan"
        assert web.get("/api/v1/toolbox/models/lcluc/input-readiness").status_code == 403
        payload = {"start": "2022-01-01", "end": "2022-12-31"}
        denied = web.post(path, headers=headers, json=payload | {"dataset_ids": ["other-institution-item"]})
        assert denied.status_code == 404
        reply = web.post(path, headers=headers, json=payload | {"dataset_ids": [SOURCE]})
        assert reply.status_code == 200
        assert reply.json()["input_plan_id"] is None and reply.json()["execution_started"] is False
