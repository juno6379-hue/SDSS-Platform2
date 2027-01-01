"""Institution-scoped WebGIS plans, durable execution evidence and exports."""

import csv
import logging
import os
import re
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from fastapi import Path as RoutePath
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field

from services.lcluc.question import parse_question
from services.spatial import engine
from services.spatial.registry import (
    OPERATIONS,
    SCENARIOS,
    SpatialError,
    digest,
    published_layers,
    resolve,
)
from services.storage.objects import ObjectStore

from .operation_lineage import _connection_errors, _principal

LOG = logging.getLogger(__name__)
PREFIX = "/api/v1/spatial"
JobID = Annotated[str, RoutePath(pattern=r"^webgis-[a-f0-9]{32}$")]
TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED"}
PRIVATE = {"Cache-Control": "private, no-store", "Vary": "Authorization"}
FORMATS = {"geojson": ("application/geo+json", ".geojson"), "csv": ("text/csv; charset=utf-8", ".csv"),
           "preview": ("image/png", ".png"), "raster": ("image/tiff", ".tif")}
Operation = Literal["intersect", "clip", "union", "difference", "buffer", "dissolve", "spatial-join",
                    "vector-metrics", "raster-clip", "zonal-statistics", "class-area", "cross-tab"]


class LayerPin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{0,31}$")
    asset_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class SpatialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: Operation
    a: LayerPin
    aoi: LayerPin
    b: LayerPin | None = None
    distance_m: int | None = Field(default=None, ge=1, le=5000, strict=True)


class SpatialQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=4, max_length=600)


def question_request(question, layers):
    intent = parse_question(question, allow_overview=True)
    if intent.metric == "document":
        return {"status": "RAG", "reason": "DOCUMENT_SEARCH"}
    if (intent.metric == "overlap" or
            re.search(r"보호구역|protected area|kawasan lindung|kawasan konservasi|\brdtr\b|\brtrw\b",
                      question, re.IGNORECASE)):
        return {"status": "BLOCKED", "reason": "APPROVED_OVERLAY_LAYER_REQUIRED"}
    if intent.issue or intent.region != "banten" or intent.product != "esri":
        return {"status": "BLOCKED", "reason": intent.issue or "BANTEN_ESRI_V003_REQUIRED"}
    if intent.metric == "area" and intent.classes == ("all",):
        operation, size = "class-area", 1
    elif intent.metric == "overview":
        operation, size = "cross-tab", 2
    else:
        return {"status": "BLOCKED", "reason": "USE_EXISTING_GEOLLM_PRODUCT_QUERY"}
    if len(intent.years) != size or any(f"esri-{year}" not in layers for year in intent.years):
        return {"status": "BLOCKED", "reason": "PUBLISHED_YEAR_REQUIRED"}
    if "banten" not in layers:
        return {"status": "BLOCKED", "reason": "APPROVED_AOI_REQUIRED"}
    names = {"a": f"esri-{intent.years[0]}", "aoi": "banten"}
    if size == 2:
        names["b"] = f"esri-{intent.years[1]}"
    payload = {"operation": operation, **{
        key: {"id": name, "asset_sha256": layers[name]["asset_sha256"]} for key, name in names.items()
    }}
    model = SpatialRequest.model_validate(payload)
    return {"status": "OPERATOR_CONFIRMATION_REQUIRED", "request": model.model_dump(),
            "plan": resolve(layers, model.model_dump())}


def now():
    return datetime.now(timezone.utc).isoformat()


def reply(document, status=200):
    return JSONResponse(document, status_code=status, headers=PRIVATE)


def operator(request):
    identity = _principal(request)
    if os.getenv("SDSS_WEBGIS_EXECUTION_ENV") != "staging":
        raise HTTPException(503, detail="WEBGIS_STAGING_EXECUTION_REQUIRED")
    expected = os.getenv("SDSS_WEBGIS_OPERATOR_TOKEN") or os.getenv("SDSS_DATAHUB_OPERATOR_TOKEN")
    if not expected:
        raise HTTPException(503, detail="WEBGIS_OPERATOR_NOT_CONFIGURED")
    submitted = request.headers.get("x-sdss-webgis-operator", "")
    if not compare_digest(submitted.encode(), expected.encode()):
        raise HTTPException(403, detail="WEBGIS_OPERATOR_REQUIRED")
    return identity


