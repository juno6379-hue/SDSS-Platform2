"""Institution-scoped, read-only maps and analysis evidence for the GeoAI Toolbox."""

from io import BytesIO
from typing import Annotated, Literal

from fastapi import HTTPException, Path, Request
from fastapi.responses import JSONResponse, Response

from services.models.thematic_catalog import SCHEMA, browse_cards
from services.models.thematic_workbench import MAX_OUTPUT_BYTES
from services.storage.objects import ObjectStore
from services.storage.store import StorageError

from .operation_lineage import _connection_errors, _principal

HEADERS = {"Cache-Control": "private, no-store", "Vary": "Authorization"}
KEY = Annotated[str, Path(pattern=r"^thematic-result-[a-f0-9]{64}$")]
Artifact = Literal["preview", "geometry", "report"]


def read_result(tx, key):
    node = tx.get_node("result", key)
    if not node or node["document"].get("schema") != SCHEMA:
        raise HTTPException(404, detail="THEMATIC_RESULT_NOT_FOUND")
    result = node["document"]
    return result


def latest_results(tx):
    rows = tx.connection.execute(
        """
        SELECT document, created_at FROM (
            SELECT DISTINCT ON (document->>'key') document, created_at, node_key
              FROM sdss_storage.lineage_node
             WHERE institution = %s AND kind = 'result' AND document->>'schema' = %s
             ORDER BY document->>'key', created_at DESC, node_key DESC
        ) AS current_results ORDER BY created_at DESC, node_key DESC
        """,
        (tx.institution, SCHEMA),
    ).fetchall()
    return {row["document"]["key"]: {
        "result_id": row["document"]["result_id"],
        "title": row["document"]["title"], "usage": row["document"]["usage"],
        "registered_at": row["created_at"].isoformat(),
    } for row in rows}


def mount_thematic_workbench(app):
    @app.get("/api/v1/toolbox/thematic-workbench")
    def thematic_workspace(request: Request):
        store, owner = _principal(request)
        try:
            with store.transaction(owner) as tx:
                results = latest_results(tx)
        except _connection_errors():
            raise HTTPException(503, detail="THEMATIC_REGISTRY_UNAVAILABLE") from None
        return JSONResponse({
            "schema": "sdss-thematic-workspace/1", "region": "banten", "registered": len(results),
            **browse_cards(results),
        }, headers=HEADERS)

    @app.get("/api/v1/toolbox/thematic-results/{key}")
    def thematic_result(key: KEY, request: Request):
        store, owner = _principal(request)
        try:
            with store.transaction(owner) as tx:
                result = read_result(tx, key)
        except _connection_errors():
            raise HTTPException(503, detail="THEMATIC_REGISTRY_UNAVAILABLE") from None
        return JSONResponse(result, headers=HEADERS)

    @app.get("/api/v1/toolbox/thematic-results/{key}/artifacts/{artifact}")
    def thematic_artifact(key: KEY, artifact: Artifact, request: Request):
        store, owner = _principal(request)
        try:
            with store.transaction(owner) as tx:
                result = read_result(tx, key)
                pin = tx.get_asset("result", key, artifact)
            if not pin:
                raise HTTPException(404, detail="THEMATIC_ARTIFACT_NOT_FOUND")
            if pin != result["artifacts"].get(artifact) or not 0 < pin["byte_count"] <= MAX_OUTPUT_BYTES:
                raise StorageError("THEMATIC_ARTIFACT_PIN_MISMATCH")
            target = BytesIO()
            ObjectStore.from_env().verify(owner, pin["sha256"], pin["byte_count"], target)
        except _connection_errors():
            raise HTTPException(503, detail="THEMATIC_ARTIFACT_UNAVAILABLE") from None
        headers = HEADERS | {"X-Content-Type-Options": "nosniff", "X-Content-SHA256": pin["sha256"]}
        if artifact == "report":
            headers["Content-Disposition"] = f'attachment; filename="{key}.json"'
        return Response(target.getvalue(), media_type={
            "preview": "image/png", "geometry": "application/geo+json", "report": "application/json",
        }[artifact], headers=headers)
