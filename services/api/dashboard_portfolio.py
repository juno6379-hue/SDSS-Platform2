"""Institution dashboard views over existing model, job and result journals."""

import os
import re
import sqlite3
from contextlib import closing

from fastapi import HTTPException, Path, Request
from fastapi.responses import JSONResponse

from services.datahub.collection_pipeline import Collection
from services.datahub.collection_sources import CollectionBlocked
from services.mlops.lifecycle_contracts import LifecycleBlocked

from .mlops_lifecycle import checked_result, open_lifecycle
from .operation_lineage import _connection_errors, _principal
from .regional_mlops import regional_pipeline
from .thematic_workbench import HEADERS, latest_results

GEE_JOBS = (
    "sdss-banten-same-scene-job/1",
    "sdss-banten-sentinel-coverage-job/1",
    "sdss-gee-staging-process-job/1",
)
SENSORS = r"^banten-optical-(sentinel-2|landsat)-(\d{4})-"
CANDIDATE_LIMIT = 100


def private(value):
    return JSONResponse(value, headers=HEADERS)


def lifecycle_rows(service):
    repository = service.store
    if repository.environment == "synthetic":
        raise LifecycleBlocked("ML_DASHBOARD_REQUIRES_REAL_ENVIRONMENT")
    with repository.transaction() as conn:
        return repository.candidates(conn, {}, CANDIDATE_LIMIT + 1)


def collection_rows(root):
    collection = Collection(root, os.getenv("SDSS_DATAHUB_WORKSPACE"))
    database = collection.workspace / "collection-jobs.sqlite3"
    if not database.is_file():
        return []
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=4)) as conn:
        conn.row_factory = sqlite3.Row
        jobs = conn.execute("""
            SELECT j.plan_id, j.state, j.approved_at, j.failure,
                   (SELECT at FROM collection_event WHERE plan_id = j.plan_id ORDER BY seq DESC LIMIT 1) AS at
              FROM collection_job AS j ORDER BY coalesce(at, j.approved_at) DESC, j.plan_id LIMIT 100
            """).fetchall()
    rows = []
    for record in jobs:
        try:
            _, plan = collection.load(record["plan_id"])
        except (CollectionBlocked, OSError, ValueError):
            plan = {}
        source = plan.get("source")
        product = source.get("name") or source.get("id") if isinstance(source, dict) else source
        start_year, end_year = str(plan.get("start", ""))[:4], str(plan.get("end", ""))[:4]
        rows.append({
            "id": record["plan_id"], "stage": "collection", "status": record["state"],
            "region": plan.get("region"), "product": product if isinstance(product, str) else None,
            "year": int(start_year) if start_year.isdigit() and start_year == end_year else None,
            "at": record["at"] or record["approved_at"], "failure": record["failure"],
            "source": "DATAHUB_COLLECTION_JOURNAL",
        })
    return rows


def staging_models(tx):
    return tx.connection.execute("""
        SELECT node_key, sha256, document, created_at FROM sdss_storage.lineage_node
         WHERE institution = %s AND kind = 'model' AND document->>'status' = 'WEAK_REFERENCE_CANDIDATE'
         ORDER BY created_at DESC, node_key LIMIT 100
        """, (tx.institution,)).fetchall()


def staging_candidate(row):
    key = row["node_key"]
    document = row["document"]
    match = re.match(SENSORS, key)
    return {
        "id": key, "model_id": "lcluc", "version": key, "region_scope": ["banten"] if match else [],
        "sensor": match[1] if match else None, "year": document.get("reference_year"),
        "state": document["status"], "active": False, "kind": "lineage",
        "independent_validation": False,
    }


def lifecycle_candidate(row):
    return {key: row[key] for key in (
        "id", "model_id", "region_scope", "version", "year", "sensor", "state", "active",
    )} | {
        "kind": "lifecycle",
        "independent_validation": any(item["independent_accuracy_measured"] for item in row["evaluations"]),
    }


def pipeline_jobs(pipeline, candidates):
    jobs = {}
    for batch in pipeline["batches"]:
        common = {"region": pipeline["region"], "product": batch["sensor"], "year": batch["year"]}
        jobs[batch["batch_sha256"]] = common | {
            "id": batch["batch_sha256"], "stage": "collection", "status": "VERIFIED_REAL",
            "at": batch["collected_at"], "source": "NATIVE_COLLECTION_RECEIPT",
            "scene_count": batch["scene_count"],
        }
        if batch.get("windows") and batch.get("run_id"):
            jobs[batch["run_id"]] = common | {
                "id": batch["run_id"], "stage": "preprocessing", "status": "VERIFIED_REAL",
                "at": batch["finished_at"], "source": "REGIONAL_INTAKE_REPORT",
                "windows": len(batch["windows"]), "candidate_id": (batch.get("candidate") or {}).get("id"),
            }
    for row in candidates:
        jobs[row["training_run_id"]] = {
            "id": row["training_run_id"], "stage": "training", "status": "SUCCEEDED",
            "region": ", ".join(row["region_scope"]), "product": row["sensor"], "year": row["year"],
            "at": row["created_at"], "candidate_id": row["id"], "source": "VERIFIED_TRAINING_REPORT",
        }
    return list(jobs.values())


