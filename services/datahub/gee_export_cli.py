"""Manual review and one-step execution for the approved Banten GEE export worker."""

from __future__ import annotations

import argparse
import json
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from services.storage.objects import ObjectStore

from .collection_pipeline import PLAN_ID, Collection
from .collection_sources import CollectionBlocked, canonical_digest
from .earth_engine_collector import AFFINE, metadata, native_windows, profile_for
from .earth_engine_profiles import PROFILES
from .gee_export import (
    MAX_BATCH_TILES,
    MAX_TILE_EDGE,
    ExportApproval,
    ExportPlan,
    ExportPolicy,
    ExportTile,
    GEEExportWorker,
    GoogleExportProvider,
    check_export_authority,
)

NATIVE_PROFILES = {"gee-sentinel-2-l2a", "gee-landsat-8-sr", "gee-landsat-9-sr"}
NATIVE_RECIPE = "native-optical-extract-v1"
RECIPE = {
    "id": NATIVE_RECIPE,
    "contract": "source-scaled-integer-dn",
    "operation": "Image.load → Image.select → Image.toInt32",
    "nodata": -1,
    "qa_policy": "native-dn-qa-retained",
}
MAX_CONFIG_BYTES = 64 * 1024
Scope = Literal["review", "status", "step"]


@dataclass(frozen=True)
class PreparedExport:
    plan: ExportPlan
    asset: str
    updated_at: str
    acquired: str
    bbox: tuple[float, float, float, float]
    groups: list[dict]
    expressions: dict[str, dict]


def _node(name, **arguments):
    return {"functionInvocationValue": {"functionName": name, "arguments": arguments}}


def _native_expression(asset: str, bands: list[str]):
    image = _node("Image.load", id={"constantValue": asset})
    selection = _node("Image.select", input=image, bandSelectors={"constantValue": bands})
    return {"result": "0", "values": {"0": _node("Image.toInt32", value=selection)}}


def _server_document(root: Path, relative: Path, model, missing: str):
    path = root / relative
    if path.resolve() != path or not path.is_file():
        raise CollectionBlocked(missing)
    try:
        with path.open("rb") as stream:
            body = stream.read(MAX_CONFIG_BYTES + 1)
        if len(body) > MAX_CONFIG_BYTES:
            raise CollectionBlocked("GEE_AUTHORITY_DOCUMENT_TOO_LARGE")
        return model.model_validate_json(body)
    except (OSError, ValidationError):
        raise CollectionBlocked("GEE_AUTHORITY_DOCUMENT_INVALID") from None


def _read_policies(environ):
    if not environ.get("SDSS_GEE_AUTHORITY_DIR"):
        raise CollectionBlocked("BLOCKED_GEE_POLICY_REQUIRED")
    authority = Path(environ["SDSS_GEE_AUTHORITY_DIR"]).absolute()
    if authority.resolve() != authority:
        raise CollectionBlocked("BLOCKED_GEE_POLICY_REQUIRED")
    policy = _server_document(authority, Path("policy.json"), ExportPolicy, "BLOCKED_GEE_POLICY_REQUIRED")
    return authority, policy


def _timestamp(value):
    if not isinstance(value, str):
        raise CollectionBlocked("GEE_SOURCE_VERSION_REQUIRED")
    try:
        result = datetime.fromisoformat(value)
        if result.tzinfo is not None:
            return result.astimezone(timezone.utc)
    except ValueError:
        pass
    raise CollectionBlocked("GEE_SOURCE_VERSION_REQUIRED")


