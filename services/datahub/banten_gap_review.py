"""Stage the registered One Map 100 m Sentinel-2 audit without replacing the annual mosaic."""

import argparse
import json
import os
import tempfile
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from services.datahub.collection_sources import canonical_digest
from services.storage.objects import ObjectStore
from services.storage.store import LineageStore, StorageError

SCHEMA = "sdss-banten-sentinel-coverage-audit/1"
HELD_SCHEMA = "sdss-banten-held-stac-audit-support/1"
YEARS = (2021, 2022, 2025)
BOUNDARY = "233c034c0b6a777799b14ab5451afedc3ece9abbe836b28e59292a18f4c2a423"
GRID = (100.0, 0.0, 10140600.0, 0.0, -100.0, -739600.0)
SHAPE = (1534, 1622)
CRS = "EPSG:6933"
TARGET_CELLS = 748473
MAX_ARTIFACT_BYTES = 16 * 1024**2

Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
DatasetKey = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,159}$")]


class FileEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sha256: Digest
    bytes: int = Field(strict=True, gt=0)


class HeldSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    year: Literal[2021, 2022, 2025]
    boundary_sha256: Literal[BOUNDARY]
    product_uri: str = Field(pattern=r"^S2[ABCD]_MSIL2A_[A-Z0-9_]{45,90}(?:\.SAFE)?$")
    stac_item: str = Field(pattern=r"^S2[ABCD]_[A-Z0-9_]{14,70}$")
    acquired_at: datetime
    scene_receipt: FileEvidence
    stac_metadata: FileEvidence
    bands: dict[Literal["blue", "green", "red", "nir", "swir16", "swir22", "scl"], FileEvidence]
    support: FileEvidence


class AuditApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    environment: Literal["staging"]
    purpose: Literal["BANTEN_SENTINEL_100M_PRIVATE_AUDIT"]
    institution: str = Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")
    year: Literal[2021, 2022, 2025]
    boundary_sha256: Literal[BOUNDARY]
    baseline_dataset_id: DatasetKey
    baseline_receipt_sha256: Digest
    baseline_support_sha256: Digest
    transition_sha256: Digest
    processor_result_ids: list[DatasetKey] = Field(default_factory=list, max_length=24)
    held_support_dataset_id: DatasetKey | None = None
    expires_at: datetime
    max_bytes: int = Field(strict=True, gt=0, le=MAX_ARTIFACT_BYTES)
    reference: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{5,119}$")


def _raster_bytes(objects, institution, pin):
    from io import BytesIO

    if pin is None or not 0 < pin["byte_count"] <= MAX_ARTIFACT_BYTES:
        raise StorageError("BANTEN_AUDIT_SOURCE_PIN_REQUIRED")
    output = BytesIO()
    objects.verify(institution, pin["sha256"], pin["byte_count"], output)
    return output.getvalue()


