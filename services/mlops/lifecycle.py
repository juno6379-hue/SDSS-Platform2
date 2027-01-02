"""Scoped transitions that revalidate immutable evidence before promotion or serving."""

from __future__ import annotations

import io
import json
from hashlib import sha256

from services.mlops.lifecycle_contracts import (
    ApprovalEvidence,
    CandidateManifest,
    EvaluationReport,
    LifecycleBlocked,
    SmokeEvidence,
)
from services.mlops.lifecycle_store import digest
from services.mlops.releases import ModelRelease, read_pin, verify_release

APPROVAL_ROLES = {
    "scientific_approve": "scientific",
    "deployment_approve": "operator",
    "activate": "operator",
    "rollback": "operator",
    "reject": "scientific",
}
ROLES = {
    "start_evaluation": "evaluator",
    "record_evaluation": "evaluator",
    "validate": "evaluator",
    "register_release": "registrar",
    "serve": "serving",
    **APPROVAL_ROLES,
}
ALLOWED = {
    "start_evaluation": ({"CANDIDATE"}, "EVALUATING"),
    "record_evaluation": ({"EVALUATING", "VALIDATED"}, None),
    "validate": ({"EVALUATING"}, "VALIDATED"),
    "scientific_approve": ({"VALIDATED"}, "SCIENTIFIC_APPROVED"),
    "register_release": ({"SCIENTIFIC_APPROVED"}, "RELEASE_REGISTERED"),
    "deployment_approve": ({"RELEASE_REGISTERED"}, "DEPLOYMENT_APPROVED"),
    "activate": ({"DEPLOYMENT_APPROVED"}, "ACTIVE"),
    "serve": ({"ACTIVE"}, None),
    "rollback": ({"ACTIVE"}, "ACTIVE"),
    "reject": (
        {
            "CANDIDATE",
            "VALIDATED",
            "EVALUATING",
            "SCIENTIFIC_APPROVED",
            "RELEASE_REGISTERED",
            "DEPLOYMENT_APPROVED",
        },
        "REJECTED",
    ),
}


class LocalEvidence:
    def __init__(self, root):
        self.root = root

    def read(self, pin, *, return_bytes=False):
        return read_pin(self.root, pin, return_bytes=return_bytes)

    def document(self, pin):
        try:
            result = json.loads(self.read(pin, return_bytes=True))
            if not isinstance(result, dict):
                raise TypeError("object required")
            return result
        except (ValueError, TypeError) as error:
            # Keep pinned-read drift errors visible.
            if not isinstance(error, (json.JSONDecodeError, UnicodeDecodeError, TypeError)):
                raise
            raise LifecycleBlocked("ML_EVIDENCE_JSON_INVALID") from None


class ObjectEvidence(LocalEvidence):
    def __init__(self, objects, institution):
        self.objects = objects
        self.institution = institution

    def read(self, pin, *, return_bytes=False):
        output = io.BytesIO() if return_bytes else None
        self.objects.verify(self.institution, pin.sha256, pin.bytes, output)
        return output.getvalue() if output else None


