"""Bind the exact-scene comparison report to its approved GEE and STAC assets."""

import argparse
import json
import os
from datetime import datetime, timezone
from hashlib import sha256
from math import isfinite
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from services.datahub.banten_gap_review import BOUNDARY, Digest
from services.datahub.collection_sources import canonical_digest
from services.storage.objects import ObjectStore
from services.storage.store import LineageStore, StorageError

SCHEMA = "sdss-banten-same-scene-review/1"
SOURCE_SCHEMA = "sdss-banten-same-scene-comparison/1"
GROUPS = {"B2": "g01", "B3": "g01", "B4": "g01", "B8": "g01",
          "B11": "g02", "B12": "g02", "SCL": "g02"}


class ComparisonApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    environment: Literal["staging"]
    purpose: Literal["BANTEN_SAME_SCENE_PRIVATE_AUDIT"]
    institution: str = Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")
    report_sha256: Digest
    expires_at: datetime
    max_bytes: int = Field(strict=True, gt=0, le=2 * 1024**2)


def _pins(report, files, root):
    pins = {"comparison-report": {"sha256": sha256(files["comparison-report"].read_bytes()).hexdigest(),
                                  "bytes": files["comparison-report"].stat().st_size}}
    files["stac-metadata"] = root / "stac-item.json"
    pins["stac-metadata"] = {"sha256": report["identity"]["stac_metadata_sha256"],
                             "bytes": files["stac-metadata"].stat().st_size}
    for band in GROUPS:
        blob = report["stac_bands"][band]["window_data"]
        path = root / (band + ".tif")
        if blob["path"] != path.name or path.resolve().parent != root:
            raise StorageError("BANTEN_B3_UNSAFE_CLIP_PATH")
        role = "stac-" + band.lower()
        files[role] = path
        pins[role] = {"sha256": blob["sha256"], "bytes": blob["bytes"]}
    return pins


def _source(tx, dataset, report):
    node = tx.get_node("dataset", dataset)
    if node is None or not node["coverage"] or node["document"].get("boundary_sha256") != BOUNDARY:
        raise StorageError("BANTEN_B3_GEE_DATASET_REQUIRED")
    for band, group in GROUPS.items():
        actual = tx.get_asset("dataset", dataset, f"standard-scene-01-{group}-{band.lower()}")
        expected = report["gee_bands"][band]
        if actual != {"sha256": expected["sha256"], "byte_count": expected["bytes"]}:
            raise StorageError("BANTEN_B3_GEE_ASSET_PIN_MISMATCH")
    return node


