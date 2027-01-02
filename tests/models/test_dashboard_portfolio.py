from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.api.dashboard_portfolio import mount_dashboard_portfolio, pipeline_jobs
from services.api.mlops_lifecycle import mount_mlops_lifecycle


def test_staging_reads_require_institution_authorization(monkeypatch, tmp_path):
    monkeypatch.setenv("SDSS_STORAGE_DSN", "unreachable")
    monkeypatch.setenv("SDSS_STORAGE_INSTITUTION", "institution-one")
    monkeypatch.setenv("SDSS_STORAGE_READ_TOKEN", "test-read-token")
    monkeypatch.setenv("SDSS_MLOPS_LIFECYCLE_STORE", "postgres")
    monkeypatch.setenv("SDSS_MLOPS_LIFECYCLE_ENV", "staging")
    root = SimpleNamespace(root=tmp_path)
    app = FastAPI()
    mount_dashboard_portfolio(app, root)
    mount_mlops_lifecycle(app, root)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 31415)) as client:
        for path in ("/api/v1/dashboard/portfolio", "/api/v1/dashboard/candidates/candidate-one"):
            assert client.get(path).status_code == 403
        assert client.get("/api/mlops/lifecycle", headers={"Authorization": "Bearer wrong-token"}).status_code == 403
    with TestClient(app, base_url="http://127.0.0.1", client=("192.0.2.10", 31415)) as client:
        assert client.get("/api/mlops/lifecycle").status_code == 403


def test_collection_receipt_does_not_imply_mosaic_or_training():
    receipt = {
        "sensor": "landsat", "year": 2025, "batch_sha256": "batch-sha256",
        "collected_at": "2025-10-01T00:00:00Z", "scene_count": 3,
    }
    pipeline = {"region": "west-java", "batches": [receipt]}
    assert [row["stage"] for row in pipeline_jobs(pipeline, [])] == ["collection"]
    receipt.update({"run_id": "intake-id", "windows": [{}], "finished_at": "2025-10-02T00:00:00Z"})
    candidate = {
        "id": "candidate-id", "training_run_id": "train-id", "region_scope": ["west-java"],
        "sensor": "landsat", "year": 2025, "created_at": "2025-10-03T00:00:00Z",
    }
    assert [(row["stage"], row["id"]) for row in pipeline_jobs(pipeline, [candidate])] == [
        ("collection", "batch-sha256"), ("preprocessing", "intake-id"), ("training", "train-id"),
    ]