def run_smoke(reader, artifact, specification):
    import numpy as np
    import onnxruntime

    proof = SmokeEvidence.model_validate(reader.document(specification))
    if proof.model_sha256 != artifact.sha256:
        raise LifecycleBlocked("ML_SMOKE_MODEL_SHA_MISMATCH")
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    options.log_severity_level = 3
    try:
        session = onnxruntime.InferenceSession(
            reader.read(artifact, return_bytes=True),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        expected = {tensor.name: tensor.type for tensor in session.get_inputs()}
        if set(expected) != set(proof.inputs) or any(
            kind != "tensor(float)" for kind in expected.values()
        ):
            raise LifecycleBlocked("ML_SMOKE_INPUT_CONTRACT_MISMATCH")
        inputs = {
            name: np.asarray(values, dtype=np.float32).reshape(proof.shapes[name])
            for name, values in proof.inputs.items()
        }
        if any(not np.isfinite(value).all() for value in inputs.values()):
            raise LifecycleBlocked("ML_SMOKE_INPUT_NONFINITE")
        raw_outputs = session.run(None, inputs)
        outputs = [
            {
                "dtype": result.dtype.name,
                "shape": list(result.shape),
                "sha256": sha256(np.ascontiguousarray(result).tobytes()).hexdigest(),
            }
            for result in raw_outputs
            if isinstance(result, np.ndarray)
            and result.dtype.kind in "biuf"
            and np.isfinite(result).all()
        ]
        if (
            not raw_outputs
            or len(raw_outputs) != len(outputs)
            or digest(outputs) != proof.expected_output
        ):
            raise LifecycleBlocked("ML_SMOKE_OUTPUT_MISMATCH")
    except LifecycleBlocked:
        raise
    except Exception:
        raise LifecycleBlocked("ML_ONNX_SMOKE_FAILED") from None
    return {
        "health": "PASSED",
        "provider": "CPUExecutionProvider",
        "output_sha256": digest(outputs),
        "smoke_sha256": specification.sha256,
    }


class Lifecycle:
    def __init__(self, store, reader, resolve_catalog):
        self.store = store
        self.reader = reader
        self.resolve_catalog = resolve_catalog

    @property
    def synthetic(self):
        return self.store.environment == "synthetic"

    def register(self, pin, authority):
        model = CandidateManifest.model_validate(self.reader.document(pin))
        if self.synthetic != (model.evidence_kind == "synthetic"):
            raise LifecycleBlocked("ML_EVIDENCE_ENVIRONMENT_MISMATCH")
        for item in (model.artifact, model.dataset):
            self.reader.read(item)
        training = self.reader.document(model.training_report)
        expected = {
            "status": "SUCCEEDED",
            "model_sha256": model.artifact.sha256,
            "dataset_sha256": model.dataset.sha256,
        }
        if any(training.get(key) != value for key, value in expected.items()):
            raise LifecycleBlocked("ML_TRAINING_REPORT_BINDING_INVALID")
        return self.store.register(model, pin, authority=authority)

    def verify_evaluation(self, candidate_id, model, pin):
        report = EvaluationReport.model_validate(self.reader.document(pin))
        expected = (candidate_id, model.evidence_kind, model.artifact.sha256, model.dataset.sha256)
        if expected != (
            report.candidate_id,
            report.evidence_kind,
            report.model_sha256,
            report.dataset_sha256,
        ):
            raise LifecycleBlocked("ML_EVALUATION_CANDIDATE_BINDING_INVALID")
        if report.year is not None and report.year != model.year:
            raise LifecycleBlocked("ML_EVALUATION_YEAR_MISMATCH")
        self.reader.read(report.reference)
        split = self.reader.document(report.split)
        if report.split_audit != split.get("status"):
            raise LifecycleBlocked("ML_EVALUATION_SPLIT_BINDING_INVALID")
        if not self.synthetic and report.axis == "C":
            if not report.result_id:
                raise LifecycleBlocked("ML_INDEPENDENT_CATALOG_RESULT_REQUIRED")
            self.verify_catalog(report.result_id, model, require_approved=False)
        return {
            **report.model_dump(mode="json", exclude={"reference", "split"}),
            "id": pin.sha256,
            "reference_sha256": report.reference.sha256,
            "split_sha256": report.split.sha256,
            "evidence_sha256": pin.sha256,
        }

    def verify_catalog(self, result_id, model, *, require_approved):
        result = self.resolve_catalog(result_id)
        if model.artifact.sha256 not in {
            row["raw"]["sha256"] for row in result["package"]["sources"]
        }:
            raise LifecycleBlocked("ML_RESULT_ARTIFACT_BINDING_INVALID")
        if require_approved and result["governance"]["scientific"]["status"] != "APPROVED":
            raise LifecycleBlocked("ML_SCIENTIFIC_CATALOG_APPROVAL_REQUIRED")
        return result

    def approval(self, candidate_id, change, model, authority, *, result_id=None, release_sha=None):
        if not change.evidence:
            raise LifecycleBlocked("ML_HUMAN_APPROVAL_REQUIRED")
        proof = ApprovalEvidence.model_validate(self.reader.document(change.evidence))
        fields = {
            "authority": authority,
            "candidate_id": candidate_id,
            "action": change.action,
            "environment": self.store.environment,
            "evidence_kind": model.evidence_kind,
            "expected_revision": change.expected_revision,
            "expected_slot_revision": change.expected_slot_revision,
            "result_id": result_id,
            "release_manifest_sha256": release_sha,
        }
        if any(getattr(proof, key) != value for key, value in fields.items()):
            raise LifecycleBlocked("ML_HUMAN_APPROVAL_BINDING_INVALID")
        return proof.approval_id

    def release(self, pin, model, independent):
        if model.runtime != "onnx":
            raise LifecycleBlocked("ML_ONNX_RELEASE_REQUIRED")
        if not pin:
            raise LifecycleBlocked("ML_RELEASE_MANIFEST_REQUIRED")
        if self.synthetic:
            record = self.reader.document(pin)
            expected = {
                "schema_version": "sdss-synthetic-release/1",
                "artifact_sha256": model.artifact.sha256,
                "dataset_sha256": model.dataset.sha256,
                "evidence_kind": "synthetic",
            }
            if record != expected:
                raise LifecycleBlocked("ML_SYNTHETIC_RELEASE_BINDING_INVALID")
            return
        candidate = ModelRelease.model_validate(self.reader.document(pin))
        if (
            candidate.model_name,
            candidate.version,
            candidate.artifact.sha256,
            candidate.dataset_manifest.sha256,
            candidate.result_id,
            candidate.accuracy_reference.sha256,
        ) != (
            model.model_id,
            model.version,
            model.artifact.sha256,
            model.dataset.sha256,
            independent["result_id"],
            independent["reference_sha256"],
        ):
            raise LifecycleBlocked("ML_RELEASE_CANDIDATE_BINDING_INVALID")
        verify_release(
            None,
            candidate,
            self.resolve_catalog,
            asset_reader=self.reader.read,
            json_reader=self.reader.document,
        )
        # Result catalog and approval are rechecked by verify_release on each use.

    def transition(self, candidate_id, change, authority):
        envelope = change.model_dump(mode="json")
        if change.expected_slot_revision is None:
            envelope.pop("expected_slot_revision")
        signature = digest([authority, envelope])
        with self.store.transaction(write=True) as conn:
            row = self.store.row(conn, candidate_id)
            model = self.store.manifest(row)
            repeat = self.store.request_event(conn, candidate_id, change.request_id, signature)
            if repeat is not None:
                return repeat

            events = self.store.events(conn, candidate_id)
            latest = events[-1]
            if latest["revision"] != change.expected_revision:
                raise LifecycleBlocked("ML_CANDIDATE_REVISION_CONFLICT")
            sources, target = ALLOWED[change.action]
            if latest["state"] not in sources:
                raise LifecycleBlocked("ML_LIFECYCLE_TRANSITION_NOT_ALLOWED")
            evaluation = None
            approval_id = None
            deployments = None
            release_pin = None
            state = target or latest["state"]
            action = change.action
            evaluations = {
                value["axis"]: value for event in events if (value := event.get("evaluation"))
            }
            scientific = next(
                (event for event in events if event["action"] == "scientific_approve"), None
            )
            release = next(
                (event for event in events if event["action"] == "register_release"), None
            )
            if action == "record_evaluation":
                if not change.evidence:
                    raise LifecycleBlocked("ML_EVALUATION_EVIDENCE_REQUIRED")
                evaluation = self.verify_evaluation(candidate_id, model, change.evidence)
                if evaluation["axis"] in evaluations:
                    raise LifecycleBlocked("ML_EVALUATION_AXIS_ALREADY_RECORDED")
            elif action == "validate":
                if evaluations.get("A", {}).get("split_audit") != "passed":
                    raise LifecycleBlocked("ML_PASSED_TECHNICAL_EVALUATION_REQUIRED")
            elif action == "scientific_approve":
                if model.blockers:
                    raise LifecycleBlocked("ML_CANDIDATE_HAS_BLOCKERS")
                independent = evaluations.get("C")
                if not independent or independent["split_audit"] != "passed":
                    raise LifecycleBlocked("ML_INDEPENDENT_EVALUATION_REQUIRED")
                if not self.synthetic:
                    self.verify_catalog(independent["result_id"], model, require_approved=True)
                approval_id = self.approval(
                    candidate_id, change, model, authority, result_id=independent["result_id"]
                )
            elif action == "register_release":
                self.release(change.release_manifest, model, evaluations["C"])
                release_pin = change.release_manifest
            elif action in {"deployment_approve", "activate", "serve", "rollback"}:
                if action != "serve" and authority == scientific["authority"]:
                    raise LifecycleBlocked("ML_APPROVAL_AUTHORITIES_MUST_DIFFER")
                from services.results.catalog import Pin

                release_pin = Pin.model_validate(
                    release.get("internal_release_pin") if release else None
                )
                self.release(release_pin, model, evaluations["C"])
                if action != "serve":
                    approval_id = self.approval(
                        candidate_id,
                        change,
                        model,
                        authority,
                        result_id=evaluations["C"]["result_id"],
                        release_sha=release_pin.sha256,
                    )
                deployments = (
                    self.deploy(conn, row, model, change, release_pin)
                    if action != "deployment_approve"
                    else None
                )
            elif action == "reject":
                approval_id = self.approval(candidate_id, change, model, authority)

            event = {
                "previous_state": latest["state"],
                "state": state,
                "action": action,
                "revision": latest["revision"] + 1,
                "expected_revision": change.expected_revision,
                "expected_slot_revision": change.expected_slot_revision,
                "reason": change.reason,
                "evidence_kind": model.evidence_kind,
                "authority": authority,
                "actor_role": ROLES[action],
                "approval_id": approval_id,
                "evidence_sha256": change.evidence.sha256 if change.evidence else None,
                "release_manifest_sha256": release_pin.sha256 if release_pin else None,
                "result_id": evaluation["result_id"]
                if evaluation
                else evaluations.get("C", {}).get("result_id"),
                "model_version": model.version,
                "image_digest": model.image_digest,
                "evaluation": evaluation,
                "deployment": deployments,
            }
            if release_pin and action == "register_release":
                event["internal_release_pin"] = release_pin.model_dump(mode="json")
            return self.store.append(
                conn,
                candidate_id,
                request_id=change.request_id,
                request_digest=signature,
                event=event,
            )

    def deploy(self, conn, row, model, change, release_pin):
        slot = row["scope"]
        candidate_id = row["id"]
        prior = self.store.active(conn, slot)
        current = prior and prior["candidate_id"] == candidate_id
        action = change.action
        count = prior["slot_revision"] if prior else 0
        if (
            action in {"activate", "rollback"}
            and (not self.synthetic or change.expected_slot_revision is not None)
            and change.expected_slot_revision != count
        ):
            raise LifecycleBlocked("ML_ACTIVE_SLOT_REVISION_CONFLICT")
        if action == "serve" and not current:
            raise LifecycleBlocked("ML_CANDIDATE_NOT_ACTIVE")
        if action != "serve" and current:
            raise LifecycleBlocked("ML_CANDIDATE_ALREADY_ACTIVE")
        if action == "rollback" and not self.store.previous_activation(conn, slot, candidate_id):
            raise LifecycleBlocked("ML_ROLLBACK_TARGET_NEVER_ACTIVE")
        if not change.smoke:
            raise LifecycleBlocked("ML_ONNX_SMOKE_SPEC_REQUIRED")
        smoke = run_smoke(self.reader, model.artifact, change.smoke)
        event = {
            "action": action,
            "candidate_id": candidate_id,
            "version": model.version,
            "model_id": model.model_id,
            "evidence_kind": model.evidence_kind,
            "environment": self.store.environment,
            "slot_revision": count if action == "serve" else count + 1,
            "previous_version": prior["version"] if prior else None,
            "artifact_sha256": model.artifact.sha256,
            "image_digest": model.image_digest,
            "release_manifest_sha256": release_pin.sha256,
            **smoke,
        }
        event["id"] = (
            prior["id"]
            if action == "serve"
            else "d-"
            + digest([self.store.environment, slot, count, candidate_id, change.request_id])[:62]
        )
        if action != "serve":
            self.store.add_deployment(conn, slot, event)
        return event


def visible_event(row):
    return {key: value for key, value in row.items() if key != "internal_release_pin"}