def processor_jobs(tx):
    rows = tx.connection.execute("""
        SELECT node_key, document, created_at FROM sdss_storage.lineage_node
         WHERE institution = %s AND kind = 'job' AND document->>'schema' = ANY(%s)
         ORDER BY created_at DESC, node_key LIMIT 100
        """, (tx.institution, list(GEE_JOBS))).fetchall()
    return [{
        "id": row["node_key"], "stage": "preprocessing", "status": row["document"]["status"],
        "at": row["created_at"].isoformat(), "source": row["document"]["schema"],
        "result_id": row["document"].get("result_id"),
    } for row in rows]


def mount_dashboard_portfolio(app, root_store, result_registry=None):
    def lifecycle():
        return open_lifecycle(root_store, result_registry)

    @app.get("/api/v1/dashboard/portfolio")
    def overview(request: Request):
        store, owner = _principal(request)
        try:
            candidates = lifecycle_rows(lifecycle())
            pipeline = regional_pipeline(root_store, candidates[:CANDIDATE_LIMIT])
            try:
                collection = {"status": "AVAILABLE", "rows": collection_rows(root_store.root)}
            except (sqlite3.Error, OSError):
                collection = {"status": "UNAVAILABLE", "rows": []}
            with store.transaction(owner) as tx:
                experiments = staging_models(tx)
                jobs = processor_jobs(tx)
                results = latest_results(tx)
            jobs += pipeline_jobs(pipeline, candidates[:CANDIDATE_LIMIT]) + collection["rows"]
            jobs.sort(key=lambda row: (row["at"], row["id"]), reverse=True)
        except (*_connection_errors(), LifecycleBlocked) as error:
            raise HTTPException(503, detail="DASHBOARD_EVIDENCE_UNAVAILABLE") from error
        return private({
            "schema": "sdss-dashboard-portfolio/1",
            "candidates": [lifecycle_candidate(row) for row in candidates[:CANDIDATE_LIMIT]],
            "candidates_has_more": len(candidates) > CANDIDATE_LIMIT,
            "experiments": [staging_candidate(row) for row in experiments],
            "jobs": jobs,
            "collection_journal": collection["status"],
            "regional_intake": pipeline["status"],
            "results": list(results.values()),
        })

    @app.get("/api/v1/dashboard/candidates/{candidate_id}")
    def detail(request: Request, candidate_id: str = Path(
        min_length=1, max_length=160, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]*$",
    )):
        store, owner = _principal(request)

        def read_lifecycle():
            service = lifecycle()
            repository = service.store
            if repository.environment == "synthetic":
                raise LifecycleBlocked("ML_DASHBOARD_REQUIRES_REAL_ENVIRONMENT")
            with repository.transaction() as conn:
                record = repository.row(conn, candidate_id)
                manifest = repository.manifest(record)
                row = repository.summary(conn, record)
            report = service.reader.document(manifest.training_report)
            if (report.get("dataset_sha256"), report.get("model_sha256"), report.get("status")) != (
                manifest.dataset.sha256, manifest.artifact.sha256, "SUCCEEDED",
            ):
                raise LifecycleBlocked("ML_TRAINING_REPORT_BINDING_INVALID")
            service.reader.read(manifest.dataset)
            return lifecycle_candidate(row) | {
                "training": {
                    "datasets": [{"id": manifest.dataset_id, "sha256": manifest.dataset.sha256,
                                  "catalog_link": False}],
                    "run_id": manifest.training_run_id, "report_sha256": manifest.training_report.sha256,
                    "samples": report.get("training_pixels"),
                },
                "validation": [{
                    key: item.get(key) for key in (
                        "axis", "reference_kind", "sample_count", "split_sha256", "reference_sha256",
                        "independent_accuracy_measured",
                    )
                } for item in row["evaluations"]],
                "blockers": row["blockers"],
            }

        if re.fullmatch(r"c-[a-f0-9]{62}", candidate_id):
            return private(checked_result(read_lifecycle))

        try:
            with store.transaction(owner) as tx:
                record = tx.get_node("model", candidate_id)
                if not record or record["document"].get("status") != "WEAK_REFERENCE_CANDIDATE":
                    raise HTTPException(404, detail="DASHBOARD_CANDIDATE_NOT_FOUND")
                inputs = tx.ancestry("model", candidate_id)
            document = record["document"]
            return private(staging_candidate(record) | {
                "training": {
                    "datasets": [{"id": row["node_key"], "sha256": row["sha256"], "catalog_link": True}
                                 for row in inputs if row["kind"] == "dataset"],
                    "samples": document.get("samples"),
                },
                "validation": [{
                    "axis": "A", "reference_kind": "weak_reference", "sample_count": document.get("holdout_samples"),
                    "reference_sha256": document.get("reference_asset", {}).get("sha256"),
                    "source": document.get("reference"), "independent_accuracy_measured": False,
                    "holdout_band_m": document.get("holdout_band_m"),
                }],
                "blockers": ["INDEPENDENT_SCIENTIFIC_EVALUATION_REQUIRED"],
            })
        except _connection_errors() as error:
            raise HTTPException(503, detail="DASHBOARD_CANDIDATE_EVIDENCE_UNAVAILABLE") from error