def _source_snapshot(tx, approval):
    annual = tx.get_node("dataset", approval.baseline_dataset_id)
    if annual is None or not annual["coverage"]:
        raise StorageError("BANTEN_AUDIT_BASELINE_REQUIRED")
    detail = annual["document"]
    if (detail.get("schema"), detail.get("sensor"), detail.get("year")) != (
        "sdss-banten-optical-annual/1", "sentinel-2", approval.year
    ):
        raise StorageError("BANTEN_AUDIT_BASELINE_SCOPE_MISMATCH")
    pins = {purpose: tx.get_asset("dataset", approval.baseline_dataset_id, purpose)
            for purpose in ("receipt", "support")}
    if any(pins[role] is None or pins[role]["sha256"] != expected for role, expected in (
        ("receipt", approval.baseline_receipt_sha256), ("support", approval.baseline_support_sha256)
    )):
        raise StorageError("BANTEN_AUDIT_BASELINE_PIN_MISMATCH")

    additions = {}
    for result_id in sorted(set(approval.processor_result_ids)):
        row = tx.get_node("result", result_id)
        if row is None:
            raise StorageError("BANTEN_AUDIT_PROCESSOR_RESULT_REQUIRED")
        result = row["document"]
        criteria = ("sdss-gee-staging-result/1", "sentinel-2", approval.year, 100, "VERIFIED_REAL")
        if tuple(result.get(k) for k in ("schema", "sensor", "year", "grid_m", "evidence_level")) != criteria:
            raise StorageError("BANTEN_AUDIT_PROCESSOR_SCOPE_MISMATCH")
        manifest = tx.get_asset("result", result_id, "processor-manifest")
        if manifest is None or tx.get_node("dataset", result["dataset_id"]) is None:
            raise StorageError("BANTEN_AUDIT_PROCESSOR_LINEAGE_REQUIRED")
        tiles = {}
        for item in result["artifacts"]:
            name = item["purpose"]
            if not name.endswith("-support"):
                continue
            pin = tx.get_asset("result", result_id, name)
            if pin != {"sha256": item["sha256"], "byte_count": item["bytes"]}:
                raise StorageError("BANTEN_AUDIT_PROCESSOR_SUPPORT_PIN_MISMATCH")
            tiles[name.removesuffix("-support")] = pin
        if not tiles:
            raise StorageError("BANTEN_AUDIT_PROCESSOR_SUPPORT_REQUIRED")
        additions[result_id] = {"dataset_id": result["dataset_id"], "manifest": manifest, "tiles": tiles}
    held = None
    if key := approval.held_support_dataset_id:
        node = tx.get_node("dataset", key)
        if node is None or tuple(node["document"].get(field) for field in (
            "schema", "year", "boundary_sha256", "evidence_level"
        )) != (HELD_SCHEMA, approval.year, BOUNDARY, "VERIFIED_REAL"):
            raise StorageError("BANTEN_AUDIT_HELD_SOURCE_MISMATCH")
        support = tx.get_asset("dataset", key, "support")
        evidence = tx.get_asset("dataset", key, "source-evidence")
        if (not support or not evidence or support["sha256"] != node["document"]["support_sha256"]
                or evidence["sha256"] != node["document"]["source_evidence_sha256"]):
            raise StorageError("BANTEN_AUDIT_HELD_SOURCE_PIN_MISMATCH")
        held = support
    return annual["coverage"], pins, additions, held


def _grid_ok(asset):
    return (asset.crs is not None and asset.crs.to_string() == CRS
            and tuple(asset.transform)[:6] == GRID and asset.shape == SHAPE)


def _states(codes):
    from numpy import isin

    return ((isin(codes, (1, 2, 3)), codes == 1),
            (isin(codes, (1, 2, 3, 5, 6)), isin(codes, (1, 2, 5))))


def _counts(aoi, physical, valid):
    denominator = int(aoi.sum())
    physical_cells, valid_cells = int(physical.sum()), int(valid.sum())
    return {"physical_cells": physical_cells, "valid_cells": valid_cells,
            "gap_cells": denominator - valid_cells,
            "qa_gap_cells": physical_cells - valid_cells,
            "no_physical_cells": denominator - physical_cells}


def validate_transition(path, baseline_bytes, processor_inputs, held_support=None):
    import numpy as np
    import rasterio
    from rasterio.io import MemoryFile

    with MemoryFile(baseline_bytes) as raster, raster.open() as baseline, rasterio.open(path) as transition:
        if not (_grid_ok(baseline) and _grid_ok(transition)) or baseline.count < 3 or transition.count != 1:
            raise StorageError("BANTEN_AUDIT_FIXED_GRID_REQUIRED")
        aoi, physical, valid = baseline.read((1, 2, 3)) == 1
        codes = transition.read(1)
        if not np.isin(codes, np.arange(7)).all() or not np.array_equal(codes != 0, aoi):
            raise StorageError("BANTEN_AUDIT_BOUNDARY_DOMAIN_MISMATCH")
        before, after = _states(codes)
        if int(aoi.sum()) != 935591 or not (
            np.array_equal(before[0], physical) and np.array_equal(before[1], valid)
        ):
            raise StorageError("BANTEN_AUDIT_BASELINE_CELL_MISMATCH")
        expected_physical, expected_valid = physical.copy(), valid.copy()
        for manifest_raw, tiles in processor_inputs:
            _merge_processor(aoi, expected_physical, expected_valid, manifest_raw, tiles)
        if held_support is not None:
            with MemoryFile(held_support) as obj, obj.open() as tile:
                _merge_tile(tile, aoi, expected_physical, expected_valid, np)
        if not (np.array_equal(after[0], expected_physical) and np.array_equal(after[1], expected_valid)):
            raise StorageError("BANTEN_AUDIT_AFTER_CELL_MISMATCH")
    return codes, _counts(aoi, *before), _counts(aoi, *after)


