"""Private publication and gated experimental RF for verified Banten optical receipts."""

import argparse
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import rasterio
from rasterio.vrt import WarpedVRT
from rasterio.warp import Resampling
from scipy.ndimage import binary_dilation
from shapely.geometry import mapping

from services.datahub.collection_pipeline import checkpoint, encode, pin, utcnow, worker_lock
from services.datahub.collection_sources import canonical_digest
from services.lcluc.annual_inputs import Pin
from services.lcluc.banten_esri_audit import verified_sources
from services.lcluc.banten_optical_intake import SCALE, STAGING, load
from services.lcluc.classifiers import ClassificationDomain, _metrics, fit_annual_forest
from services.lcluc.province_optical_plan import boundary
from services.storage.objects import ObjectStore
from services.storage.store import LineageStore


def fit_candidate(record, reference, taxonomy, folder):
    year = record["year"]
    if reference.get("year") != year:
        raise ValueError("BANTEN_RF_REFERENCE_YEAR_MISMATCH")
    root = Path(".")
    domain = ClassificationDomain.from_taxonomy(taxonomy)
    spectral = record["mosaics"]["reflectance"]
    source = {key: reference[key] for key in ("path", "bytes", "sha256")}
    with (
        rasterio.open(Pin.model_validate(spectral).local(root)) as mosaic,
        rasterio.open(Pin.model_validate(source).local(root)) as labels,
        WarpedVRT(labels, crs=mosaic.crs, transform=mosaic.transform, height=mosaic.height,
                  width=mosaic.width, nodata=0, resampling=Resampling.nearest) as aligned,
    ):
        values, classes = mosaic.read(), aligned.read(1)
    y, x = np.indices(classes.shape)
    holdout = (y // 48 * 17 + x // 48 * 31) % 5 == 0
    training_area = ~binary_dilation(holdout, iterations=3)
    valid = np.isfinite(values).all(axis=0)
    random = np.random.default_rng(year)
    train, test = [], []
    for name in domain.codes:
        eligible = valid & (classes == name)
        learn = np.flatnonzero(eligible & training_area)
        assess = np.flatnonzero(eligible & holdout)
        if learn.size >= 40 and assess.size >= 20:
            train.append(random.choice(learn, min(1500, learn.size), replace=False))
            test.append(assess)
    if len(train) < 2:
        return {"status": "SAME_YEAR_CLASS_SUPPORT_INSUFFICIENT"}
    train, test = np.concatenate(train), np.concatenate(test)
    repr_data = values.reshape(6, -1).T
    labels_1d = classes.ravel()
    fingerprint = canonical_digest({"mosaic": spectral["sha256"], "reference": source["sha256"],
                                    "method": "banten-annual-spatial-rf-v1", "year": year})
    model = fit_annual_forest(repr_data[train], labels_1d[train], domain, fingerprint, fixture=False)
    prediction, _ = model.predict_forest_reflectance(repr_data[test].T.reshape((6, 1, -1)))
    n = len(model.domain.codes)
    idx = np.searchsorted(model.domain.codes, labels_1d[test])
    predicted = np.searchsorted(model.domain.codes, prediction.ravel())
    if (predicted >= n).any():
        raise ValueError("BANTEN_RF_INVALID_PREDICTIONS")
    matrix = np.bincount(idx * n + predicted, minlength=n**2).reshape(n, n)
    target = folder / "rf-candidate.npz"
    checkpoint(target, model.artifact_bytes())
    return {"status": "WEAK_REFERENCE_CANDIDATE", "samples": int(train.size), "holdout_samples": int(test.size),
            "holdout_band_m": 3 * SCALE, "reference": "Esri / Impact Observatory v003", "reference_year": year,
            "reference_asset": source, "weak_agreement": _metrics(matrix, list(model.domain.codes)),
            "independent_accuracy": None, "candidate": pin(target, root)}


def registration(record, path, include_raw):
    institution = os.environ["SDSS_STORAGE_INSTITUTION"]
    objects = ObjectStore.from_env()
    lineage = LineageStore(os.environ["SDSS_STORAGE_DSN"])
    assets = {"receipt": pin(path, Path(".")), **record["mosaics"]}
    if include_raw:
        for index, scene in enumerate(record["native_receipts"].values()):
            assets[f"scene-{index}-receipt"] = scene["receipt"]
            assets[f"scene-{index}-catalog"] = scene["catalog"]
            for band, original in scene["assets"].items():
                assets[f"scene-{index}-{band}"] = original
    unique = {item["sha256"]: item for item in assets.values()}

    def upload(item):
        objects.put(institution, item["path"], item["sha256"], item["bytes"])

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(upload, unique.values()))
    stage_version = "native" if include_raw else "derived"
    dataset = f"banten-optical-{record['sensor']}-{record['year']}-{stage_version}-{assets['receipt']['sha256'][:20]}"
    doc = {"schema": "sdss-banten-optical-annual/1", "sensor": record["sensor"], "year": record["year"],
           "qa_policy": record["qa_policy"], "clear_fraction": record["clear_fraction"], "access": "PRIVATE",
           "originals_object_verified": include_raw, "production_publication": "PENDING_REVIEW"}
    with lineage.transaction(institution) as tx:
        tx.put_node("dataset", dataset, canonical_digest(doc), doc, mapping(boundary()))
        for name, item in assets.items():
            tx.bind_asset("dataset", dataset, name, item["sha256"], item["bytes"])
        if tx.get_node("dataset", dataset) is None:
            raise ValueError("BANTEN_OPTICAL_STORAGE_READBACK_FAILED")
    return {"registration": "REGISTERED_PRIVATE", "dataset_id": dataset,
            "verified_originals": len([name for name in assets if name.startswith("scene-") and not name.endswith(("-receipt", "-catalog"))])}


