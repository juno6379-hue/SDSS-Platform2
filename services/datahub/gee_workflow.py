"""Plan the bounded Processor against immutable, institution-owned inputs."""

from hashlib import sha256
from pathlib import Path

from services.datahub.collection_sources import canonical_digest
from services.storage.store import DIGEST

RECIPE = "gee-optical-gap-reflectance"
RECIPE_VERSION = "1.0.0"
OPTICAL = {"gee-sentinel-2-l2a": "sentinel-2", "gee-landsat-8-sr": "landsat", "gee-landsat-9-sr": "landsat"}


class ProcessorBlocked(ValueError):
    """A stable, non-sensitive reason a processing request could not be used."""


def recipe_descriptor():
    path = Path(__file__).with_name("gee_processor.py")
    digest = sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
    return {
        "id": RECIPE, "version": RECIPE_VERSION, "code_sha256": digest,
        "products": sorted(OPTICAL), "analysis_crs": "EPSG:6933", "grid_choices_m": [30, 100],
        "qa_policy": "native-mask-before-resampling-v2", "output": "lcluc-processed-input/1",
        "stage": "PRIVATE_REVIEW", "execution": "AUTHORIZED_LOCAL_STAGING_ONLY",
    }


def processor_plan(tx, dataset_id, resolution=30):
    row = tx.get_node("dataset", dataset_id)
    if row is None:
        raise ProcessorBlocked("PROCESSOR_INPUT_NOT_FOUND")
    doc = row["document"]
    source, qc = doc.get("source", {}), doc.get("qc", {})
    if (doc.get("schema") != "sdss-datahub-dataset/1" or doc.get("region") != "banten"
            or doc.get("access") != "PRIVATE" or source.get("id") not in OPTICAL
            or source.get("protocol") != "Earth Engine"
            or qc.get("technical_profile") != "earth-engine-optical-gap-priority/1"
            or qc.get("status") != "PASS" or qc.get("source_masks_verified") is not True
            or type(qc.get("eligible_recovery_pixels")) is not int or qc["eligible_recovery_pixels"] <= 0
            or not DIGEST.fullmatch(str(doc.get("boundary_sha256", ""))) or not row.get("coverage")):
        raise ProcessorBlocked("PROCESSOR_INPUT_QC_AND_SCOPE_REQUIRED")
    if resolution not in (30, 100):
        raise ProcessorBlocked("PROCESSOR_GRID_UNSUPPORTED")
    assets = doc.get("assets", {})
    required = {"standard-quality", "standard-recoverable-gap-100m", "standard-optic-gap-quality"}
    if not required <= assets.keys() or not 4 < len(assets) <= 200:
        raise ProcessorBlocked("PROCESSOR_INPUT_BINDINGS_INCOMPLETE")
    pins = {}
    for role, asset in sorted(assets.items()):
        bound = tx.get_asset("dataset", dataset_id, role)
        if (not bound or asset.get("sha256") != bound["sha256"] or asset.get("bytes") != bound["byte_count"]
                or not DIGEST.fullmatch(str(bound["sha256"])) or type(bound["byte_count"]) is not int
                or bound["byte_count"] <= 0):
            raise ProcessorBlocked("PROCESSOR_INPUT_BINDING_MISMATCH")
        pins[role] = {"sha256": bound["sha256"], "bytes": bound["byte_count"]}
    core = {
        "schema": "sdss-gee-processor-plan/1", "dataset_id": dataset_id,
        "dataset_sha256": row["sha256"], "input_pins_sha256": canonical_digest(pins), "region": "banten",
        "boundary_sha256": doc["boundary_sha256"], "footprint_sha256": canonical_digest(row["coverage"]),
        "acquired": qc.get("acquired"), "acquired_end": qc.get("acquired_end"),
        "source_id": source["id"], "source_version": source.get("provider_version"),
        "native_crs": qc.get("crs"), "recipe": recipe_descriptor(),
        "analysis_grid_m": resolution, "asset_count": len(pins),
        "registered_input_bytes": sum(pin["bytes"] for pin in pins.values()),
        "eligible_gap_cells_100m": qc["eligible_recovery_pixels"], "scope": "OPTICAL_GAP_WINDOWS",
    }
    fingerprint = canonical_digest(core | {"institution": tx.institution})
    return {
        **core, "plan_id": fingerprint, "execution_started": False, "cloud_tasks": 0,
        "training_authorization": "REQUIRED", "publication_authorization": "REQUIRED",
    }


def read_result(tx, result_id):
    row = tx.get_node("result", result_id)
    if row is None or row["document"].get("schema") != "sdss-gee-staging-result/1":
        raise ProcessorBlocked("PROCESSOR_RESULT_NOT_FOUND")
    doc = row["document"]
    return {
        key: doc[key] for key in (
            "schema", "dataset_id", "job_id", "result_id", "processor_plan_id", "sensor", "year",
            "grid_m", "qc_status", "support", "artifacts", "access", "publication_state", "evidence_level",
        )
    }
