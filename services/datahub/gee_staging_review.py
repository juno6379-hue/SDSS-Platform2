"""Verify and register an explicitly approved Processor result in staging."""

import argparse
import json
import os
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from services.datahub.collection_pipeline import pin
from services.datahub.collection_sources import canonical_digest
from services.datahub.gee_processor import ProcessedInput, verify_processed
from services.datahub.gee_workflow import OPTICAL, ProcessorBlocked, processor_plan
from services.lcluc.annual_inputs import Pin
from services.storage.objects import ObjectStore
from services.storage.store import LineageStore

Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class StagingApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    environment: Literal["staging"]
    purpose: Literal["GEE_PROCESSOR_PRIVATE_REVIEW"]
    institution: str = Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")
    processor_plan_id: Digest
    source_dataset_id: str = Field(pattern=r"^datahub-[a-f0-9]{64}$")
    manifest_sha256: Digest
    expires_at: datetime
    max_bytes: int = Field(strict=True, gt=0, le=200 * 1024**2)
    reference: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{5,119}$")


def checked_inputs(receipt_path, manifest, plan):
    raw = receipt_path.read_bytes()
    source_receipt = json.loads(raw)
    pins = {
        f"{kind}-{name.lower()}": {"sha256": item["sha256"], "bytes": item["bytes"]}
        for kind, key in (("raw", "raw_assets"), ("standard", "standard_assets"))
        for name, item in source_receipt[key].items()
    }
    if (source_receipt.get("status") not in {"STAGING_VALIDATED", "REGISTERED_PRIVATE"}
            or manifest.source_receipt_sha256 != sha256(raw).hexdigest()
            or canonical_digest(pins) != plan["input_pins_sha256"]
            or "datahub-" + manifest.source_plan_id != plan["dataset_id"]
            or source_receipt["boundary_sha256"] != plan["boundary_sha256"]
            or source_receipt["source"]["id"] != plan["source_id"]
            or manifest.source_support_sha256 != source_receipt["qc"]["baseline_support_sha256"]
            or manifest.boundary_sha256 != plan["boundary_sha256"]):
        raise ProcessorBlocked("PROCESSOR_REGISTERED_INPUT_PIN_MISMATCH")


def register_review(store, objects, folder, input_receipt, approval, *, now=None):
    current = now or datetime.now(timezone.utc)
    if approval.expires_at.tzinfo is None or approval.expires_at <= current:
        raise ProcessorBlocked("PROCESSOR_REVIEW_APPROVAL_EXPIRED")
    folder = folder.resolve()
    receipt = verify_processed(folder, folder.name)
    manifest_path = Pin.model_validate(receipt["manifest"]).local(folder)
    manifest = ProcessedInput.model_validate_json(manifest_path.read_bytes())
    qc = receipt["qc"]
    resolutions = {tile.grid.pixel_m for tile in manifest.tiles}
    counts = {
        key: sum(getattr(tile, key) for tile in manifest.tiles)
        for key in ("inside_cells", "physical_cells", "valid_cells", "valid_cells_in_prior_gap")
    }
    if (qc["status"] != "PASS_TILE_SCOPE" or receipt["evidence_level"] != "VERIFIED_REAL"
            or resolutions != {receipt["grid_m"]} or any(qc[key] != value for key, value in counts.items())
            or not 0 < counts["valid_cells"] <= counts["physical_cells"] <= counts["inside_cells"]
            or qc.get("independent_accuracy") is not None):
        raise ProcessorBlocked("PROCESSOR_REVIEW_QC_REQUIRED")
    with store.transaction(approval.institution) as tx:
        plan = processor_plan(tx, approval.source_dataset_id, receipt["grid_m"])
        if (plan["plan_id"] != approval.processor_plan_id or receipt["manifest"]["sha256"] != approval.manifest_sha256
                or receipt["recipe"]["code_sha256"] != plan["recipe"]["code_sha256"]
                or manifest.recipe_sha256 != receipt["recipe"]["sha256"]
                or manifest.sensor != OPTICAL[plan["source_id"]]):
            raise ProcessorBlocked("PROCESSOR_REVIEW_APPROVAL_SCOPE_MISMATCH")
        footprint = tx.get_node("dataset", approval.source_dataset_id)["coverage"]
    checked_inputs(input_receipt, manifest, plan)
    # The source receipt has raw paths and stays in the collection workspace.
    local_pins = {"processor-manifest": Pin.model_validate(receipt["manifest"]),
                  "processor-receipt": Pin.model_validate(pin(folder / "receipt.json", folder))}
    for tile in manifest.tiles:
        for role, item in tile.assets.items():
            local_pins[f"{tile.tile}-{role}"] = item
    resolved = {role: (item.local(folder), item) for role, item in local_pins.items()}
    if sum(item.bytes for _, item in resolved.values()) > approval.max_bytes:
        raise ProcessorBlocked("PROCESSOR_REVIEW_BYTE_LIMIT")
    for path, item in resolved.values():
        objects.put(approval.institution, path, item.sha256, item.bytes)
    job_id, result_id = "gee-job-" + plan["plan_id"], "gee-result-" + plan["plan_id"]
    result = {
        "schema": "sdss-gee-staging-result/1", "dataset_id": plan["dataset_id"], "job_id": job_id,
        "result_id": result_id, "processor_plan_id": plan["plan_id"], "sensor": manifest.sensor,
        "year": manifest.year, "grid_m": receipt["grid_m"], "qc_status": qc["status"],
        "support": counts, "evidence_level": "VERIFIED_REAL", "access": "PRIVATE",
        "publication_state": "PENDING_REVIEW",
        "artifacts": [{"purpose": role, "sha256": item.sha256, "bytes": item.bytes}
                      for role, item in sorted(local_pins.items())],
    }
    job = {"schema": "sdss-gee-staging-process-job/1", "plan": plan, "approval_reference": approval.reference,
           "processed_manifest_sha256": approval.manifest_sha256, "status": "VERIFIED_STAGING",
           "result_id": result_id, "access": "PRIVATE", "publication_state": "PENDING_REVIEW"}
    with store.transaction(approval.institution) as tx:
        locked = processor_plan(tx, approval.source_dataset_id, receipt["grid_m"])
        if locked != plan:
            raise ProcessorBlocked("PROCESSOR_REGISTERED_INPUT_CHANGED")
        tx.put_node("job", job_id, canonical_digest(job), job, footprint)
        tx.put_node("result", result_id, canonical_digest(result), result, footprint)
        tx.link("dataset", plan["dataset_id"], "job", job_id)
        tx.link("job", job_id, "result", result_id)
        for role, item in local_pins.items():
            tx.bind_asset("result", result_id, role, item.sha256, item.bytes)
        if tx.get_node("result", result_id) is None:
            raise ProcessorBlocked("PROCESSOR_LAKE_READBACK_FAILED")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("source_receipt", type=Path)
    parser.add_argument("--approval-file", required=True, type=Path)
    args = parser.parse_args()
    if os.getenv("SDSS_GEE_WRITE_ENVIRONMENT") != "staging":
        raise SystemExit("PROCESSOR_STAGING_WRITE_DISABLED")
    approval = StagingApproval.model_validate_json(args.approval_file.read_bytes())
    if approval.institution != os.getenv("SDSS_STORAGE_INSTITUTION"):
        raise SystemExit("PROCESSOR_REVIEW_INSTITUTION_MISMATCH")
    result = register_review(LineageStore(os.environ["SDSS_STORAGE_DSN"]), ObjectStore.from_env(),
                             args.folder, args.source_receipt, approval)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
