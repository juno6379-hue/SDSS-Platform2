"""Evidence contracts for the regional candidate and deployment journals."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, FiniteFloat, model_validator

from services.results.catalog import AssetID, Pin, Strict

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Region = Literal["banten", "west-java"]
Sensor = Literal["sentinel-2", "landsat"]
Environment = Literal["development", "staging", "synthetic"]
EvidenceKind = Literal["real", "synthetic"]
Experiment = Literal["E0", "E1", "E2", "E3", "E4"]
Axis = Literal["A", "B", "C"]
Action = Literal[
    "start_evaluation",
    "record_evaluation",
    "validate",
    "scientific_approve",
    "register_release",
    "deployment_approve",
    "activate",
    "serve",
    "rollback",
    "reject",
]


class LifecycleBlocked(ValueError):
    pass


class Artifact(Pin):
    bytes: int = Field(ge=1, le=512 * 1024**2, strict=True)


class CandidateManifest(Strict):
    schema_version: Literal["sdss-mlops-candidate/1"]
    model_id: AssetID
    version: AssetID
    parent_version: AssetID | None = None
    region_scope: list[Region] = Field(min_length=1, max_length=2)
    sensor: Sensor
    year: int = Field(ge=1984, le=2100, strict=True)
    experiment: Experiment
    evidence_kind: EvidenceKind
    runtime: Literal["onnx", "torch", "sklearn"]
    taxonomy_id: AssetID
    taxonomy_version: str = Field(min_length=1, max_length=80)
    feature_signature: Digest
    dataset_id: AssetID
    training_run_id: AssetID
    image_digest: Digest | None = None
    artifact: Artifact
    dataset: Pin
    training_report: Pin
    blockers: list[AssetID] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def verify_scope(self):
        self.region_scope = sorted(set(self.region_scope))
        expected = {
            "E0": ["banten"],
            "E1": ["west-java"],
            "E2": ["west-java"],
            "E3": ["banten", "west-java"],
        }
        if self.experiment in expected and self.region_scope != expected[self.experiment]:
            raise ValueError("EXPERIMENT_REGION_SCOPE_MISMATCH")
        if self.parent_version == self.version:
            raise ValueError("CANDIDATE_PARENT_IS_SELF")
        return self


class EvaluationReport(Strict):
    schema_version: Literal["sdss-mlops-evaluation/1"]
    candidate_id: AssetID
    evidence_kind: EvidenceKind
    axis: Axis
    year: int | None = Field(default=None, ge=1984, le=2100, strict=True)
    reference_kind: Literal[
        "weak_reference", "product_agreement", "independent_reference", "synthetic"
    ]
    model_sha256: Digest
    dataset_sha256: Digest
    reference: Pin
    split: Pin
    sample_count: int = Field(ge=1, strict=True)
    metrics: dict[AssetID, FiniteFloat] = Field(min_length=1, max_length=32)
    uncertainties: dict[AssetID, list[FiniteFloat]] = Field(default_factory=dict, max_length=32)
    result_id: Digest | None = None
    split_audit: Literal["passed", "blocked"]
    independent_accuracy_measured: bool = Field(strict=True)

    @model_validator(mode="after")
    def check_reference_kind(self):
        expected = {
            "A": "weak_reference",
            "B": "product_agreement",
            "C": "independent_reference",
        }
        if self.reference_kind != (
            "synthetic" if self.evidence_kind == "synthetic" else expected[self.axis]
        ):
            raise ValueError("EVALUATION_REFERENCE_KIND_MISMATCH")
        if self.independent_accuracy_measured != (
            self.evidence_kind == "real" and self.axis == "C"
        ):
            raise ValueError("EVALUATION_INDEPENDENCE_FLAG_MISMATCH")
        if self.evidence_kind == "real" and self.year is None:
            raise ValueError("EVALUATION_YEAR_REQUIRED")
        return self


class ApprovalEvidence(Strict):
    schema_version: Literal["sdss-mlops-approval/1"]
    approval_id: AssetID
    authority: AssetID
    candidate_id: AssetID
    action: Action
    environment: Environment
    evidence_kind: EvidenceKind
    expected_revision: int = Field(ge=1, strict=True)
    expected_slot_revision: int | None = Field(default=None, ge=0, strict=True)
    result_id: Digest | None = None
    release_manifest_sha256: Digest | None = None


class RegisterCandidate(Strict):
    manifest: Pin


class Transition(Strict):
    action: Action
    request_id: AssetID
    expected_revision: int = Field(ge=1, strict=True)
    expected_slot_revision: int | None = Field(default=None, ge=0, strict=True)
    reason: str = Field(min_length=3, max_length=1000)
    evidence: Pin | None = None
    release_manifest: Pin | None = None
    smoke: Pin | None = None


class SmokeEvidence(Strict):
    schema_version: Literal["sdss-mlops-smoke/1"]
    model_sha256: Digest
    inputs: dict[AssetID, list[FiniteFloat]] = Field(min_length=1, max_length=8)
    shapes: dict[AssetID, list[int]] = Field(min_length=1, max_length=8)
    expected_output: Digest

    @model_validator(mode="after")
    def validate_shapes(self):
        from math import prod

        if self.inputs.keys() != self.shapes.keys():
            raise ValueError("SMOKE_INPUT_SHAPE_MISMATCH")
        for name, values in self.inputs.items():
            shape = self.shapes[name]
            if not 1 <= len(shape) <= 4 or any(not 1 <= n <= 2048 for n in shape):
                raise ValueError("SMOKE_INPUT_SHAPE_INVALID")
            if len(values) > 262144 or len(values) != prod(shape):
                raise ValueError("SMOKE_INPUT_SHAPE_MISMATCH")
        return self
