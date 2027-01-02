"""Institution-scoped GEE workspace and transient metadata search."""

import re
from datetime import date
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from services.datahub.collection_sources import CollectionBlocked
from services.datahub.earth_engine_profiles import CUSTOM, PROFILES
from services.datahub.gee_workspace import search_preview, workspace_view

from .gee_workbench import private
from .operation_lineage import _connection_errors, _principal


class WorkspaceSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1, max_length=80)
    region: Literal["banten"] = "banten"
    start: date
    end: date
    limit: int = Field(default=8, ge=1, le=8, strict=True)

    @field_validator("start", "end", mode="before")
    @classmethod
    def date_format(cls, value):
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("DATE_YYYY_MM_DD_REQUIRED")
        return value


def mount_gee_workspace(app, root):
    @app.get("/api/v1/datahub/gee/workspace")
    def view(request: Request):
        store, owner = _principal(request)
        try:
            with store.transaction(owner) as tx:
                data = workspace_view(root, tx)
        except _connection_errors():
            raise HTTPException(503, detail="GEE_WORKSPACE_STORAGE_UNAVAILABLE") from None
        return private(data)

    @app.post("/api/v1/datahub/gee/workspace/search")
    def search(body: WorkspaceSearch, request: Request):
        _principal(request)
        if body.source_id == CUSTOM:
            raise HTTPException(409, detail="EARTH_ENGINE_CUSTOM_ASSET_REVIEW_REQUIRED")
        if body.source_id not in PROFILES:
            raise HTTPException(422, detail="GEE_WORKSPACE_SOURCE_UNSUPPORTED")
        try:
            preview = search_preview(root, body.source_id, body.start, body.end, body.limit)
        except CollectionBlocked as error:
            raise HTTPException(422, detail=str(error)) from None
        return private(preview)
