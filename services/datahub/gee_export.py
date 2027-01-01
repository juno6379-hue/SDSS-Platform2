"""Bounded, operator-approved Earth Engine batch export and GCS quarantine intake.

There are no automatic dispatchers or public endpoints in this module. A caller must use an
authenticated server-owned plan, approval, workspace and provider session.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
import tempfile
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from math import isfinite
from pathlib import Path
from typing import Annotated, Literal, Protocol
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .collection_pipeline import checkpoint, encode, worker_lock
from .collection_sources import CollectionBlocked, canonical_digest, read_json

EE = "https://earthengine.googleapis.com/v1"
GCS = "https://storage.googleapis.com/storage/v1"
CHUNK = 1024 * 1024
MAX_TILE_EDGE = 1024
MAX_PAGES = 5
MAX_BATCH_TILES = 32
PENDING = {"PENDING", "READY", "RUNNING", "CANCELLING", "CANCEL_REQUESTED"}
TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED"}
DTYPE_LIMITS = {
    "uint8": (1, 0, 255),
    "int16": (2, -32768, 32767),
    "uint16": (2, 0, 65535),
    "int32": (4, -2147483648, 2147483647),
    "float32": (4, -3.40282346e38, 3.40282346e38),
}
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
PolicyProject = Annotated[str, StringConstraints(pattern=r"^(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})$")]
Positive = Annotated[int, Field(gt=0)]


class ExportContract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class ExportPolicy(ExportContract):
    enabled: bool = False
    environment: Literal["disabled", "staging"] = "disabled"
    project: PolicyProject
    bucket: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")]
    prefix: Annotated[tuple[Key, ...], Field(min_length=1, max_length=6)]
    max_bytes: Positive
    max_pixels: Positive
    max_tiles: Annotated[int, Field(ge=1, le=MAX_BATCH_TILES)]
    max_concurrent_tasks: Annotated[int, Field(ge=1, le=8)] = 1

    @property
    def destination_sha256(self) -> str:
        return canonical_digest([self.environment, self.project, self.bucket, self.prefix])


class ExportTile(ExportContract):
    key: Key
    expression_sha256: Digest
    crs: Annotated[str, StringConstraints(pattern=r"^EPSG:[1-9][0-9]{3,5}$")]
    affine: tuple[float, float, float, float, float, float]
    width: Annotated[int, Field(ge=1, le=MAX_TILE_EDGE)]
    height: Annotated[int, Field(ge=1, le=MAX_TILE_EDGE)]
    bands: Annotated[tuple[str, ...], Field(min_length=1, max_length=32)]
    dtype: Literal["uint8", "int16", "uint16", "int32", "float32"]
    nodata: float

    @model_validator(mode="after")
    def check_grid(self):
        a, b, _, d, e, _ = self.affine
        _, lower, upper = DTYPE_LIMITS[self.dtype]
        if (
            not all(isfinite(x) for x in (*self.affine, self.nodata))
            or a <= 0 or e >= 0 or b != 0 or d != 0
            or (self.crs == "EPSG:4326" and (a > 1 or abs(e) > 1))
            or not lower <= self.nodata <= upper
            or (self.dtype != "float32" and self.nodata != int(self.nodata))
            or len(set(self.bands)) != len(self.bands)
            or any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", band) for band in self.bands)
        ):
            raise ValueError("invalid export grid or band contract")
        return self

    @property
    def pixels(self) -> int:
        return self.width * self.height

    @property
    def estimated_bytes(self) -> int:
        """Raw-array estimate before GeoTIFF overhead or compression, not billing."""
        return self.pixels * len(self.bands) * DTYPE_LIMITS[self.dtype][0]


class ExportPlan(ExportContract):
    schema_version: Literal["sdss-gee-export-plan/1"] = "sdss-gee-export-plan/1"
    institution: Key
    region: Literal["banten"]
    source: Key
    source_config_sha256: Digest
    scene_manifest_sha256: Digest
    boundary_sha256: Digest
    start: date
    end_exclusive: date
    recipe: Key
    recipe_sha256: Digest
    qa_policy: Key
    artifact_class: Literal["GEE_NATIVE_EXTRACT", "STANDARDIZED_TILE", "DERIVED_ARD"]
    destination_sha256: Digest
    tiles: Annotated[tuple[ExportTile, ...], Field(min_length=1, max_length=MAX_BATCH_TILES)]

    @model_validator(mode="after")
    def check_scope(self):
        if not self.start < self.end_exclusive <= self.start + timedelta(days=366):
            raise ValueError("invalid bounded period")
        if len({tile.key for tile in self.tiles}) != len(self.tiles):
            raise ValueError("duplicate tile keys")
        return self

    @property
    def digest(self) -> str:
        return canonical_digest(self.model_dump(by_alias=True, mode="json"))


class ExportApproval(ExportContract):
    """Must come from a reviewed authority record, never from an operator request body."""

    institution: Key
    plan_sha256: Digest
    revision: Digest
    reviewer: Key
    expires_at: datetime
    max_bytes: Positive
    max_pixels: Positive
    max_tiles: Positive
    cost_approved: Literal[True]
    rights_approved: Literal[True]
    gcs_approved: Literal[True]


class GCSObject(ExportContract):
    name: str
    generation: Annotated[int, Field(gt=0, le=2**63 - 1)]
    bytes: Positive
    crc32c: str

    @model_validator(mode="after")
    def check_crc(self):
        try:
            decoded = base64.b64decode(self.crc32c, validate=True)
        except (ValueError, binascii.Error) as error:
            raise ValueError("invalid GCS CRC32C") from error
        if len(decoded) != 4 or base64.b64encode(decoded).decode() != self.crc32c:
            raise ValueError("invalid GCS CRC32C")
        return self


class TemporaryExportError(CollectionBlocked):
    """A bounded retry may be safe; submissions must reconcile first."""


class ExportProvider(Protocol):
    def active_count(self) -> int: ...
    def locate(self, description: str) -> str | None: ...
    def submit(self, tile: ExportTile, prefix: str, request_id: str, description: str) -> str: ...
    def status(self, operation: str) -> str: ...
    def cancel(self, operation: str) -> None: ...
    def manifest(self, prefix: str) -> GCSObject: ...
    def chunks(self, item: GCSObject): ...


def checked_operation(project: str, name: str) -> str:
    if not isinstance(name, str) or not re.fullmatch(
        rf"projects/{re.escape(project)}/operations/[A-Za-z0-9_-]{{1,150}}", name
    ):
        raise CollectionBlocked("GEE_OPERATION_SCOPE_INVALID")
    return name


def _operation_state(document) -> str:
    if not isinstance(document, dict) or not isinstance(document.get("metadata", {}), dict):
        raise CollectionBlocked("GEE_OPERATION_STATE_UNKNOWN")
    if document.get("done") is True:
        error = document.get("error")
        if isinstance(error, dict) and "response" not in document:
            return "CANCELLED" if error.get("code") == 1 else "FAILED"
        if "error" not in document and isinstance(document.get("response"), dict):
            return "SUCCEEDED"
    else:
        state = document.get("metadata", {}).get("state")
        if state in PENDING:
            return state
    raise CollectionBlocked("GEE_OPERATION_STATE_UNKNOWN")


class GoogleExportProvider:
    """REST transport through an explicitly injected, authorized Google session."""

    def __init__(self, session, policy: ExportPolicy, expression_for):
        self.session = session
        self.policy = policy
        self.expression_for = expression_for
        self.parent = f"projects/{policy.project}"
        self._prepared = {}

    def _authorized(self):
        if not self.policy.enabled or self.policy.environment != "staging":
            raise CollectionBlocked("BLOCKED_GEE_EXPORT_DISABLED")

    def _request(self, method, url, **kwargs):
        self._authorized()
        try:
            reply = self.session.request(
                method, url, timeout=(5, 45), allow_redirects=False, **kwargs
            )
        except OSError:
            raise TemporaryExportError("GEE_TRANSPORT_TEMPORARY") from None
        if not 200 <= reply.status_code < 300:
            status = reply.status_code
            reply.close()
            if status in {408, 429} or 500 <= status < 600:
                raise TemporaryExportError("GEE_UPSTREAM_TEMPORARY")
            if status in {401, 403}:
                reason = "BLOCKED_GCS_PERMISSION_REQUIRED" if url.startswith(GCS) else "BLOCKED_GEE_CREDENTIALS_REQUIRED"
                raise CollectionBlocked(reason)
            if status in {404, 412} and url.startswith(GCS):
                raise CollectionBlocked("GCS_GENERATION_UNAVAILABLE")
            if status == 409 and method == "POST":
                raise TemporaryExportError("GEE_SUBMISSION_RECONCILIATION_REQUIRED")
            raise CollectionBlocked("GEE_PROVIDER_REQUEST_REJECTED")
        return reply

    def _json(self, method, url, **kwargs):
        with self._request(method, url, **kwargs) as reply:
            try:
                body = reply.json()
            except ValueError:
                raise CollectionBlocked("GEE_PROVIDER_RESPONSE_INVALID") from None
        if not isinstance(body, dict):
            raise CollectionBlocked("GEE_PROVIDER_RESPONSE_INVALID")
        return body

    def _operations(self) -> list[dict]:
        items = []
        page = None
        for _ in range(MAX_PAGES):
            params = {"pageSize": 100} | ({"pageToken": page} if page else {})
            body = self._json("GET", f"{EE}/{self.parent}/operations", params=params)
            rows = body.get("operations", [])
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise CollectionBlocked("GEE_OPERATIONS_RESPONSE_INVALID")
            items.extend(rows)
            page = body.get("nextPageToken")
            if not page:
                return items
        raise CollectionBlocked("GEE_OPERATION_LIST_LIMIT")

    def active_count(self) -> int:
        return sum(_operation_state(row) in PENDING for row in self._operations())

    def locate(self, description: str) -> str | None:
        matches = [
            checked_operation(self.policy.project, row.get("name"))
            for row in self._operations()
            if row.get("metadata", {}).get("description") == description
        ]
        if len(matches) > 1:
            raise CollectionBlocked("GEE_RECONCILIATION_MULTIPLE_OPERATIONS")
        return matches[0] if matches else None

    def prepare(self, tile: ExportTile):
        self._authorized()
        expression = self.expression_for(tile)
        if not isinstance(expression, dict) or canonical_digest(expression) != tile.expression_sha256:
            raise CollectionBlocked("GEE_EXPRESSION_PIN_MISMATCH")
        self._prepared[tile.expression_sha256] = expression

    def submit(self, tile: ExportTile, prefix: str, request_id: str, description: str) -> str:
        self._authorized()
        self._checked_object_name(prefix + ".tif")
        if not re.fullmatch(r"sdss-[a-f0-9]{48}", request_id) or description != request_id:
            raise CollectionBlocked("GEE_REQUEST_ID_INVALID")
        if tile.expression_sha256 not in self._prepared:
            self.prepare(tile)
        expression = self._prepared.pop(tile.expression_sha256)
        affine_names = ("scaleX", "shearX", "translateX", "shearY", "scaleY", "translateY")
        body = {
            "expression": expression,
            "requestId": request_id,
            "description": description,
            "maxPixels": str(tile.pixels),
            "grid": {
                "crsCode": tile.crs,
                "dimensions": {"width": tile.width, "height": tile.height},
                "affineTransform": dict(zip(affine_names, tile.affine, strict=True)),
            },
            "fileExportOptions": {
                "fileFormat": "GEO_TIFF",
                "cloudStorageDestination": {"bucket": self.policy.bucket, "filenamePrefix": prefix},
                "geoTiffOptions": {
                    "cloudOptimized": True,
                    "tileDimensions": {"width": MAX_TILE_EDGE, "height": MAX_TILE_EDGE},
                    "skipEmptyFiles": False,
                    "noData": {"floatValue": tile.nodata},
                },
            },
        }
        response = self._json("POST", f"{EE}/{self.parent}/image:export", json=body)
        return checked_operation(self.policy.project, response.get("name"))

    def status(self, operation: str) -> str:
        return _operation_state(self._json("GET", f"{EE}/{checked_operation(self.policy.project, operation)}"))

    def cancel(self, operation: str) -> None:
        self._json("POST", f"{EE}/{checked_operation(self.policy.project, operation)}:cancel")

    def _checked_object_name(self, name: str):
        prefix = "/".join(self.policy.prefix)
        key = r"[a-z][a-z0-9_-]{0,63}"
        if not re.fullmatch(rf"{re.escape(prefix)}/{key}/[a-f0-9]{{64}}/[a-f0-9]{{64}}/{key}/raster\.tif", name):
            raise CollectionBlocked("GCS_OBJECT_SCOPE_INVALID")

    def manifest(self, prefix: str) -> GCSObject:
        filename = prefix + ".tif"
        self._checked_object_name(filename)
        listing = self._json(
            "GET", f"{GCS}/b/{self.policy.bucket}/o",
            params={"prefix": prefix, "maxResults": 2, "fields": "items(name,generation,size,crc32c),nextPageToken"},
        )
        items = listing.get("items", [])
        if (listing.get("nextPageToken") or not isinstance(items, list) or len(items) != 1
                or not isinstance(items[0], dict) or items[0].get("name") != filename):
            raise CollectionBlocked("GCS_MANIFEST_INCOMPLETE_OR_UNEXPECTED")
        row = items[0]
        try:
            return GCSObject(
                name=filename, generation=int(row["generation"]), bytes=int(row["size"]), crc32c=row["crc32c"]
            )
        except (ValueError, TypeError, KeyError):
            raise CollectionBlocked("GCS_MANIFEST_INVALID") from None

    def chunks(self, item: GCSObject):
        self._checked_object_name(item.name)
        url = f"{GCS}/b/{self.policy.bucket}/o/{quote(item.name, safe='')}"
        try:
            with self._request(
                "GET", url, params={"alt": "media", "generation": str(item.generation),
                                    "ifGenerationMatch": str(item.generation)},
                headers={"Accept-Encoding": "identity"}, stream=True,
            ) as response:
                if (
                    response.status_code != 200
                    or response.headers.get("Content-Encoding", "identity").lower() != "identity"
                ):
                    raise CollectionBlocked("GCS_RESPONSE_ENCODING_INVALID")
                if response.headers.get("Content-Length", str(item.bytes)) != str(item.bytes):
                    raise CollectionBlocked("GCS_SIZE_MISMATCH")
                if response.headers.get("x-goog-generation", str(item.generation)) != str(item.generation):
                    raise CollectionBlocked("GCS_GENERATION_CHANGED")
                yield from response.iter_content(CHUNK)
        except OSError:
            raise TemporaryExportError("GCS_TRANSPORT_TEMPORARY") from None



def verify_tile(path: Path, tile: ExportTile):
    """Verify the pinned spatial contract before writing an artifact to quarantine."""
    import rasterio
    from rasterio.crs import CRS

    try:
        with rasterio.open(path) as src:
            if (
                src.driver != "GTiff"
                or src.tags(ns="IMAGE_STRUCTURE").get("LAYOUT") != "COG"
                or src.crs != CRS.from_string(tile.crs)
                or tuple(src.transform)[:6] != tile.affine
                or (src.width, src.height, src.count) != (tile.width, tile.height, len(tile.bands))
                or src.dtypes != (tile.dtype,) * len(tile.bands)
                or any(value != tile.nodata for value in src.nodatavals)
                or any(actual and actual != expected for actual, expected in zip(src.descriptions, tile.bands, strict=True))
            ):
                raise CollectionBlocked("GEE_EXPORTED_GRID_QC_FAILED")
    except rasterio.errors.RasterioError:
        raise CollectionBlocked("GEE_EXPORTED_GRID_QC_FAILED") from None


def _crc32c_table():
    # Reflected CRC-32C (Castagnoli), matching GCS's Base64-encoded four-byte checksum.
    for byte in range(256):
        for _ in range(8):
            byte = (byte >> 1) ^ (0x82F63B78 if byte & 1 else 0)
        yield byte


class _PortableCRC32C:
    table = tuple(_crc32c_table())

    def __init__(self):
        self.value = 0xFFFFFFFF

    def update(self, data):
        value = self.value
        for byte in data:
            value = self.table[(value ^ byte) & 0xFF] ^ (value >> 8)
        self.value = value

    def digest(self):
        return (self.value ^ 0xFFFFFFFF).to_bytes(4, "big")


def _crc32c():
    try:
        from google_crc32c import Checksum
    except ImportError:
        return _PortableCRC32C()
    return Checksum()


def _digest_stream(chunks, item: GCSObject, output=None) -> str:
    crc = _crc32c()
    sha = sha256()
    byte_count = 0
    for data in chunks:
        if not data:
            continue
        byte_count += len(data)
        if byte_count > item.bytes:
            raise CollectionBlocked("GCS_SIZE_MISMATCH")
        crc.update(data)
        sha.update(data)
        if output is not None:
            output.write(data)
    if byte_count != item.bytes:
        raise CollectionBlocked("GCS_SIZE_MISMATCH")
    if base64.b64encode(crc.digest()).decode() != item.crc32c:
        raise CollectionBlocked("GCS_CRC32C_MISMATCH")
    return sha.hexdigest()


def check_export_authority(
    policy: ExportPolicy, plan: ExportPlan, approval: ExportApproval, *,
    now: datetime, cancel: bool = False, allow_disabled: bool = False,
):
    if not allow_disabled and (not policy.enabled or policy.environment != "staging"):
        raise CollectionBlocked("BLOCKED_GEE_EXPORT_DISABLED")
    if any(value is not True for value in (approval.cost_approved, approval.rights_approved, approval.gcs_approved)):
        raise CollectionBlocked("BLOCKED_GEE_EXPORT_APPROVAL_REQUIRED")
    if (
        not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", plan.institution)
        or approval.institution != plan.institution
        or approval.plan_sha256 != plan.digest
        or policy.destination_sha256 != plan.destination_sha256
    ):
        raise CollectionBlocked("GEE_APPROVAL_SCOPE_MISMATCH")
    if (
        approval.expires_at.tzinfo is None or approval.expires_at.utcoffset() is None
        or (approval.expires_at <= now and not cancel)
    ):
        raise CollectionBlocked("GEE_APPROVAL_EXPIRED")
    if (
        len(plan.tiles) > min(policy.max_tiles, approval.max_tiles)
        or sum(tile.pixels for tile in plan.tiles) > min(policy.max_pixels, approval.max_pixels)
        or sum(tile.estimated_bytes for tile in plan.tiles) > min(policy.max_bytes, approval.max_bytes)
    ):
        raise CollectionBlocked("GEE_APPROVED_BUDGET_EXCEEDED")


class GEEExportWorker:
    """Individually checkpoint submission, operation and generation under the existing worker lock."""

    def __init__(
        self, workspace, policy: ExportPolicy, provider: ExportProvider, object_store, *,
        validator=verify_tile, clock=lambda: datetime.now(timezone.utc), retry_limit=4,
    ):
        if type(retry_limit) is not int or not 0 <= retry_limit <= 8:
            raise ValueError("invalid retry limit")
        self.workspace = Path(workspace).resolve()
        self.policy = policy
        self.provider = provider
        self.object_store = object_store
        self.validator = validator
        self.clock = clock
        self.retry_limit = retry_limit

    def _directory(self, plan: ExportPlan) -> Path:
        location = self.workspace / plan.institution / plan.digest
        if location.resolve() != location:
            raise CollectionBlocked("GEE_WORKSPACE_PATH_INVALID")
        return location

    def _object_prefix(self, plan: ExportPlan, approval: ExportApproval, tile: ExportTile) -> str:
        return "/".join((*self.policy.prefix, plan.institution, plan.digest, approval.revision, tile.key, "raster"))

    def _key(self, plan: ExportPlan, approval: ExportApproval, tile: ExportTile):
        return "sdss-" + canonical_digest([plan.institution, plan.digest, approval.revision, tile.key])[:48]

    def step(self, plan: ExportPlan, approval: ExportApproval, *, pause: bool = False, cancel: bool = False):
        """Perform at most one tile stage. The caller owns authorization and job scheduling."""
        check_export_authority(self.policy, plan, approval, now=self.clock(), cancel=cancel)
        directory = self._directory(plan)
        state_path = directory / "batch-export.json"
        for name in ("batch-export.json", "batch-export.lock"):
            if (directory / name).is_symlink():
                raise CollectionBlocked("GEE_WORKSPACE_PATH_INVALID")
        with worker_lock(directory / "batch-export.lock"):
            scope = {"plan_sha256": plan.digest, "institution": plan.institution,
                     "approval_revision": approval.revision, "approval_sha256": canonical_digest(approval.model_dump(mode="json"))}
            if state_path.exists():
                state = read_json(state_path.read_bytes())
                if any(state.get(key) != value for key, value in scope.items()):
                    raise CollectionBlocked("GEE_CHECKPOINT_SCOPE_CHANGED")
            else:
                state = scope | {"state": "QUEUED", "reserved_transfer_bytes": 0,
                                 "tiles": {tile.key: {} for tile in plan.tiles}}

            def persist():
                state["updated_at"] = self.clock().astimezone(timezone.utc).isoformat()
                checkpoint(state_path, encode(state))

            if state["state"] in {"CANCELLED", "EXPORT_COMPLETED_AFTER_CANCEL", "INGESTED_QUARANTINE"}:
                return state
            if not cancel and (state["state"] == "FAILED" or state.get("blocker") == "GEE_MANUAL_RECONCILIATION_REQUIRED"):
                return state
            if cancel and not state.get("cancel_requested"):
                state["cancel_requested"] = True
                state["state"] = "CANCEL_REQUESTED"
                persist()
            if pause and not state.get("cancel_requested"):
                state["state"] = "PAUSED_AFTER_CHECKPOINT"
                persist()
                return state

            now = self.clock().timestamp()
            if not cancel and state.get("retry_at", 0) > now:
                return state

            tile = next((tile for tile in plan.tiles if not state["tiles"][tile.key].get("quarantine")), None)
            if tile is None:
                state.update(state="INGESTED_QUARANTINE", blocker=None)
                persist()
                return state

            entry = state["tiles"][tile.key]
            try:
                self._advance(plan, approval, tile, directory, state, entry, persist)
            except TemporaryExportError as error:
                entry["failures"] = entry.get("failures", 0) + 1
                state["blocker"] = str(error)
                if state.get("cancel_requested"):
                    state["state"] = "CANCEL_REQUESTED"
                elif entry.get("submission_started") and not entry.get("operation"):
                    state["state"] = "EXPORT_RECONCILIATION_REQUIRED"
                else:
                    state["state"] = "RETRY_PENDING" if entry["failures"] <= self.retry_limit else "FAILED"
                if entry["failures"] > self.retry_limit and state["state"] != "FAILED":
                    state["blocker"] = "GEE_MANUAL_RECONCILIATION_REQUIRED"
                state["retry_at"] = now + min(300, 30 * (2 ** min(entry["failures"] - 1, 4)))
            except CollectionBlocked as error:
                if str(error) == "COLLECTION_WORKER_ALREADY_RUNNING" and not entry.get("submission_started"):
                    state["state"] = "QUEUED"
                elif state.get("cancel_requested"):
                    state["state"] = "CANCEL_REQUESTED"
                elif entry.get("submission_started") and not entry.get("operation"):
                    state["state"] = "EXPORT_RECONCILIATION_REQUIRED"
                else:
                    state["state"] = "FAILED"
                state["blocker"] = str(error)
            else:
                entry["failures"] = 0
                state.pop("retry_at", None)
            persist()
            return state

    def _advance(self, plan, approval, tile, directory, state, entry, persist):
        prefix = self._object_prefix(plan, approval, tile)
        request_id = self._key(plan, approval, tile)
        if not entry.get("operation") and entry.get("submission_started"):
            found = self.provider.locate(request_id)
            if not found:
                raise TemporaryExportError("GEE_OPERATION_NOT_CONFIRMED")
            entry["operation"] = checked_operation(self.policy.project, found)
            persist()

        if state.get("cancel_requested"):
            self._cancel(entry, state)
            return

        if not entry.get("operation"):
            project_lock = self.workspace / (self.policy.project + "-dispatch.lock")
            if project_lock.is_symlink():
                raise CollectionBlocked("GEE_WORKSPACE_PATH_INVALID")
            with worker_lock(project_lock):
                ledger = self.workspace / (self.policy.project + "-dispatch.json")
                reservations = self._active_reservations(ledger)
                # Count unresolved and locally tracked submissions even when listing lags.
                if self.provider.active_count() + len(reservations) >= self.policy.max_concurrent_tasks:
                    state.update(state="QUEUED", blocker="GEE_CONCURRENCY_BUDGET_REACHED")
                    return
                prepare = getattr(self.provider, "prepare", None)
                if prepare is not None:
                    prepare(tile)
                entry.update(submission_started=True, request_id=request_id)
                state.update(state="SUBMITTING", blocker=None)
                persist()
                reservations[request_id] = None
                checkpoint(ledger, encode(reservations))
                operation = self.provider.submit(tile, prefix, request_id, request_id)
                entry["operation"] = checked_operation(self.policy.project, operation)
                reservations[request_id] = entry["operation"]
                checkpoint(ledger, encode(reservations))
            state["state"] = "GEE_RUNNING"
            return

        operation = checked_operation(self.policy.project, entry["operation"])
        if not entry.get("exported"):
            status = self.provider.status(operation)
            entry["provider_state"] = status
            if status in PENDING:
                state.update(state="GEE_RUNNING", blocker=None)
            elif status == "SUCCEEDED":
                entry["exported"] = True
                state.update(state="EXPORTED", blocker=None)
            elif status in {"FAILED", "CANCELLED"}:
                state.update(state=status, blocker="GEE_PROVIDER_" + status)
            else:
                raise CollectionBlocked("GEE_OPERATION_STATE_UNKNOWN")
            return

        if "gcs" not in entry:
            item = self.provider.manifest(prefix)
            if item.name != prefix + ".tif":
                raise CollectionBlocked("GCS_OBJECT_SCOPE_INVALID")
            entry["gcs"] = item.model_dump()
            persist()
        item = GCSObject.model_validate(entry["gcs"])
        if item.name != prefix + ".tif":
            raise CollectionBlocked("GCS_OBJECT_SCOPE_INVALID")
        name = directory / (tile.key + ".tif")
        if name.is_symlink():
            raise CollectionBlocked("GEE_WORKSPACE_PATH_INVALID")
        if name.exists():
            with name.open("rb") as stream:
                digest = _digest_stream(iter(lambda: stream.read(CHUNK), b""), item)
            self.validator(name, tile)
        else:
            if state["reserved_transfer_bytes"] + item.bytes > min(self.policy.max_bytes, approval.max_bytes):
                raise CollectionBlocked("GCS_TRANSFER_BUDGET_EXCEEDED")
            state["reserved_transfer_bytes"] += item.bytes
            state.update(state="TRANSFERRING", blocker=None)
            persist()
            digest = self._transfer(name, item, tile)

        self.object_store.put(plan.institution, name, digest, item.bytes)
        # ObjectStore.put verifies checksum and bytes by reading the stored object back.
        entry["quarantine"] = {
            "artifact_class": plan.artifact_class, "tier": "STAGING",
            "sha256": digest, "bytes": item.bytes, "generation": item.generation,
        }
        stage = "INGESTED_QUARANTINE" if all(row.get("quarantine") for row in state["tiles"].values()) else "QUEUED"
        state.update(state=stage, blocker=None)

    def _active_reservations(self, ledger):
        if ledger.is_symlink():
            raise CollectionBlocked("GEE_WORKSPACE_PATH_INVALID")
        if not ledger.is_file():
            return {}
        reservations = read_json(ledger.read_bytes())
        if not isinstance(reservations, dict) or len(reservations) > 8:
            raise CollectionBlocked("GEE_DISPATCH_LEDGER_INVALID")
        active = {}
        for request_id, operation in reservations.items():
            if not re.fullmatch(r"sdss-[a-f0-9]{48}", request_id):
                raise CollectionBlocked("GEE_DISPATCH_LEDGER_INVALID")
            operation = operation or self.provider.locate(request_id)
            if operation is None:
                active[request_id] = None
                continue
            phase = self.provider.status(checked_operation(self.policy.project, operation))
            if phase in PENDING:
                active[request_id] = operation
            elif phase not in TERMINAL:
                raise CollectionBlocked("GEE_OPERATION_STATE_UNKNOWN")
        if active != reservations:
            checkpoint(ledger, encode(active))
        return active

    def _cancel(self, entry, state):
        if not entry.get("operation"):
            state.update(state="CANCELLED", blocker=None)
            return
        operation = checked_operation(self.policy.project, entry["operation"])
        status = self.provider.status(operation)
        entry["provider_state"] = status
        if status in {"CANCELLED", "SUCCEEDED", "FAILED"}:
            terminal = {"SUCCEEDED": "EXPORT_COMPLETED_AFTER_CANCEL", "FAILED": "FAILED"}
            state.update(state=terminal.get(status, "CANCELLED"), blocker=None)
        elif status in PENDING:
            state.update(state="CANCEL_REQUESTED", blocker=None)
            if not entry.get("cancel_sent") and status not in {"CANCELLING", "CANCEL_REQUESTED"}:
                self.provider.cancel(operation)
                entry["cancel_sent"] = True
        else:
            raise CollectionBlocked("GEE_OPERATION_STATE_UNKNOWN")

    def _transfer(self, name, item, tile):
        with tempfile.NamedTemporaryFile(dir=name.parent, suffix=".tif", delete=False) as stream:
            partial = Path(stream.name)
            try:
                digest = _digest_stream(self.provider.chunks(item), item, stream)
                stream.flush()
                os.fsync(stream.fileno())
                stream.close()
                self.validator(partial, tile)
                os.link(partial, name)
            finally:
                stream.close()
                partial.unlink(missing_ok=True)
        return digest