def register_comparison(store, objects, approval, report_path, clips_root, *, now=None):
    now = now or datetime.now(timezone.utc)
    if approval.expires_at.tzinfo is None or approval.expires_at <= now:
        raise StorageError("BANTEN_B3_APPROVAL_EXPIRED")
    path, root = Path(report_path), Path(clips_root).resolve()
    if not path.is_file() or not 0 < path.stat().st_size <= approval.max_bytes:
        raise StorageError("BANTEN_B3_BYTE_LIMIT")
    body = path.read_bytes()
    if sha256(body).hexdigest() != approval.report_sha256:
        raise StorageError("BANTEN_B3_REPORT_PIN_MISMATCH")
    report = json.loads(body)
    grid, stats, identity = (report[key] for key in ("target_grid", "measurements", "identity"))
    if (report["schema_version"] != SOURCE_SCHEMA or report["stage"] != "B3"
            or report["status"] != "VERIFIED_REAL" or report["boundary_sha256"] != BOUNDARY
            or report["science_independent_accuracy"] is not None or not report["complete_six_bands_plus_scl"]
            or (grid["crs"], grid["pixel_m"], grid["width"], grid["height"]) != ("EPSG:6933", 100, 4, 4)
            or not identity["observed_at"].startswith("2022-") or not 0 < stats["joint_clear_cells"]
            <= stats["inside_cells"] <= 16 or not 0 <= stats["joint_scl_exact_cells"] <= stats["inside_cells"]):
        raise StorageError("BANTEN_B3_REPORT_SCOPE_MISMATCH")
    reflectance = stats["reflectance_100m"]
    if set(reflectance) != set(GROUPS) - {"SCL"} or any(
        row["cells"] != stats["joint_clear_cells"] or not isfinite(row["rmse"]) or row["rmse"] < 0
        or not isfinite(row["bias_gee_minus_stac"]) for row in reflectance.values()
    ):
        raise StorageError("BANTEN_B3_REFLECTANCE_METRICS_MISMATCH")
    files = {"comparison-report": path}
    pins = _pins(report, files, root)
    if pins["comparison-report"]["sha256"] != approval.report_sha256 or sum(
        pin["bytes"] for pin in pins.values()
    ) > approval.max_bytes:
        raise StorageError("BANTEN_B3_APPROVAL_SCOPE_MISMATCH")
    dataset = "datahub-" + report["source_plan_id"]
    with store.transaction(approval.institution) as tx:
        upstream = _source(tx, dataset, report)
    for role, pin in pins.items():
        objects.put(approval.institution, files[role], pin["sha256"], pin["bytes"])
    dataset_source = {
        "schema": "sdss-banten-stac-reference-clip/1", "year": 2022, "region": "banten", "sensor": "sentinel-2",
        "product_id": identity["product_id"], "stac_item": identity["stac_item"], "observed_at": identity["observed_at"],
        "artifacts": {role: pin for role, pin in pins.items() if role.startswith("stac-")},
        "access": "PRIVATE", "publication_state": "PENDING_REVIEW",
    }
    stac_id = "gee-b3-stac-" + canonical_digest(dataset_source)
    result = {
        "schema": SCHEMA, "year": 2022, "region": "banten", "stage": "B3",
        "evidence_level": "VERIFIED_REAL",
        "scope": "EXACT_SENTINEL_2_SINGLE_SCENE_4X4_100M",
        "identity": {key: identity[key] for key in ("product_id", "stac_item", "observed_at", "gee_held_revision")},
        "grid": grid, "boundary_sha256": BOUNDARY, "inside_cells": stats["inside_cells"],
        "joint_clear_cells": stats["joint_clear_cells"], "joint_scl_exact_cells": stats["joint_scl_exact_cells"],
        "reflectance_100m": reflectance, "independent_accuracy": None,
        "gee_dataset_id": dataset, "stac_dataset_id": stac_id, "artifacts": pins,
        "access": "PRIVATE", "publication_state": "PENDING_REVIEW",
    }
    identity_hash = canonical_digest(result)
    result_id, job_id = "gee-b3-result-" + identity_hash, "gee-b3-job-" + identity_hash
    result |= {"result_id": result_id, "job_id": job_id}
    job = {"schema": "sdss-banten-same-scene-job/1", "result_id": result_id,
           "datasets": [dataset, stac_id], "status": "VERIFIED_STAGING"}
    with store.transaction(approval.institution) as tx:
        if _source(tx, dataset, report) != upstream:
            raise StorageError("BANTEN_B3_GEE_SOURCE_CHANGED")
        tx.put_node("dataset", stac_id, canonical_digest(dataset_source), dataset_source, None)
        tx.put_node("job", job_id, canonical_digest(job), job, None)
        tx.put_node("result", result_id, canonical_digest(result), result, None)
        tx.link("dataset", dataset, "job", job_id)
        tx.link("dataset", stac_id, "job", job_id)
        tx.link("job", job_id, "result", result_id)
        for role, pin in pins.items():
            tx.bind_asset("result", result_id, role, pin["sha256"], pin["bytes"])
            if role.startswith("stac-"):
                tx.bind_asset("dataset", stac_id, role, pin["sha256"], pin["bytes"])
    return result


def comparison_report(tx):
    row = tx.connection.execute(
        """
        SELECT document FROM sdss_storage.lineage_node
         WHERE institution = %s AND kind = 'result' AND document->>'schema' = %s
         ORDER BY created_at DESC, node_key DESC LIMIT 1
        """, (tx.institution, SCHEMA)
    ).fetchone()
    return row["document"] if row else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("clips", type=Path)
    parser.add_argument("--approval-file", required=True, type=Path)
    args = parser.parse_args()
    if os.getenv("SDSS_GEE_WRITE_ENVIRONMENT") != "staging":
        raise SystemExit("BANTEN_B3_STAGING_WRITE_DISABLED")
    approval = ComparisonApproval.model_validate_json(args.approval_file.read_bytes())
    if approval.institution != os.getenv("SDSS_STORAGE_INSTITUTION"):
        raise SystemExit("BANTEN_B3_INSTITUTION_MISMATCH")
    result = register_comparison(LineageStore(os.environ["SDSS_STORAGE_DSN"]), ObjectStore.from_env(),
                                 approval, args.report, args.clips)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