def _load_source(collection, collection_plan_id, index):
    if (collection.directory(collection_plan_id) / "plan.json").is_symlink():
        raise CollectionBlocked("GEE_COLLECTION_PLAN_PATH_INVALID")
    _, source = collection.load(collection_plan_id)
    if source.get("status") != "PLAN_READY" or source.get("region") != "banten":
        raise CollectionBlocked("GEE_COLLECTION_PLAN_NOT_ELIGIBLE")
    polygon, boundary_sha = collection.polygon("banten", source["boundary_sha256"])
    profile_id = source["source"]["id"]
    if profile_id not in NATIVE_PROFILES or source["source"].get("profile") != PROFILES[profile_id].summary():
        raise CollectionBlocked("BLOCKED_GEE_RECIPE_UNAVAILABLE")
    if not 1 <= index <= len(source["selected"]):
        raise CollectionBlocked("GEE_SCENE_INDEX_INVALID")
    item = source["selected"][index - 1]
    asset = item.get("id", "")
    prefix = PROFILES[profile_id].asset
    if not re.fullmatch(re.escape(prefix) + r"/[A-Za-z0-9_-]{1,100}", asset):
        raise CollectionBlocked("GEE_ASSET_OUTSIDE_NATIVE_PROFILE")
    stamp = _timestamp(item.get("acquired"))
    _timestamp(item.get("updated_at"))
    start, end = date.fromisoformat(source["start"]), date.fromisoformat(source["end"])
    if not start <= stamp.date() <= end:
        raise CollectionBlocked("GEE_SCENE_OUTSIDE_APPROVED_TIME")
    bbox = item.get("sample_bbox") or source["source"].get("sample_bbox")
    from shapely.geometry import box

    if (not isinstance(bbox, list) or len(bbox) != 4 or bbox[0] >= bbox[2] or bbox[1] >= bbox[3]
            or not polygon.covers(box(*bbox))):
        raise CollectionBlocked("GEE_REQUESTED_WINDOW_OUTSIDE_ONEMAP")
    groups = item.get("window_groups")
    if not isinstance(groups, list) or not 1 <= len(groups) <= MAX_BATCH_TILES:
        raise CollectionBlocked("GEE_SOURCE_WINDOW_GROUPS_REQUIRED")
    return source, polygon, boundary_sha, profile_id, item, stamp.date(), tuple(bbox), groups


def prepare(collection, collection_plan_id, index, institution, policy) -> PreparedExport:
    from rasterio.warp import transform_bounds
    from shapely.geometry import box

    source, polygon, boundary_sha, profile_id, item, acquired, bbox, groups = _load_source(
        collection, collection_plan_id, index
    )
    tiles, expressions, found_bands = [], {}, []
    for number, group in enumerate(groups, 1):
        names, grid = group["bands"], group["grid"]
        if any(value != "INT" for value in group["precisions"]) or len(group["precisions"]) != len(names):
            raise CollectionBlocked("GEE_NATIVE_OPTICAL_INTEGER_REQUIRED")
        expression = _native_expression(item["id"], names)
        dimensions = grid["dimensions"]
        tile = ExportTile(
            key=f"group-{number:02d}", expression_sha256=canonical_digest(expression), crs=grid["crsCode"],
            affine=tuple(float(grid["affineTransform"][name]) for name in AFFINE),
            width=dimensions["width"], height=dimensions["height"], bands=tuple(names),
            dtype="int32", nodata=-1.0,
        )
        a, _, x, _, e, y = tile.affine
        bounds = (x, y + e * tile.height, x + a * tile.width, y)
        west, south, east, north = transform_bounds(tile.crs, "EPSG:4326", *bounds, densify_pts=21)
        if tile.crs != "EPSG:32748" or not polygon.covers(box(west, south, east, north)):
            raise CollectionBlocked("GEE_SNAPPED_GRID_OUTSIDE_ONEMAP")
        tiles.append(tile)
        found_bands.extend(names)
        expressions[tile.key] = expression
    profile = PROFILES[profile_id]
    if sorted(found_bands) != sorted(profile.bands):
        raise CollectionBlocked("GEE_NATIVE_PROFILE_BANDS_MISMATCH")
    plan = ExportPlan(
        institution=institution, region="banten", source=profile_id,
        source_config_sha256=canonical_digest([collection_plan_id, source["source"]]),
        scene_manifest_sha256=canonical_digest(item), boundary_sha256=boundary_sha, start=acquired,
        end_exclusive=acquired + timedelta(days=1), recipe=NATIVE_RECIPE, recipe_sha256=canonical_digest(RECIPE),
        qa_policy="native-dn-qa-retained", artifact_class="GEE_NATIVE_EXTRACT",
        destination_sha256=policy.destination_sha256, tiles=tuple(tiles),
    )
    return PreparedExport(plan, item["id"], item["updated_at"], item["acquired"], bbox, groups, expressions)