def _merge_processor(aoi, physical, valid, manifest_raw, tile_files):
    import numpy as np
    from rasterio.io import MemoryFile

    manifest = json.loads(manifest_raw)
    if manifest["boundary_sha256"] != BOUNDARY:
        raise StorageError("BANTEN_AUDIT_PROCESSOR_BOUNDARY_MISMATCH")
    if set(tile_files) != {tile["tile"] for tile in manifest["tiles"]}:
        raise StorageError("BANTEN_AUDIT_PROCESSOR_TILE_LIST_MISMATCH")
    for tile in manifest["tiles"]:
        raw = tile_files[tile["tile"]]
        if sha256(raw).hexdigest() != tile["assets"]["support"]["sha256"]:
            raise StorageError("BANTEN_AUDIT_PROCESSOR_TILE_HASH_MISMATCH")
        with MemoryFile(raw) as obj, obj.open() as src:
            _merge_tile(src, aoi, physical, valid, np)


def _merge_tile(src, aoi, physical, valid, np):
    transform = tuple(src.transform)[:6]
    col_value = (transform[2] - GRID[2]) / GRID[0]
    row_value = (transform[5] - GRID[5]) / GRID[4]
    col, row = round(col_value), round(row_value)
    if (src.crs is None or src.crs.to_string() != CRS or src.count != 3
            or transform[:2] != GRID[:2] or transform[3:5] != GRID[3:5]
            or abs(col - col_value) > 1e-6 or abs(row - row_value) > 1e-6
            or row < 0 or col < 0 or row + src.height > SHAPE[0] or col + src.width > SHAPE[1]):
        raise StorageError("BANTEN_AUDIT_PROCESSOR_GRID_MISMATCH")
    window = np.s_[row:row + src.height, col:col + src.width]
    status = src.read(1)
    tile_physical, tile_valid = src.read((2, 3)) == 1
    tile_inside = np.isin(status, (1, 2, 3))
    if not np.array_equal(status[tile_inside], (1 + tile_physical.astype('uint8') + tile_valid)[tile_inside]):
        raise StorageError("BANTEN_AUDIT_PROCESSOR_MASK_MISMATCH")
    allowed = aoi[window] & tile_inside
    if np.any(tile_valid & ~tile_physical):
        raise StorageError("BANTEN_AUDIT_PROCESSOR_MASK_MISMATCH")
    physical[window] |= tile_physical & allowed
    valid[window] |= tile_valid & allowed


def _preview(codes, stage, path):
    import numpy as np
    from PIL import Image

    physical, valid = _states(codes)[stage]
    aoi = codes != 0
    rgba = np.zeros((*codes.shape, 4), dtype=np.uint8)
    rgba[aoi] = (123, 140, 160, 255)
    rgba[physical] = (237, 180, 69, 255)
    rgba[valid] = (40, 127, 114, 255)
    if stage == 1:
        rgba[np.isin(codes, (2, 5))] = (26, 95, 201, 255)
    Image.fromarray(rgba).save(path, format="PNG", optimize=True)


