"""Deterministic ONNX and pin generators for isolated synthetic lifecycle QA."""

import json
import struct
from hashlib import sha256

from services.mlops.lifecycle_store import digest


def varint(value):
    parts = bytearray()
    while value > 127:
        parts.append((value & 127) | 128)
        value >>= 7
    parts.append(value)
    return bytes(parts)


def field(tag, value):
    if isinstance(value, int):
        return varint(tag << 3) + varint(value)
    raw = value.encode() if isinstance(value, str) else value
    return varint((tag << 3) | 2) + varint(len(raw)) + raw


def onnx_with_bias(bias):
    def tensor_info(name):
        shape = field(1, field(1, 1))
        kind = field(1, 1) + field(2, shape)
        return field(1, name) + field(2, field(1, kind))

    node = field(1, "x") + field(1, "bias") + field(2, "y") + field(4, "Add")
    tensor = field(1, 1) + field(2, 1) + field(8, "bias") + field(9, struct.pack("<f", bias))
    graph = field(1, node) + field(2, "qa") + field(5, tensor)
    graph += field(11, tensor_info("x")) + field(12, tensor_info("y"))
    return field(1, 8) + field(7, graph) + field(8, field(2, 13))


def writer(root, publish=lambda *_: None):
    def put(name, data):
        raw = data if isinstance(data, bytes) else json.dumps(data, sort_keys=True).encode()
        output = root / name
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(raw)
        pin = {"path": name, "sha256": sha256(raw).hexdigest(), "bytes": len(raw)}
        publish(output, pin)
        return pin

    return put


def candidate_assets(
    put,
    model_id,
    version,
    bias,
    *,
    evidence_kind="synthetic",
    runtime="onnx",
    region_scope=None,
    experiment="E2",
    data_part=None,
):
    def asset(name, data):
        return put(f"{version}/{name}", data)

    artifact = asset("testing.onnx", onnx_with_bias(bias))
    data = asset("dataset.json", data_part or {"not_real": True})
    training = asset(
        "training.json",
        {
            "status": "SUCCEEDED",
            "model_sha256": artifact["sha256"],
            "dataset_sha256": data["sha256"],
        },
    )
    manifest = asset(
        "candidate.json",
        {
            "schema_version": "sdss-mlops-candidate/1",
            "model_id": model_id,
            "version": version,
            "region_scope": region_scope or ["west-java"],
            "sensor": "sentinel-2",
            "year": 2020,
            "experiment": experiment,
            "evidence_kind": evidence_kind,
            "runtime": runtime,
            "taxonomy_id": "test-land-cover",
            "taxonomy_version": "1",
            "feature_signature": "e" * 64,
            "dataset_id": "qa-dataset",
            "training_run_id": "qa-training",
            "artifact": artifact,
            "dataset": data,
            "training_report": training,
        },
    )
    release = asset(
        "release.json",
        {
            "schema_version": "sdss-synthetic-release/1",
            "artifact_sha256": artifact["sha256"],
            "dataset_sha256": data["sha256"],
            "evidence_kind": "synthetic",
        },
    )
    output = [
        {
            "dtype": "float32",
            "shape": [1],
            "sha256": sha256(struct.pack("<f", 10 + bias)).hexdigest(),
        }
    ]
    smoke = asset(
        "smoke.json",
        {
            "schema_version": "sdss-mlops-smoke/1",
            "model_sha256": artifact["sha256"],
            "inputs": {"x": [10]},
            "shapes": {"x": [1]},
            "expected_output": digest(output),
        },
    )
    return {
        "manifest": manifest,
        "artifact": artifact,
        "data": data,
        "release": release,
        "smoke": smoke,
    }


def evaluation(put, candidate_id, assets, axis, *, evidence_kind="synthetic", split_audit="passed"):
    reference = put(f"support/{candidate_id}-{axis}-reference.json", {"test_only": True})
    split = put(f"support/{candidate_id}-{axis}-split.json", {"status": split_audit})
    return put(
        f"support/{candidate_id}-{axis}-evaluation.json",
        {
            "schema_version": "sdss-mlops-evaluation/1",
            "year": 2020,
            "candidate_id": candidate_id,
            "evidence_kind": evidence_kind,
            "axis": axis,
            "reference_kind": "synthetic"
            if evidence_kind == "synthetic"
            else {"A": "weak_reference", "B": "product_agreement", "C": "independent_reference"}[
                axis
            ],
            "model_sha256": assets["artifact"]["sha256"],
            "dataset_sha256": assets["data"]["sha256"],
            "reference": reference,
            "split": split,
            "sample_count": 4,
            "metrics": {"synthetic-score": 0.5},
            "split_audit": split_audit,
            "independent_accuracy_measured": evidence_kind == "real" and axis == "C",
        },
    )


def approval(
    put,
    candidate,
    action,
    role,
    rev,
    *,
    release=None,
    environment="synthetic",
    evidence_kind="synthetic",
):
    name = f"proof-{action}-{rev}"
    return put(
        f"support/{candidate}-{name}.json",
        {
            "schema_version": "sdss-mlops-approval/1",
            "approval_id": name,
            "authority": role,
            "candidate_id": candidate,
            "action": action,
            "environment": environment,
            "evidence_kind": evidence_kind,
            "expected_revision": rev,
            "result_id": None,
            "release_manifest_sha256": release["sha256"] if release else None,
        },
    )