def _read_state(workspace, plan, approval):
    state_file = workspace / plan.institution / plan.digest / "batch-export.json"
    if state_file.resolve() != state_file:
        raise CollectionBlocked("GEE_WORKSPACE_PATH_INVALID")
    if not state_file.is_file():
        return {"status": "READY_FOR_MANUAL_STEP"}
    try:
        with state_file.open("rb") as stream:
            body = stream.read(MAX_CONFIG_BYTES + 1)
        document = json.loads(body)
    except (OSError, ValueError):
        raise CollectionBlocked("GEE_CHECKPOINT_INVALID") from None
    if (
        len(body) > MAX_CONFIG_BYTES or not isinstance(document, dict)
        or document.get("institution") != plan.institution
        or document.get("plan_sha256") != plan.digest
        or document.get("approval_revision") != approval.revision
        or document.get("approval_sha256") != canonical_digest(approval.model_dump(mode="json"))
    ):
        raise CollectionBlocked("GEE_CHECKPOINT_SCOPE_CHANGED")
    return _summary(document)


def _summary(document):
    return {
        "status": document["state"], "reason": document.get("blocker"),
        "quarantined_count": sum(bool(tile.get("quarantine")) for tile in document["tiles"].values()),
        "reserved_transfer_bytes": document["reserved_transfer_bytes"],
    }


@contextmanager
def google_provider(prepared: PreparedExport, policy: ExportPolicy):
    try:
        import google.auth
        from google.auth.exceptions import GoogleAuthError
        from google.auth.transport.requests import AuthorizedSession
    except ImportError:
        raise CollectionBlocked("BLOCKED_GEE_CREDENTIALS_REQUIRED") from None

    try:
        credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"], quota_project_id=policy.project
        )
        with AuthorizedSession(credentials) as authorized:
            def expression_for(tile):
                profile = profile_for(prepared.plan.source)
                actual, _ = metadata(authorized, policy.project, prepared.asset, profile.asset)
                if (
                    actual.get("type") != "IMAGE" or actual.get("startTime") != prepared.acquired
                    or actual.get("updateTime") != prepared.updated_at
                    or native_windows(actual, profile, prepared.bbox, edge=MAX_TILE_EDGE) != prepared.groups
                ):
                    raise CollectionBlocked("GEE_SOURCE_SCENE_CHANGED_REPLAN_REQUIRED")
                return prepared.expressions[tile.key]

            yield GoogleExportProvider(authorized, policy, expression_for)
    except GoogleAuthError:
        raise CollectionBlocked("BLOCKED_GEE_CREDENTIALS_REQUIRED") from None