def register_held_support(store, objects, institution, baseline_key, source_file, support_file):
    source_path, support_path = Path(source_file), Path(support_file)
    blob = source_path.read_bytes()
    source = HeldSource.model_validate_json(blob)
    if (source.acquired_at.tzinfo is None or source.acquired_at.year != source.year or len(source.bands) != 7
            or len(blob) > 65536 or source.support.bytes > MAX_ARTIFACT_BYTES):
        raise StorageError("BANTEN_AUDIT_HELD_SOURCE_SCOPE_MISMATCH")
    dto = source.model_dump(mode="json")
    document_pin = sha256(blob).hexdigest()
    row = {
        "schema": HELD_SCHEMA, "year": source.year, "sensor": "sentinel-2", "region": "banten",
        "boundary_sha256": BOUNDARY, "evidence_level": "VERIFIED_REAL", "access": "PRIVATE",
        "publication_state": "PENDING_REVIEW", "source_evidence_sha256": document_pin,
        "support_sha256": source.support.sha256, "source": dto,
    }
    key = "banten-held-stac-support-" + canonical_digest(row)
    with store.transaction(institution) as tx:
        baseline = tx.get_node("dataset", baseline_key)
        if (baseline is None or not baseline["coverage"]
                or baseline["document"].get("year") != source.year):
            raise StorageError("BANTEN_AUDIT_BASELINE_REQUIRED")
    objects.put(institution, support_path, source.support.sha256, source.support.bytes)
    objects.put(institution, source_path, document_pin, len(blob))
    with store.transaction(institution) as tx:
        tx.put_node("dataset", key, canonical_digest(row), row, baseline["coverage"])
        tx.bind_asset("dataset", key, "support", source.support.sha256, source.support.bytes)
        tx.bind_asset("dataset", key, "source-evidence", document_pin, len(blob))
    return key


