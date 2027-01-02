"""Versioned regional model-candidate API with a local read boundary."""

from __future__ import annotations

import os
import re
import sqlite3
from hmac import compare_digest

from fastapi import HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from services.mlops.lifecycle import ROLES, Lifecycle, LocalEvidence, ObjectEvidence, visible_event
from services.mlops.lifecycle_contracts import (
    Environment,
    EvidenceKind,
    LifecycleBlocked,
    Region,
    RegisterCandidate,
    Sensor,
    Transition,
)
from services.mlops.lifecycle_store import LifecycleStore, PostgresLifecycleStore
from services.mlops.releases import ReleaseBlocked
from services.results.catalog import AssetID
from services.results.registry import RegistryError, ResultRegistry
from services.storage.objects import ObjectStore
from services.storage.store import INSTITUTION, LineageStore, StorageError

from .catalog_api import validate_entry
from .evidence import EvidenceBlocked
from .operation_lineage import _principal
from .regional_mlops import regional_pipeline
from .results import DATABASE, check_local

PREFIX = "/api/mlops"
KNOWN_ROLES = sorted(set(ROLES.values()))
SCHEMA = "sdss-mlops-lifecycle/1"


def settings():
    backend = os.getenv("SDSS_MLOPS_LIFECYCLE_STORE", "sqlite").strip()
    environment = os.getenv("SDSS_MLOPS_LIFECYCLE_ENV", "development").strip()
    institution = os.getenv("SDSS_STORAGE_INSTITUTION", "").strip()
    if backend not in {"sqlite", "postgres"} or environment not in {
        "development",
        "staging",
        "synthetic",
    }:
        raise StorageError("ML_LIFECYCLE_CONFIG_INVALID")
    if environment == "staging" and backend != "postgres":
        raise StorageError("ML_STAGING_REQUIRES_POSTGRESQL")
    if environment == "synthetic":
        if os.getenv("SDSS_MLOPS_SYNTHETIC_ENABLED") != "1":
            raise StorageError("ML_SYNTHETIC_ENVIRONMENT_DISABLED")
        if backend == "postgres" and (not institution or not institution.endswith("-synthetic")):
            raise StorageError("ML_SYNTHETIC_INSTITUTION_REQUIRED")
    elif institution.endswith("-synthetic"):
        raise StorageError("ML_REAL_ENVIRONMENT_REQUIRES_REAL_INSTITUTION")
    return backend, environment, institution


def open_lifecycle(root_store, result_registry):
    backend, environment, institution = settings()
    if backend == "sqlite":
        repository = LifecycleStore(
            root_store.root / f"data/curated/models/{environment}-lifecycle.sqlite3", environment
        )

        def local_result(key):
            registry = result_registry or ResultRegistry(DATABASE)
            entry = registry.catalog_entry(key)
            validate_entry(root_store, entry)
            return entry

        return Lifecycle(
            repository,
            LocalEvidence(root_store.root),
            local_result,
        )
    if not INSTITUTION.fullmatch(institution):
        raise StorageError("ML_LIFECYCLE_INSTITUTION_REQUIRED")
    if not os.getenv("SDSS_STORAGE_S3_ENDPOINT") or not os.getenv("SDSS_STORAGE_BUCKET"):
        raise StorageError("ML_EXPLICIT_OBJECT_STORE_REQUIRED")
    dsn = os.getenv("SDSS_STORAGE_DSN", "")
    repository = PostgresLifecycleStore(dsn, environment, institution)

    def resolve_catalog(result_id):
        with LineageStore(dsn).transaction(institution) as transaction:
            row = transaction.get_node("result", result_id)
        if not row:
            raise LifecycleBlocked("ML_RESULT_LINEAGE_NOT_FOUND")
        try:
            return row["document"]["catalog_entry"]
        except (KeyError, TypeError):
            raise LifecycleBlocked("ML_RESULT_LINEAGE_CONTRACT_MISSING") from None

    return Lifecycle(
        repository, ObjectEvidence(ObjectStore.from_env(), institution), resolve_catalog
    )


def authority(request, role):
    prefix = "SDSS_MLOPS_" + role.upper()
    required = os.getenv(prefix + "_TOKEN", "")
    name = os.getenv(prefix + "_AUTHORITY", "").strip()
    if len(required) < 32 or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name):
        raise HTTPException(503, detail="ML_ROLE_NOT_CONFIGURED")
    if any(
        role != other
        and compare_digest(
            required.encode(), os.getenv(f"SDSS_MLOPS_{other.upper()}_TOKEN", "").encode()
        )
        for other in KNOWN_ROLES
    ):
        raise HTTPException(503, detail="ML_ROLE_TOKENS_MUST_DIFFER")
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not compare_digest(token.encode(), required.encode()):
        raise HTTPException(403, detail="ML_ROLE_REQUIRED")
    return name


def storage_errors():
    errors = (OSError, sqlite3.Error, ImportError, StorageError)
    try:
        from botocore.exceptions import BotoCoreError, ClientError
        from psycopg import Error
    except ImportError:
        return errors
    return (*errors, Error, BotoCoreError, ClientError)


def checked_result(function):
    try:
        return function()
    except (LifecycleBlocked, ReleaseBlocked, RegistryError, EvidenceBlocked) as exc:
        detail = str(exc)
        if detail in {"ML_CANDIDATE_NOT_FOUND", "ML_DEPLOYMENT_NOT_FOUND"}:
            raise HTTPException(404, detail=detail) from None
        raise HTTPException(409, detail=detail) from None
    except ValidationError:
        raise HTTPException(422, detail="ML_EVIDENCE_CONTRACT_INVALID") from None
    except storage_errors():
        raise HTTPException(503, detail="ML_LIFECYCLE_STORAGE_UNAVAILABLE") from None


