from contextlib import contextmanager

from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.api import banten_gap_review as api
from services.datahub import banten_gap_review as review


def test_private_annual_report_and_checked_artifact(monkeypatch):
    result_id = "gee-gap-result-" + "a" * 64
    app = FastAPI()
    api.mount_banten_gap_review(app)
    monkeypatch.setenv("SDSS_STORAGE_DSN", "fake")
    monkeypatch.setenv("SDSS_STORAGE_INSTITUTION", "banten-test")
    monkeypatch.setenv("SDSS_STORAGE_READ_TOKEN", "test-auth-token")

    class Store:
        @contextmanager
        def transaction(self, institution):
            assert institution == "banten-test"
            yield self

        def get_node(self, kind, key):
            if (kind, key) == ("result", result_id):
                return {"document": {"schema": review.SCHEMA, "year": 2022}}

        def get_asset(self, kind, key, artifact):
            assert (kind, key) == ("result", result_id)
            return {"byte_count": 5, "sha256": "b" * 64} if artifact == "before" else None

    from services.api import operation_lineage

    monkeypatch.setattr(operation_lineage, "LineageStore", lambda _: Store())
    monkeypatch.setattr(api, "latest_report", lambda _tx, year: {"year": year, "result_id": result_id}
                        if year == 2022 else None)
    monkeypatch.setattr(api.ObjectStore, "from_env", lambda: object())
    monkeypatch.setattr(api, "_raster_bytes", lambda _store, _owner, _pin: b"image")
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 45000))
    root = "/api/v1/datahub/gee/banten/sentinel-2"
    auth = {"Authorization": "Bearer test-auth-token"}
    assert client.get(root + "/coverage/2022").status_code == 403
    assert client.get(root + "/coverage/2024", headers=auth).status_code == 422
    assert client.get(root + "/coverage/2021", headers=auth).status_code == 404
    report = client.get(root + "/coverage/2022", headers=auth)
    assert report.json()["result_id"] == result_id
    assert report.headers["cache-control"] == "private, no-store"
    assert client.get(f"{root}/audits/{result_id}/artifacts/before").status_code == 403
    image = client.get(f"{root}/audits/{result_id}/artifacts/before", headers=auth)
    assert image.headers["x-content-sha256"] == "b" * 64 and image.content == b"image"
    assert client.get(f"{root}/audits/{result_id}/artifacts/after", headers=auth).status_code == 404


def test_transition_classes_keep_nodata_and_qa_denominators_distinct():
    import pytest

    numpy = pytest.importorskip("numpy")
    codes = numpy.array([[0, 1, 2, 3, 4, 5, 6]], dtype="uint8")
    before, after = review._states(codes)
    assert review._counts(codes != 0, *before) == {
        "physical_cells": 3, "valid_cells": 1, "gap_cells": 5, "qa_gap_cells": 2, "no_physical_cells": 3
    }
    assert review._counts(codes != 0, *after) == {
        "physical_cells": 5, "valid_cells": 3, "gap_cells": 3, "qa_gap_cells": 2, "no_physical_cells": 1
    }