def register(store, objects, approval, transition_path, *, now=None):
    now = now or datetime.now(timezone.utc)
    if approval.expires_at.tzinfo is None or approval.expires_at <= now:
        raise StorageError("BANTEN_AUDIT_APPROVAL_EXPIRED")
    path = Path(transition_path).resolve()
    if not path.is_file() or not 0 < path.stat().st_size <= approval.max_bytes:
        raise StorageError("BANTEN_AUDIT_BYTE_LIMIT")
    if sha256(path.read_bytes()).hexdigest() != approval.transition_sha256:
        raise StorageError("BANTEN_AUDIT_APPROVAL_PIN_MISMATCH")
    with store.transaction(approval.institution) as tx:
        coverage, baseline, additions, held = _source_snapshot(tx, approval)
    receipt = json.loads(_raster_bytes(objects, approval.institution, baseline["receipt"]))
    if (receipt.get("boundary_sha256"), receipt.get("resolution_m"), receipt.get("aoi_pixels")) != (
        BOUNDARY, 100, 935591
    ):
        raise StorageError("BANTEN_AUDIT_RECEIPT_SCOPE_MISMATCH")
    support = _raster_bytes(objects, approval.institution, baseline["support"])
    inputs = [(_raster_bytes(objects, approval.institution, row["manifest"]),
               {key: _raster_bytes(objects, approval.institution, pin) for key, pin in row["tiles"].items()})
              for row in additions.values()]
    held_support = _raster_bytes(objects, approval.institution, held) if held else None
    codes, before, after = validate_transition(path, support, inputs, held_support)
    if (before["physical_cells"], before["valid_cells"]) != (receipt["physical_pixels"], receipt["clear_pixels"]):
        raise StorageError("BANTEN_AUDIT_RECEIPT_COUNTS_MISMATCH")

    report = {
        "schema": SCHEMA, "region": "banten", "sensor": "sentinel-2", "year": approval.year,
        "evidence_level": "VERIFIED_REAL", "recipe": "existing-annual-support-plus-registered-100m/1",
        "baseline_dataset_id": approval.baseline_dataset_id, "baseline_assets": baseline,
        "upstream_processor_result_ids": list(additions),
        "held_support_dataset_id": approval.held_support_dataset_id,
        "boundary_sha256": BOUNDARY, "grid": {"crs": CRS, "meters": 100, "transform": GRID, "shape": SHAPE},
        "aoi_cells": 935591, "target_clear_cells": TARGET_CELLS, "before": before, "after": after,
        "new_clear_cells": after["valid_cells"] - before["valid_cells"],
        "shortfall_cells": max(0, TARGET_CELLS - after["valid_cells"]),
        "coverage_status": (
            "TARGET_MET" if after["valid_cells"] >= TARGET_CELLS else
            "GAP_REDUCED_TARGET_UNMET" if after["valid_cells"] > before["valid_cells"] else
            "BASELINE_REVERIFIED_NO_ADDITIONAL_INPUT"
        ),
        "independent_accuracy": None, "annual_mosaic_replaced": False,
        "publication_state": "PENDING_REVIEW", "access": "PRIVATE",
    }
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        files = {"coverage-transitions": path, "before": root / "before.png", "after": root / "after.png"}
        _preview(codes, 0, files["before"])
        _preview(codes, 1, files["after"])
        pins = {role: {"sha256": sha256(file.read_bytes()).hexdigest(), "bytes": file.stat().st_size}
                for role, file in files.items()}
        identity = canonical_digest(report | {"artifacts": pins})
        result_id = "gee-gap-result-" + identity
        job_id = "gee-gap-job-" + identity
        report |= {"job_id": job_id, "result_id": result_id, "artifacts": pins.copy()}
        document = root / "audit.json"
        document.write_text(json.dumps(report, ensure_ascii=False, sort_keys=True), encoding="utf-8", newline="\n")
        files["audit-manifest"] = document
        pins["audit-manifest"] = {"sha256": sha256(document.read_bytes()).hexdigest(), "bytes": document.stat().st_size}
        if sum(pin["bytes"] for pin in pins.values()) > approval.max_bytes:
            raise StorageError("BANTEN_AUDIT_BYTE_LIMIT")
        for role, pin in pins.items():
            if role == "coverage-transitions" and pin["sha256"] != approval.transition_sha256:
                raise StorageError("BANTEN_AUDIT_APPROVAL_PIN_MISMATCH")
            objects.put(approval.institution, files[role], pin["sha256"], pin["bytes"])

    stored = report | {"artifacts": pins}
    job = {"schema": "sdss-banten-sentinel-coverage-job/1", "result_id": result_id,
           "baseline_dataset_id": approval.baseline_dataset_id, "sources": list(additions),
           "manifest_sha256": pins["audit-manifest"]["sha256"], "status": "VERIFIED_STAGING"}
    with store.transaction(approval.institution) as tx:
        if _source_snapshot(tx, approval) != (coverage, baseline, additions, held):
            raise StorageError("BANTEN_AUDIT_SOURCE_CHANGED")
        tx.put_node("job", job_id, canonical_digest(job), job, coverage)
        tx.put_node("result", result_id, canonical_digest(stored), stored, coverage)
        for key in {approval.baseline_dataset_id, approval.held_support_dataset_id,
                    *(value["dataset_id"] for value in additions.values())} - {None}:
            tx.link("dataset", key, "job", job_id)
        tx.link("job", job_id, "result", result_id)
        for role, pin in pins.items():
            tx.bind_asset("result", result_id, role, pin["sha256"], pin["bytes"])
    return stored


def latest_report(tx, year):
    row = tx.connection.execute(
        """
        SELECT document FROM sdss_storage.lineage_node
         WHERE institution = %s AND kind = 'result' AND document->>'schema' = %s
           AND document->>'year' = %s ORDER BY created_at DESC, node_key DESC LIMIT 1
        """, (tx.institution, SCHEMA, str(year))
    ).fetchone()
    return row["document"] if row else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transition", type=Path)
    parser.add_argument("--approval-file", required=True, type=Path)
    args = parser.parse_args()
    if os.getenv("SDSS_GEE_WRITE_ENVIRONMENT") != "staging":
        raise SystemExit("BANTEN_AUDIT_STAGING_WRITE_DISABLED")
    approval = AuditApproval.model_validate_json(args.approval_file.read_bytes())
    if approval.institution != os.getenv("SDSS_STORAGE_INSTITUTION"):
        raise SystemExit("BANTEN_AUDIT_INSTITUTION_MISMATCH")
    data = register(LineageStore(os.environ["SDSS_STORAGE_DSN"]), ObjectStore.from_env(), approval, args.transition)
    print(json.dumps(data, ensure_ascii=False))


if __name__ == "__main__":
    main()
