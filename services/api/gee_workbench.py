"""Manual GEE processing plans and institution-owned model input evidence."""

from datetime import date
from typing import Annotated, Literal

from fastapi import HTTPException, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from services.datahub.collection_sources import canonical_digest
from services.datahub.gee_workflow import (
    ProcessorBlocked,
    processor_plan,
    read_result,
    recipe_descriptor,
)
from services.storage.dataset_catalog import catalog_snapshot

from .banten_gap_review import mount_banten_gap_review
from .operation_lineage import _connection_errors, _principal
from .results import check_local
from .thematic_workbench import mount_thematic_workbench

DATASET_KEY = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,159}$")]
RESULT_KEY = Annotated[str, Path(pattern=r"^gee-result-[a-f0-9]{64}$")]
OPTICAL_KEY = Annotated[str, StringConstraints(pattern=r"^datahub-[a-f0-9]{64}$")]


class ProcessingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: OPTICAL_KEY
    resolution_m: Literal[30, 100] = 30


class InputFreezeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_ids: list[DATASET_KEY] = Field(min_length=1, max_length=48)
    start: date
    end: date
    region: str = Field(default="banten", max_length=30)


def private(data):
    return JSONResponse(data, headers={"Cache-Control": "private, no-store", "Vary": "Authorization"})


def evaluate(model_id, rows, region, start, end):
    from services.models.gee_input_readiness import input_readiness

    try:
        return input_readiness(model_id, rows, region=region, start=start, end=end)
    except ValueError:
        raise HTTPException(422, detail="MODEL_REGION_OR_PERIOD_UNSUPPORTED") from None


def mount_gee_workbench(app):
    mount_banten_gap_review(app)
    mount_thematic_workbench(app)

    @app.get("/api/v1/datahub/gee/recipes")
    def recipes(request: Request):
        check_local(request)
        return {"recipes": [recipe_descriptor()], "execution": "MANUAL_AUTHORIZATION_REQUIRED"}

    @app.post("/api/v1/datahub/gee/processor/plans")
    def preview_processor(body: ProcessingRequest, request: Request):
        store, owner = _principal(request)
        try:
            with store.transaction(owner) as tx:
                plan = processor_plan(tx, body.dataset_id, body.resolution_m)
        except ProcessorBlocked as error:
            code = str(error)
            raise HTTPException(404 if code.endswith("NOT_FOUND") else 409, detail=code) from None
        except _connection_errors():
            raise HTTPException(503, detail="PROCESSOR_STORAGE_UNAVAILABLE") from None
        return private(plan | {"result_id": "gee-result-" + plan["plan_id"]})

    @app.get("/api/v1/datahub/gee/processor/results/{result_id}")
    def processor_result(result_id: RESULT_KEY, request: Request):
        store, owner = _principal(request)
        try:
            with store.transaction(owner) as tx:
                data = read_result(tx, result_id)
        except ProcessorBlocked:
            raise HTTPException(404, detail="PROCESSOR_RESULT_NOT_FOUND") from None
        except _connection_errors():
            raise HTTPException(503, detail="PROCESSOR_STORAGE_UNAVAILABLE") from None
        return private(data)

    @app.get("/api/v1/toolbox/models/{model_id}/input-readiness")
    def model_readiness(model_id: str, request: Request, region: str = "banten",
                        start: date | None = None, end: date | None = None):
        store, owner = _principal(request)
        try:
            with store.transaction(owner) as tx:
                rows = catalog_snapshot(tx)["items"]
        except _connection_errors():
            raise HTTPException(503, detail="TOOLBOX_REGISTRY_UNAVAILABLE") from None
        return private(evaluate(model_id, rows, region, start, end))

    @app.post("/api/v1/toolbox/models/{model_id}/input-plan")
    def model_input_plan(model_id: str, body: InputFreezeRequest, request: Request):
        store, owner = _principal(request)
        targets = set(body.dataset_ids)
        try:
            with store.transaction(owner) as tx:
                rows = [row for row in catalog_snapshot(tx)["items"] if row["id"] in targets]
        except _connection_errors():
            raise HTTPException(503, detail="TOOLBOX_REGISTRY_UNAVAILABLE") from None
        if len(rows) != len(targets):
            raise HTTPException(404, detail="TOOLBOX_INPUT_DATASET_NOT_FOUND")
        status = evaluate(model_id, rows, body.region, body.start, body.end)
        if not status["required_total"] or status["required_met"] != status["required_total"]:
            return private(status | {"input_plan_id": None, "execution_started": False})
        core = {
            "schema": "sdss-toolbox-input-plan/1", "model_id": model_id, "region": body.region,
            "start": body.start.isoformat(), "end": body.end.isoformat(),
            "datasets": sorted([row["id"], row["sha256"]] for row in rows),
            "requirement_refs": status["requirements"], "training_authorization": "REQUIRED",
        }
        return private(core | {"input_plan_id": canonical_digest(core | {"institution": owner}),
                               "execution_started": False})