def run(
    mode: Scope, plan_id, index=1, *, pause=False, cancel=False, environ=None,
    provider_factory=google_provider, store_factory=ObjectStore.from_env,
):
    env = os.environ if environ is None else environ
    command = {"mode": mode, "automatic_schedule": False, "dataset_registered": False}
    if mode not in {"review", "status", "step"} or (mode != "step" and (pause or cancel)) or (pause and cancel):
        return command | {"status": "BLOCKED", "reason": "GEE_EXPLICIT_STEP_REQUIRED", "external_access": False}
    if mode == "step" and not (env.get("SDSS_GEE_ENABLED") == "true" and env.get("SDSS_GEE_EXECUTION_ENV") == "staging"):
        return command | {"status": "BLOCKED", "reason": "BLOCKED_GEE_EXPORT_DISABLED", "external_access": False}
    if not plan_id or not PLAN_ID.fullmatch(plan_id):
        return command | {"status": "BLOCKED", "reason": "GEE_COLLECTION_PLAN_ID_REQUIRED", "external_access": False}
    external = False
    try:
        authority, policy = _read_policies(env)
        institution = env.get("SDSS_STORAGE_INSTITUTION", "")
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", institution):
            raise CollectionBlocked("BLOCKED_GEE_INSTITUTION_REQUIRED")
        provided_workspace = env.get("SDSS_GEE_EXPORT_WORKSPACE")
        if not provided_workspace:
            raise CollectionBlocked("BLOCKED_GEE_EXPORT_WORKSPACE_REQUIRED")
        workspace = Path(provided_workspace).absolute()
        if workspace.resolve() != workspace or workspace.is_relative_to(authority) or authority.is_relative_to(workspace):
            raise CollectionBlocked("GEE_APPROVAL_AND_WORKSPACE_MUST_BE_SEPARATE")
        collection = Collection(env.get("SDSS_ROOT", Path.cwd()), env.get("SDSS_DATAHUB_WORKSPACE"))
        prepared = prepare(collection, plan_id, index, institution, policy)
        plan = prepared.plan
        command |= {
            "collection_plan_id": plan_id, "export_plan_sha256": plan.digest, "source": plan.source,
            "region": plan.region, "recipe": plan.recipe, "tile_count": len(plan.tiles),
            "estimated_array_bytes": sum(tile.estimated_bytes for tile in plan.tiles),
        }
        try:
            approval = _server_document(
                authority, Path("approvals") / institution / (plan.digest + ".json"),
                ExportApproval, "BLOCKED_GEE_EXPORT_APPROVAL_REQUIRED",
            )
        except CollectionBlocked as error:
            if mode == "review" and str(error) == "BLOCKED_GEE_EXPORT_APPROVAL_REQUIRED":
                return command | {"status": "WAITING_APPROVAL", "external_access": False}
            raise
        check_export_authority(
            policy, plan, approval, now=datetime.now(timezone.utc), cancel=cancel,
            allow_disabled=mode in {"review", "status"},
        )
        if mode in {"review", "status"}:
            return command | _read_state(workspace, plan, approval) | {"external_access": False}
        if pause:
            # A pause is a local checkpoint action and does not touch credentials or providers.
            worker = GEEExportWorker(workspace, policy, None, None)
            return command | _summary(worker.step(plan, approval, pause=True)) | {"external_access": False}
        if env.get("SDSS_GEE_GCS_BUCKET") != policy.bucket:
            raise CollectionBlocked("BLOCKED_GCS_BUCKET_POLICY_MISMATCH")
        if not env.get("SDSS_STORAGE_BUCKET"):
            raise CollectionBlocked("BLOCKED_GEE_QUARANTINE_STORAGE_REQUIRED")
        external = True
        with provider_factory(prepared, policy) as provider:
            worker = GEEExportWorker(workspace, policy, provider, store_factory())
            return command | _summary(worker.step(plan, approval, cancel=cancel)) | {"external_access": external}
    except CollectionBlocked as error:
        return command | {"status": "BLOCKED", "reason": str(error), "external_access": external}
    except (ValueError, TypeError, KeyError, OSError):
        return command | {"status": "BLOCKED", "reason": "GEE_EXPORT_INPUT_OR_CONFIGURATION_INVALID",
                          "external_access": external}
    except Exception:
        if not external:
            raise
        return command | {"status": "BLOCKED", "reason": "GEE_EXPORT_TRANSPORT_UNAVAILABLE",
                          "external_access": external}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("review", "status", "step"), nargs="?", default="review")
    parser.add_argument("--collection-plan-id", help="Existing immutable Collection plan identifier")
    parser.add_argument("--scene-index", type=int, default=1)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--pause", action="store_true")
    actions.add_argument("--cancel", action="store_true")
    args = parser.parse_args()
    if args.mode != "step" and (args.pause or args.cancel):
        parser.error("pause and cancel require explicit step")
    result = run(args.mode, args.collection_plan_id, args.scene_index, pause=args.pause, cancel=args.cancel)
    print(json.dumps(result, ensure_ascii=False))
    return int(result["status"] in {"BLOCKED", "FAILED"})


if __name__ == "__main__":
    raise SystemExit(main())
