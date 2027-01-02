"""Read the verified West Java intake chain alongside its persisted candidates."""

import json
import re
from hashlib import sha256

from services.lcluc.annual_inputs import REGIONAL_OUTPUT, REGIONAL_RUN_SCHEMA, Pin

from .evidence import EvidenceBlocked

NATIVE = "data/raw/explorer/province/west-java-optical/native"
REPLAY = "evidence/westjava/native-collection-runtime/2025-landsat-redownload-verification.json"
TREE_RETRIAL = "evidence/westjava/native-collection-runtime/2025-sentinel2-tree-comparison.json"
TREE_RETRIAL_SHA = "49a82c36870126311ea3e2e23470deb68d2de5f193cf9dc835c69fb8d97316c4"
TRIAL = {"landsat": "landsat-candidate/trial.json", "sentinel-2": "candidate/trial.json"}
INVALID = (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration)


def read_json(path, expected=None):
    with path.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    digest = sha256(raw).hexdigest()
    if len(raw) > 1024 * 1024 or (expected and expected != digest):
        raise ValueError("MLOPS_PIPELINE_EVIDENCE_INVALID")
    return json.loads(raw), digest


def collection_batches(store):
    root = store.safe_path(NATIVE)
    batches = {}
    for path in root.glob("*/*/batch-complete.json"):
        try:
            year, sensor = int(path.parent.name), path.parent.parent.name
            if sensor not in TRIAL or not path.resolve().is_relative_to(root):
                continue
            receipt, digest = read_json(path)
            if (
                (receipt["schema_version"], receipt["region"], receipt["sensor"], receipt["year"])
                != ("westjava-native-batch/1", "west_java", sensor, year)
                or not receipt["scenes"]
                or receipt["expected_bytes"] <= 0
            ):
                continue
            batches[sensor, year] = {
                "sensor": sensor,
                "year": year,
                "scene_count": len(receipt["scenes"]),
                "raw_bytes": receipt["expected_bytes"],
                "batch_sha256": digest,
                "collected_at": receipt["completed_at"],
            }
        except INVALID:
            continue
    return batches


def completed_runs(store, candidate_rows, batches):
    root = store.safe_path(REGIONAL_OUTPUT)
    by_trial = {
        (row["sensor"], row["year"], row["training_run_id"]): row
        for row in candidate_rows
        if "west-java" in row["region_scope"] and row["evidence_kind"] == "real"
    }
    latest = {}
    for path in root.glob("*/status.json"):
        run_id = path.parent.name
        if not re.fullmatch(r"[a-f0-9]{64}", run_id) or not path.resolve().is_relative_to(root):
            continue
        try:
            state, _ = read_json(path)
            if (state["schema_version"], state["run_id"], state["region"], state["scope"]) != (
                REGIONAL_RUN_SCHEMA,
                run_id,
                "west-java",
                "collector_completion",
            ):
                continue
            if state["status"] != "VERIFIED_REAL":
                continue
            receipt, _ = read_json(path.parent / "receipt.json", run_id)
            year = state["year"]
            for sensor, model in state["models"].items():
                batch = batches.get((sensor, year))
                if not batch or model["status"] != "VERIFIED_REAL":
                    continue
                batch_path = f"{NATIVE}/{sensor}/{year}/batch-complete.json"
                if not any(
                    pin["path"] == batch_path and pin["sha256"] == batch["batch_sha256"]
                    for pin in receipt["collector_receipts"]
                ):
                    continue
                trial_pin = next(
                    Pin.model_validate(pin)
                    for pin in state["artifacts"]
                    if pin["path"] == TRIAL[sensor]
                )
                trial, _ = read_json(trial_pin.local(path.parent), trial_pin.sha256)
                if (trial["sensor"], trial["year"]) != (sensor, year):
                    continue
                candidate = by_trial.get((sensor, year, "run-" + trial_pin.sha256[:59]))
                evaluations = []
                for item in trial["evaluations"]:
                    if item["split"] in {"test", "validation"}:
                        evaluations.append(
                            {
                                "split": item["split"],
                                "pixels": item["comparison_pixels"],
                                "agreement": item["weak_reference_metrics"]["overall_accuracy"],
                            }
                        )
                row = {
                    **batch,
                    "run_id": run_id,
                    "finished_at": state["finished_at"],
                    "windows": [
                        window for window in state["mosaics"] if window["sensor"] == sensor
                    ],
                    "training_pixels": trial["training_pixels"],
                    "weak_reference": evaluations,
                    "tree_retrial": tree_retrial(store, run_id, trial, candidate_rows)
                    if (sensor, year) == ("sentinel-2", 2025)
                    else None,
                    "candidate": None
                    if candidate is None
                    else {
                        key: candidate[key]
                        for key in ("id", "version", "state", "active", "blockers")
                    },
                }
                previous = latest.get((sensor, year))
                if previous is None or (row["finished_at"], run_id) > (
                    previous["finished_at"],
                    previous["run_id"],
                ):
                    latest[sensor, year] = row
        except INVALID:
            continue
    return latest


def replay_evidence(store, row):
    try:
        report, _ = read_json(store.safe_path(REPLAY))
        if (
            report["status"] == "VERIFIED_REAL"
            and report["original_run"] == row["run_id"]
            and report["original_batch_sha256"] == row["batch_sha256"]
            and report["same_windows_and_predictions"] is True
        ):
            return {key: report[key] for key in ("checked_at", "source_assets_sha_matched")}
    except (*INVALID, EvidenceBlocked):
        pass
    return None


def tree_retrial(store, run_id, trial, candidate_rows):
    try:
        report, _ = read_json(store.safe_path(TREE_RETRIAL), TREE_RETRIAL_SHA)
        if (
            report["status"] != "VERIFIED_REAL"
            or report["independent_accuracy_measured"] is not False
        ):
            return None
        result = next(
            item
            for item in report["results"]
            if (
                item["sensor"],
                item["year"],
                item["baseline_run_id"],
                item["baseline_model_sha256"],
            )
            == ("sentinel-2", 2025, run_id, trial["model"]["sha256"])
        )
        model_sha = result["candidate"]["sha256"]
        candidates = [
            item
            for item in candidate_rows
            if (item["artifact_sha256"], item["sensor"], item["year"])
            == (model_sha, "sentinel-2", 2025)
            and "west-java" in item["region_scope"]
        ]
        return {
            "added_pixels": result["tree_pixels_added"],
            "registered_candidate_version": candidates[0]["version"] if candidates else None,
            "holdouts": [
                {
                    "split": item["split"],
                    "pixels": item["pixels"],
                    "before": item["before"]["overall_agreement"],
                    "after": item["after"]["overall_agreement"],
                }
                for item in result["matched_holdouts"]
            ],
        }
    except INVALID:
        return None


def regional_pipeline(store, candidates):
    batches = collection_batches(store)
    runs = completed_runs(store, candidates, batches)
    rows = []
    for key, batch in sorted(batches.items(), key=lambda item: (-item[0][1], item[0][0])):
        row = {**batch, **runs.get(key, {})}
        if key == ("landsat", 2025) and row.get("run_id"):
            row["replay"] = replay_evidence(store, row)
        rows.append(row)
    return {
        "region": "west-java",
        "status": "AVAILABLE" if rows else "EVIDENCE_UNAVAILABLE",
        "batches": rows,
    }