def private_read(function):
    return JSONResponse(checked_result(function), headers={
        "Cache-Control": "private, no-store", "Vary": "Authorization",
    })


def mounted_candidate(repository, row):
    return {
        **row,
        "events": [visible_event(event) for event in row["events"]],
        "environment": repository.environment,
    }


def mount_mlops_lifecycle(app, root_store, result_registry=None):
    def service():
        return open_lifecycle(root_store, result_registry)

    def require_reader(request):
        check_local(request)
        if request.headers.get("authorization") and checked_result(settings)[0] == "postgres":
            _principal(request)

    @app.get(PREFIX + "/lifecycle")
    @app.get(PREFIX + "/candidates")
    def list_candidates(
        request: Request,
        region: Region | None = None,
        sensor: Sensor | None = None,
        year: int | None = Query(None, ge=1984, le=2100),
        model_id: AssetID | None = None,
        status: str | None = Query(None, pattern=r"^[A-Z_]{1,32}$"),
        environment: Environment | None = None,
        evidence_kind: EvidenceKind | None = None,
        limit: int = Query(30, ge=1, le=100),
        include_pipeline: bool = False,
    ):
        require_reader(request)

        def query():
            repository = service().store
            actual_kind = "synthetic" if repository.environment == "synthetic" else "real"
            outside = environment not in {None, repository.environment} or evidence_kind not in {
                None,
                actual_kind,
            }
            if outside:
                candidates = []
            else:
                with repository.transaction() as conn:
                    candidates = repository.candidates(
                        conn,
                        {
                            "region": region,
                            "sensor": sensor,
                            "year": year,
                            "model_id": model_id,
                            "status": status,
                        },
                        limit + 1,
                    )
            more = len(candidates) > limit
            rows = [mounted_candidate(repository, row) for row in candidates[:limit]]
            counts = {
                "candidates": len(rows),
                "active": sum(row["active"] for row in rows),
                "validated": sum(
                    any(e["action"] == "validate" for e in row["events"]) for row in rows
                ),
                "approval_pending": sum(row["state"] == "VALIDATED" for row in rows),
                "blocked_or_failed": sum(
                    bool(row["blockers"]) or row["state"] == "REJECTED" for row in rows
                ),
            }
            return {
                "schema_version": SCHEMA,
                "status": "FILTER_OUTSIDE_ENVIRONMENT" if outside else "AVAILABLE",
                "storage": repository.storage,
                "environment": repository.environment,
                "evidence_kind": actual_kind,
                "candidates": rows,
                "counts": counts,
                "counts_scope": "returned_candidates",
                "has_more": more,
                "blockers": ["ML_ENVIRONMENT_FILTER_NOT_CONFIGURED"] if outside else [],
                **({"pipeline": regional_pipeline(root_store, rows)} if include_pipeline and not outside and actual_kind == "real" else {}),
            }

        return private_read(query)

    @app.post(PREFIX + "/candidates", status_code=201)
    def register(request: Request, body: RegisterCandidate):
        check_local(request)
        owner = authority(request, "registrar")

        def add():
            lifecycle = service()
            return {
                "candidate": mounted_candidate(
                    lifecycle.store, lifecycle.register(body.manifest, owner)
                )
            }

        return checked_result(add)

    def candidate_detail(candidate_id):
        repo = service().store
        with repo.transaction() as conn:
            return mounted_candidate(repo, repo.summary(conn, repo.row(conn, candidate_id)))

    @app.get(PREFIX + "/candidates/{candidate_id}")
    def candidate(request: Request, candidate_id: AssetID):
        require_reader(request)
        return private_read(lambda: {"candidate": candidate_detail(candidate_id)})

    @app.get(PREFIX + "/candidates/{candidate_id}/evaluations")
    def evaluations(request: Request, candidate_id: AssetID):
        require_reader(request)
        return private_read(
            lambda: {"evaluations": candidate_detail(candidate_id)["evaluations"]}
        )

    @app.get(PREFIX + "/candidates/{candidate_id}/events")
    def events(request: Request, candidate_id: AssetID):
        require_reader(request)
        return private_read(lambda: {"events": candidate_detail(candidate_id)["events"]})

    @app.post(PREFIX + "/candidates/{candidate_id}/transitions")
    def transition(request: Request, candidate_id: AssetID, body: Transition):
        check_local(request)
        owner = authority(request, ROLES[body.action])
        return checked_result(
            lambda: {"event": visible_event(service().transition(candidate_id, body, owner))}
        )

    @app.get(PREFIX + "/deployments/{deployment_id}")
    def deployment(request: Request, deployment_id: AssetID):
        require_reader(request)

        def lookup():
            repo = service().store
            with repo.transaction() as conn:
                item = repo.deployment(conn, deployment_id)
                candidate_row = repo.row(conn, item["candidate_id"])
                active = repo.active(conn, candidate_row["scope"])
                serving = [
                    event["deployment"]
                    for event in repo.events(conn, item["candidate_id"])
                    if event["action"] == "serve"
                    and event.get("deployment", {}).get("id") == deployment_id
                ]
                return {
                    "deployment": {
                        **item,
                        "active": active["id"] == deployment_id,
                        "serving_smoke_history": serving,
                    }
                }

        return private_read(lookup)