def monitor(tx, job_id, lock=False):
    tx.connection.execute("SET LOCAL statement_timeout = '20s'")
    if lock:
        # Serializes writers to the state journal, with a different key from the worker.
        tx.connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                              (f"webgis-state/{tx.institution}/{job_id}",))
    node = tx.get_node("job", job_id)
    if not node or node["document"].get("schema") != "sdss-webgis-job/1":
        raise HTTPException(404, detail="SPATIAL_JOB_NOT_FOUND")
    history = tx.connection.execute(
        """SELECT document FROM sdss_storage.lineage_node WHERE institution=%s AND kind='job'
           AND node_key IN (%s,%s) ORDER BY created_at,node_key""",
        (tx.institution, job_id + ":running", job_id + ":terminal"),
    ).fetchall()
    initial = node["document"]
    events = [{"state": "QUEUED", "at": initial["created_at"]}, *[row["document"] for row in history]]
    return {**initial, "history": events, **events[-1]}


def state_event(tx, job_id, state, **fields):
    event = {"state": state, "at": now(), **fields}
    tx.put_node("job", job_id + (":terminal" if state in TERMINAL else ":running"), digest(event), event)


def csv_rows(rows):
    stream = StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    for row in rows:
        writer.writerow({k: "'" + v if isinstance(v, str) and v.startswith(("=", "-", "+", "@", "\t", "\r"))
                         else v for k, v in row.items()})
    return stream.getvalue().encode("utf-8-sig")


def store_outputs(objects, institution, assets):
    output = {}
    with TemporaryDirectory() as tmp:
        for kind, (suffix, payload) in assets.items():
            path = Path(tmp) / (kind + suffix)
            path.write_bytes(payload)
            sha = sha256(payload).hexdigest()
            objects.put(institution, path, sha, len(payload))
            output[kind] = {"sha256": sha, "byte_count": len(payload)}
    return output


def execute(store, institution, job_id):
    """PostgreSQL owns identity, state, and worker exclusion. Recovery reuses the same ID."""
    try:
        with store.transaction(institution) as run:
            acquired = run.connection.execute(
                "SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0)) AS locked",
                (f"webgis-execute/{institution}/{job_id}",),
            ).fetchone()["locked"]
            if not acquired:
                return
            with store.transaction(institution) as tx:
                record = monitor(tx, job_id, lock=True)
                if record["state"] in TERMINAL:
                    return
                if record["state"] == "QUEUED":
                    state_event(tx, job_id, "RUNNING")
            plan = record["plan"]
            last_check = -float("inf")

            def cancelled():
                nonlocal last_check
                if monotonic() - last_check < 0.8:
                    return False
                last_check = monotonic()
                with store.transaction(institution) as tx:
                    return monitor(tx, job_id)["state"] == "CANCELLED"

            objects = ObjectStore.from_env()
            run.connection.execute("SET LOCAL statement_timeout = '30s'")
            geometries = {}
            for name in ("aoi", "a", "b"):
                layer = plan.get(name)
                if layer and layer["kind"] == "vector":
                    if layer["id"] not in geometries:
                        geometries[layer["id"]] = engine.prepare_polygon(run, engine.geometry(run, objects, layer))
                    geometries[name] = geometries[layer["id"]]
            if plan["a"]["kind"] == "vector":
                outputs, assets = engine.vector(run, plan, geometries)
            else:
                outputs, assets = engine.raster(run, objects, plan, geometries["aoi"], cancelled)
            if cancelled():
                return
            assets["csv"] = (".csv", csv_rows(outputs["rows"]))
            references = store_outputs(objects, institution, assets)
            aoi = engine.preview_geometry(run, geometries["aoi"])
            result = {
                "schema": "sdss-webgis-result/1", "result_id": job_id, "job_id": job_id,
                "trace_id": record["trace_id"], "computed_at": now(), "plan": plan,
                "technical_qc": ("REFERENCE_DISCREPANCY" if outputs["qa"].get("reference_consistency") == "DIFFERS"
                                 else "PASS_BOUNDED_ANALYSIS"),
                "scientific_review": "PENDING_REVIEW",
                "institutional_approval": "NOT_APPROVED", "publication": "PRIVATE_STAGING",
                "uncertainty": "NO_INDEPENDENT_ACCURACY_ESTIMATE",
                "aoi_geometry": engine.feature(aoi, {"id": plan["aoi"]["id"]}),
                **outputs, "exports": references,
            }
            with store.transaction(institution) as tx:
                if monitor(tx, job_id, lock=True)["state"] in TERMINAL:
                    return
                tx.put_node("result", job_id, digest(result), result)
                for kind, asset in references.items():
                    tx.bind_asset("result", job_id, kind, asset["sha256"], asset["byte_count"])
                tx.link("job", job_id, "result", job_id)
                state_event(tx, job_id, "SUCCEEDED", result_id=job_id)
        return
    except SpatialError as error:
        code = str(error)
    except _connection_errors():
        LOG.warning("WebGIS storage or execution failure for %s", job_id)
        code = "SPATIAL_STORAGE_OR_ENGINE_FAILED"
    except Exception:
        LOG.error("Unexpected WebGIS engine failure for %s", job_id)
        code = "SPATIAL_EXECUTION_FAILED"
    try:
        with store.transaction(institution) as tx:
            if monitor(tx, job_id, lock=True)["state"] not in TERMINAL:
                state_event(tx, job_id, "FAILED", error=code)
    except _connection_errors():
        LOG.warning("WebGIS journal unavailable for %s", job_id)


