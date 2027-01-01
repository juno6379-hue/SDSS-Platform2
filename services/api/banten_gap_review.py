"""Private annual coverage audit and maps derived from the same registered raster."""

from typing import Annotated, Literal

from fastapi import HTTPException, Path, Request
from fastapi.responses import JSONResponse, Response

from services.datahub.banten_gap_review import (
    MAX_ARTIFACT_BYTES,
    SCHEMA,
    _raster_bytes,
    latest_report,
)
from services.datahub.banten_same_scene_review import comparison_report
from services.storage.objects import ObjectStore
from services.storage.store import StorageError

from .operation_lineage import _connection_errors, _principal

HEADERS = {"Cache-Control": "private, no-store", "Vary": "Authorization"}
YEAR = Literal["2021", "2022", "2025"]
RESULT_KEY = Annotated[str, Path(pattern=r"^gee-gap-result-[a-f0-9]{64}$")]
ARTIFACT = Literal["before", "after", "coverage-transitions", "audit-manifest"]


def mount_banten_gap_review(app):
    @app.get("/api/v1/datahub/gee/banten/sentinel-2/same-scene")
    def same_scene(request: Request):
        store, institution = _principal(request)
        try:
            with store.transaction(institution) as tx:
                report = comparison_report(tx)
        except _connection_errors():
            raise HTTPException(503, detail="BANTEN_B3_STORAGE_UNAVAILABLE") from None
        if report is None:
            raise HTTPException(404, detail="BANTEN_B3_NOT_REGISTERED")
        return JSONResponse(report, headers=HEADERS)

    @app.get("/api/v1/datahub/gee/banten/sentinel-2/coverage/{year}")
    def year_report(year: YEAR, request: Request):
        store, institution = _principal(request)
        try:
            with store.transaction(institution) as tx:
                report = latest_report(tx, int(year))
        except _connection_errors():
            raise HTTPException(503, detail="BANTEN_AUDIT_STORAGE_UNAVAILABLE") from None
        if report is None:
            raise HTTPException(404, detail="BANTEN_AUDIT_NOT_REGISTERED")
        return JSONResponse(report, headers=HEADERS)

    @app.get("/api/v1/datahub/gee/banten/sentinel-2/audits/{result_id}/artifacts/{artifact}")
    def audit_artifact(result_id: RESULT_KEY, artifact: ARTIFACT, request: Request):
        store, institution = _principal(request)
        try:
            with store.transaction(institution) as tx:
                result = tx.get_node("result", result_id)
                if result is None or result["document"].get("schema") != SCHEMA:
                    raise HTTPException(404, detail="BANTEN_AUDIT_NOT_REGISTERED")
                pin = tx.get_asset("result", result_id, artifact)
                if pin is None:
                    raise HTTPException(404, detail="BANTEN_AUDIT_ARTIFACT_NOT_REGISTERED")
            if not 0 < pin["byte_count"] <= MAX_ARTIFACT_BYTES:
                raise StorageError("BANTEN_AUDIT_BYTE_LIMIT")
            content = _raster_bytes(ObjectStore.from_env(), institution, pin)
        except _connection_errors():
            raise HTTPException(503, detail="BANTEN_AUDIT_ARTIFACT_UNAVAILABLE") from None
        ext, media = {"before": ("png", "image/png"), "after": ("png", "image/png"),
                      "coverage-transitions": ("tif", "image/tiff"),
                      "audit-manifest": ("json", "application/json")}[artifact]
        headers = HEADERS | {"X-Content-Type-Options": "nosniff", "X-Content-SHA256": pin["sha256"]}
        if artifact not in ("before", "after"):
            year = result["document"]["year"]
            headers["Content-Disposition"] = f'attachment; filename="banten-sentinel2-{year}-{artifact}.{ext}"'
        return Response(content, media_type=media, headers=headers)
