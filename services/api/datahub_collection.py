"""Loopback discovery, bounded plans and read-only collection receipts."""

import os
from datetime import date
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from services.datahub.collection_pipeline import Collection
from services.datahub.collection_sources import (
    SOURCES,
    CollectionBlocked,
    inspect,
    read_json,
    source_info,
)

from .results import check_local


class CollectionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str
    region: Literal["banten", "west_java", "east_java", "south_sulawesi", "gorontalo", "southeast_sulawesi"]
    start: date
    end: date
    limit: int = Field(ge=1, le=12, default=8)


def mount_collection(app, store):
    collection = Collection(store.root, os.getenv("SDSS_DATAHUB_WORKSPACE"))

    def known(source):
        if source not in SOURCES:
            raise HTTPException(404, detail="COLLECTION_SOURCE_NOT_FOUND")

    def failure(error):
        code = str(error)
        return HTTPException(429 if code == "PROVIDER_HTTP_429" else 404 if code == "PLAN_NOT_FOUND" else 409,
                             detail=code)

    @app.get("/api/v1/datahub/collection/sources")
    def sources(request: Request):
        check_local(request)
        return {"sources": [source_info(key) for key in SOURCES]}

    @app.get("/api/v1/datahub/collection/banten-optical")
    def banten_optical(request: Request):
        check_local(request)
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
            private = {"raw_assets", "standard_assets", "coverage", "approval_reference"}
            return {key: value for key, value in receipt.items() if key not in private}
        except CollectionBlocked as error:
            raise failure(error) from error