def register_candidate(dataset, result):
    institution = os.environ["SDSS_STORAGE_INSTITUTION"]
    candidate = result["candidate"]
    ObjectStore.from_env().put(institution, candidate["path"], candidate["sha256"], candidate["bytes"])
    model_id = f"{dataset}-rf"
    document = {key: value for key, value in result.items() if key != "candidate"}
    document["stage"] = "EXPERIMENTAL_PRIVATE"
    with LineageStore(os.environ["SDSS_STORAGE_DSN"]).transaction(institution) as tx:
        tx.put_node("model", model_id, candidate["sha256"], document)
        tx.bind_asset("model", model_id, "model", candidate["sha256"], candidate["bytes"])
        tx.link("dataset", dataset, "model", model_id)
    return model_id


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--years", type=int, nargs="+", default=list(range(2020, 2026)))
    parser.add_argument("--annual", type=Path, default=STAGING / "annual")
    parser.add_argument("--summary", type=Path, default=Path("data/staging/datahub-collection/banten-optical-summary.json"))
    parser.add_argument("--train-weak-candidates", action="store_true")
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--raw-years", type=int, nargs="*", default=[])
    args = parser.parse_args(argv)
    taxonomy, references = verified_sources(args.years) if args.train_weak_candidates else (None, {})
    schema = "sdss-banten-optical-summary/1"
    columns = ("sensor", "year", "scene_count", "radsat_scenes", "physical_fraction", "clear_fraction", "training_gate")
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    with worker_lock(args.summary.with_suffix(".lock")):
        previous = load(args.summary)["rows"] if args.summary.is_file() else []
        completed = {(row["sensor"], row["year"]): row for row in previous}

        def save():
            checkpoint(args.summary, encode({"schema": schema, "resolution_m": SCALE, "checked_at": utcnow(),
                                             "rows": list(completed.values()),
                                             "deployment": "INDEPENDENT_VALIDATION_AND_HUMAN_APPROVAL_REQUIRED"}))

        for year in sorted(set(args.years), reverse=True):
            for sensor in ("sentinel-2", "landsat"):
                folder = args.annual / sensor / str(year)
                path = folder / "receipt.json"
                if not path.is_file():
                    continue
                record = load(path)
                receipt_sha = pin(path, Path("."))["sha256"]
                prior = completed.get((sensor, year), {})
                reusable = (prior.get("receipt_sha256") == receipt_sha and prior.get("registration") == "REGISTERED_PRIVATE"
                            and (year not in args.raw_years or prior.get("verified_originals", 0)))
                row = {key: record[key] for key in columns}
                row["receipt_sha256"] = receipt_sha
                if reusable:
                    row.update(prior)
                elif args.register:
                    row.update(registration(record, path, year in args.raw_years))
                else:
                    row["registration"] = "PENDING"
                completed[(sensor, year)] = row
                save()
                candidate_path = folder / "rf-evaluation.json"
                if (args.train_weak_candidates and record["training_gate"] == "COVERAGE_PASSED_REVIEW_REFERENCE"
                        and year in references and not row.get("model_id")):
                    result = fit_candidate(record, references[year], taxonomy, folder)
                    checkpoint(candidate_path, encode(result))
                    row["candidate_status"] = result["status"]
                    row["weak_agreement"] = result.get("weak_agreement", {}).get("overall_accuracy")
                    if args.register and result.get("candidate"):
                        row["model_id"] = register_candidate(row["dataset_id"], result)
                    save()
                print(sensor, year, row.get("dataset_id"), row.get("candidate_status"), flush=True)


if __name__ == "__main__":
    main()