def preview_layer(tx, layer):
    value = engine.prepare_polygon(tx, engine.geometry(tx, ObjectStore.from_env(), layer))
    return engine.feature(engine.preview_geometry(tx, value), {"id": layer["id"], "title": layer["title"]})


class SpatialRoute(APIRoute):
    def get_route_handler(self):
        execute_request = super().get_route_handler()

        async def handler(request):
            try:
                return await execute_request(request)
            except SpatialError as exc:
                return reply({"detail": str(exc)}, 422)
            except _connection_errors():
                return reply({"detail": "SPATIAL_STORAGE_UNAVAILABLE"}, 503)

        return handler


def mount_webgis(app):
    router = APIRouter(route_class=SpatialRoute, tags=["WebGIS"])
    @router.get(PREFIX + "/operations")
    def operations(request: Request):
        _principal(request)
        return reply({"operations": [{"id": key, "group": group, "label": label, "a": first, "b": second}
                                     for key, (group, label, first, second) in OPERATIONS.items()],
                      "models": [{"id": key, "label": label, "status": status, "reason": reason}
                                 for key, label, status, reason in SCENARIOS]})

    @router.get(PREFIX + "/layers")
    def layers(request: Request):
        store, institution = _principal(request)
        with store.transaction(institution) as tx:
            return reply({"layers": list(published_layers(tx).values())})

    @router.get(PREFIX + "/layers/{layer_id}/geometry")
    def layer_geometry(request: Request, layer_id: str):
        store, institution = _principal(request)
        with store.transaction(institution) as tx:
            layer = published_layers(tx).get(layer_id)
            if not layer or layer["kind"] != "vector":
                raise HTTPException(404, detail="SPATIAL_LAYER_GEOMETRY_UNAVAILABLE")
            tx.connection.execute("SET LOCAL statement_timeout = '20s'")
            return reply(preview_layer(tx, layer))

    @router.get(PREFIX + "/layers/{layer_id}/preview")
    def layer_preview(request: Request, layer_id: str):
        store, institution = _principal(request)
        with store.transaction(institution) as tx:
            layer = published_layers(tx).get(layer_id)
            if not layer or not layer["preview"]:
                raise HTTPException(404, detail="SPATIAL_LAYER_PREVIEW_UNAVAILABLE")
            asset = tx.get_asset("dataset", layer["dataset_id"], f"preview-{layer['year']}")
            output = BytesIO()
            ObjectStore.from_env().verify(institution, asset["sha256"], asset["byte_count"], output)
            return Response(output.getvalue(), media_type="image/png", headers=PRIVATE)

    def validated(tx, payload):
        try:
            return resolve(published_layers(tx), payload.model_dump())
        except SpatialError as exc:
            raise HTTPException(422, detail=str(exc)) from None

    @router.post(PREFIX + "/validate")
    def validate(request: Request, payload: SpatialRequest):
        store, institution = _principal(request)
        with store.transaction(institution) as tx:
            return reply({"status": "PINS_VALIDATED", "plan": validated(tx, payload)})

    @router.post(PREFIX + "/geollm/plan")
    def geollm_plan(request: Request, payload: SpatialQuestion):
        store, institution = _principal(request)
        with store.transaction(institution) as tx:
            return reply(question_request(payload.question, published_layers(tx)))

    @router.post(PREFIX + "/jobs", status_code=202)
    def submit(request: Request, payload: SpatialRequest, tasks: BackgroundTasks):
        store, institution = operator(request)
        with store.transaction(institution) as tx:
            tx.connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                                  (f"webgis-queue/{institution}",))
            busy = tx.connection.execute(
                """SELECT count(*) AS n FROM sdss_storage.lineage_node q
                    WHERE q.institution=%s AND q.kind='job' AND q.document->>'schema'='sdss-webgis-job/1'
                    AND NOT EXISTS (SELECT 1 FROM sdss_storage.lineage_node e
                    WHERE e.institution=q.institution AND e.kind=q.kind AND e.node_key=q.node_key||':terminal')""",
                (institution,),
            ).fetchone()["n"]
            if busy >= 3:
                raise HTTPException(429, detail="SPATIAL_JOB_CAPACITY")
            plan = validated(tx, payload)
            job_id = "webgis-" + uuid4().hex
            job = {"schema": "sdss-webgis-job/1", "job_id": job_id, "trace_id": uuid4().hex,
                   "created_at": now(), "plan": plan}
            tx.put_node("job", job_id, digest(job), job)
            for key in {part["dataset_id"] for name, part in plan.items() if name in ("a", "b", "aoi")}:
                tx.link("dataset", key, "job", job_id)
        tasks.add_task(execute, store, institution, job_id)
        return reply({**job, "state": "QUEUED"}, 202)

    @router.get(PREFIX + "/jobs")
    def list_jobs(request: Request):
        store, institution = _principal(request)
        with store.transaction(institution) as tx:
            keys = tx.connection.execute(
                """SELECT node_key FROM sdss_storage.lineage_node
                   WHERE institution=%s AND kind='job' AND document->>'schema'='sdss-webgis-job/1'
                   ORDER BY created_at DESC, node_key LIMIT 20""", (institution,),
            ).fetchall()
            return reply({"jobs": [monitor(tx, row["node_key"]) for row in keys]})

    @router.get(PREFIX + "/jobs/{job_id}")
    def detail(request: Request, job_id: JobID):
        store, institution = _principal(request)
        with store.transaction(institution) as tx:
            return reply(monitor(tx, job_id))

    @router.post(PREFIX + "/jobs/{job_id}/cancel")
    def cancel(request: Request, job_id: JobID):
        store, institution = operator(request)
        with store.transaction(institution) as tx:
            row = monitor(tx, job_id, lock=True)
            if row["state"] not in TERMINAL:
                state_event(tx, job_id, "CANCELLED")
            return reply(monitor(tx, job_id))

    @router.post(PREFIX + "/jobs/{job_id}/resume", status_code=202)
    def resume(request: Request, job_id: JobID, tasks: BackgroundTasks):
        store, institution = operator(request)
        with store.transaction(institution) as tx:
            row = monitor(tx, job_id)
            if row["state"] in TERMINAL:
                raise HTTPException(409, detail="SPATIAL_JOB_TERMINAL")
        tasks.add_task(execute, store, institution, job_id)
        return reply(row, 202)

    def result_node(tx, job_id):
        found = tx.get_node("result", job_id)
        if found is None or found["document"].get("schema") != "sdss-webgis-result/1":
            raise HTTPException(404, detail="SPATIAL_RESULT_NOT_FOUND")
        return found

    @router.get(PREFIX + "/results/{job_id}")
    def result(request: Request, job_id: JobID):
        store, institution = _principal(request)
        with store.transaction(institution) as tx:
            found = result_node(tx, job_id)
            return reply({**found["document"], "result_sha256": found["sha256"]})

    @router.get(PREFIX + "/results/{job_id}/exports/{format_id}")
    def export(request: Request, job_id: JobID, format_id: Literal["csv", "geojson", "preview", "raster"]):
        store, institution = _principal(request)
        with store.transaction(institution) as tx:
            result_node(tx, job_id)
            asset = tx.get_asset("result", job_id, format_id)
            if not asset:
                raise HTTPException(404, detail="SPATIAL_EXPORT_NOT_FOUND")
            output = BytesIO()
            ObjectStore.from_env().verify(institution, asset["sha256"], asset["byte_count"], output)
            media, suffix = FORMATS[format_id]
            return Response(output.getvalue(), media_type=media, headers={
                **PRIVATE, "Content-Disposition": f'attachment; filename="{job_id}{suffix}"',
                "ETag": '"' + asset["sha256"] + '"',
            })

    app.include_router(router)
