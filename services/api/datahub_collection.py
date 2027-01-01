"""Loopback discovery, bounded collection jobs and quality evidence."""

import hmac
import os
from datetime import date
from hashlib import sha256
from typing import Literal

from fastapi import HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from services.datahub.collection_jobs import CollectionJobs
from services.datahub.collection_pipeline import Collection
from services.datahub.collection_sources import (
    SOURCES,
    CollectionBlocked,
    inspect,
    read_json,
    source_info,
)

from .operation_lineage import _principal as storage_reader
from .results import check_local


class CollectionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str
    region: Literal["banten", "west_java", "east_java", "south_sulawesi", "gorontalo", "southeast_sulawesi"]
    start: date
    end: date
    limit: int = Field(ge=1, le=12, default=8)


class CollectionApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_bytes: int = Field(strict=True, gt=0, le=2_000_000_000)


def mount_collection(app, store):
    collection = Collection(store.root, os.getenv("SDSS_DATAHUB_WORKSPACE"))
    jobs = CollectionJobs(collection)

    def require_role(request, reviewer=False):
        check_local(request)
        operator = os.getenv("SDSS_DATAHUB_OPERATOR_TOKEN", "")
        review = os.getenv("SDSS_DATAHUB_REVIEWER_TOKEN", "")
        try:
            cap = int(os.getenv("SDSS_DATAHUB_MAX_JOB_BYTES", "0"))
        except ValueError:
            cap = 0
        if min(len(operator), len(review)) < 24 or operator == review or not 0 < cap <= 2_000_000_000:
            raise HTTPException(503, detail="COLLECTION_OPERATOR_NOT_CONFIGURED")
        supplied = request.headers.get("Authorization", "")
        expected = "Bearer " + (review if reviewer else operator)
        if not hmac.compare_digest(supplied.encode(), expected.encode()):
            raise HTTPException(403, detail="COLLECTION_ROLE_REQUIRED")
        return cap

    def require_private_reader(request):
        if os.getenv("SDSS_DATAHUB_PRIVATE_READS_REQUIRE_CREDENTIALS") == "1":
            storage_reader(request)

    def known(source):
        if source not in SOURCES:
            raise HTTPException(404, detail="COLLECTION_SOURCE_NOT_FOUND")

    def failure(error):
        code = str(error)
        return HTTPException(429 if code == "PROVIDER_HTTP_429" else 404 if code == "PLAN_NOT_FOUND" else 409,
                             detail=code)

    @app.get("/api/v1/datahub/collection/jobs/{plan_id}")
    def job_status(plan_id: str, request: Request):
        check_local(request)
        try:
            job = jobs.status(plan_id)
            if job and job["state"] == "REGISTERED_PRIVATE":
                require_private_reader(request)
            return {"job": job}
        except CollectionBlocked as error:
            raise failure(error) from error

    @app.post("/api/v1/datahub/collection/jobs/{plan_id}/approve")
    def approve_job(plan_id: str, body: CollectionApproval, request: Request):
        cap = require_role(request)
        try:
            return {"job": jobs.approve(plan_id, body.max_bytes, cap)}
        except CollectionBlocked as error:
            raise failure(error) from error

    @app.post("/api/v1/datahub/collection/jobs/{plan_id}/{action}")
    def act_on_job(plan_id: str, action: Literal["start", "pause", "resume", "register"], request: Request):
        require_role(request, reviewer=action == "register")
        try:
            return {"job": jobs.act(plan_id, action)}
        except CollectionBlocked as error:
            raise failure(error) from error

    def gap_series():
        path = collection.workspace / "banten-sentinel-gaps" / "index.json"
        try:
            with path.open("rb") as stream:
                raw = stream.read(524289)
        except FileNotFoundError:
            raise HTTPException(404, detail="BANTEN_SENTINEL_GAPS_PENDING") from None
        data = read_json(raw) if len(raw) <= 524288 else {}
        if data.get("schema") != "sdss-banten-sentinel-gaps/1":
            raise HTTPException(409, detail="BANTEN_SENTINEL_GAPS_INDEX_INVALID")
        return data

    @app.get("/api/v1/datahub/collection/banten-sentinel-gaps")
    def banten_gap_index(request: Request):
        check_local(request)
        return gap_series()

    @app.get("/api/v1/datahub/collection/banten-sentinel-gaps/{year}/{output}")
    def banten_gap_map(year: Literal["2021", "2022", "2025"], output: Literal["png", "tif"], request: Request):
        check_local(request)
        name = f"{year}.{output}"
        row = next((row for row in gap_series()["rows"] if str(row["year"]) == year), None)
        artifact = row["files"].get(output) if row else None
        if not artifact or artifact["path"] != name:
            raise HTTPException(404, detail="BANTEN_SENTINEL_GAP_MAP_MISSING")
        try:
            with (collection.workspace / "banten-sentinel-gaps" / name).open("rb") as stream:
                data = stream.read(2_097_153)
        except FileNotFoundError:
            raise HTTPException(404, detail="BANTEN_SENTINEL_GAP_MAP_MISSING") from None
        if len(data) > 2_097_152 or len(data) != artifact["bytes"] or sha256(data).hexdigest() != artifact["sha256"]:
            raise HTTPException(409, detail="BANTEN_SENTINEL_GAP_MAP_PIN_MISMATCH")
        disposition = "inline" if output == "png" else "attachment"
        return Response(data, media_type="image/png" if output == "png" else "image/tiff",
                        headers={"Content-Disposition": f'{disposition}; filename="banten-sentinel-gaps-{name}"'})

    @app.get("/api/v1/datahub/collection/sources")
    def sources(request: Request):
        check_local(request)
        return {"sources": [source_info(key) for key in SOURCES]}

    @app.get("/api/v1/datahub/collection/earth-engine-catalog")
    def earth_engine_catalog(request: Request):
        check_local(request)
        from services.datahub.earth_engine_profiles import CUSTOM, PROFILES

        checked_at, measured = None, []
        path = store.root / "evidence/datahub/banten-gee/catalog.json"
        if path.is_file():
            with path.open("rb") as stream:
                raw = stream.read(524289)
            if len(raw) <= 524288:
                snapshot = read_json(raw)
                if snapshot.get("schema") == "sdss-gee-banten-catalog/1" and snapshot.get("region") == "banten":
                    checked_at, measured = snapshot.get("checked_at"), snapshot.get("products", [])
        status = {row["id"]: row for row in measured}
        products = [
            source_info(key) | {"provider_status": status.get(key, {}).get("status", "PLANNED"),
                                "provider_blocker": status.get(key, {}).get("blocker"),
                                "provider_assets": status.get(key, {}).get("provider_assets", [])}
            for key in (*PROFILES, CUSTOM)
        ]
        return {"region": "banten", "boundary": "pinned-one-map",
                "dispatch": "OPERATOR_APPROVAL", "recurring_jobs_started": False,
                "provider_checked_at": checked_at, "products": products}

    @app.get("/api/v1/datahub/collection/earth-engine-refresh")
    def earth_engine_refresh(source: str, request: Request):
        from datetime import datetime, timezone

        from services.datahub.earth_engine_profiles import CUSTOM, PROFILES, refresh_window

        check_local(request)
        if source not in PROFILES and source != CUSTOM:
            raise HTTPException(404, detail="EARTH_ENGINE_PROFILE_NOT_FOUND")
        try:
            window = refresh_window(source, datetime.now(timezone.utc).date())
        except CollectionBlocked as error:
            raise failure(error) from error
        if window is None:
            raise HTTPException(409, detail="EARTH_ENGINE_CUSTOM_PROFILE_REQUIRED")
        return {"source": source, "region": "banten", **window, "execution_started": False}

    @app.get("/api/v1/datahub/collection/banten-optical")
    def banten_optical(request: Request):
        check_local(request)
        require_private_reader(request)
        path = collection.workspace / "banten-optical-summary.json"
        try:
            with path.open("rb") as stream:
                raw = stream.read(65537)
            if len(raw) > 65536:
                raise CollectionBlocked("BANTEN_OPTICAL_SUMMARY_TOO_LARGE")
            data = read_json(raw)
            if data.get("schema") != "sdss-banten-optical-summary/1":
                raise CollectionBlocked("BANTEN_OPTICAL_SUMMARY_CONTRACT_INVALID")
            return data
        except FileNotFoundError:
            raise HTTPException(404, detail="BANTEN_OPTICAL_VERIFICATION_PENDING") from None
        except CollectionBlocked as error:
            raise failure(error) from error

    @app.get("/api/v1/datahub/collection/sources/{source}")
    def inspect_source(source: str, request: Request):
        check_local(request)
        known(source)
        try:
            return inspect(source)
        except CollectionBlocked as error:
            raise failure(error) from error

    @app.post("/api/v1/datahub/collection/plans")
    def plans(body: CollectionPlan, request: Request):
        check_local(request)
        known(body.source)
        try:
            return collection.plan(body.source, body.region, body.start, body.end, body.limit)
        except CollectionBlocked as error:
            raise failure(error) from error

    @app.get("/api/v1/datahub/collection/plans/{plan_id}/status")
    def collection_status(plan_id: str, request: Request):
        check_local(request)
        try:
            receipt = collection.status(plan_id)
            if receipt.get("dataset_id"):
                require_private_reader(request)
            private = {"raw_assets", "standard_assets", "coverage", "approval_reference"}
            return {key: value for key, value in receipt.items() if key not in private}
        except CollectionBlocked as error:
            raise failure(error) from error
