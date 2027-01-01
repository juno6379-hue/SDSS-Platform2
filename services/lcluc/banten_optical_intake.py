"""Audit and stage annual Banten optical mosaics from the approved native archive."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

import numpy as np
import rasterio
from rasterio.features import geometry_mask
from rasterio.vrt import WarpedVRT
from rasterio.warp import Resampling
from shapely.geometry import mapping
from shapely.ops import transform

from services.datahub.collection_pipeline import checkpoint, encode, pin, utcnow, worker_lock
from services.lcluc.annual_inputs import Pin
from services.lcluc.annual_rasters import equal_area_grid, raster_profile
from services.lcluc.banten_landsat import SCENES, PlanetaryComputer, acquisition_plan, get_asset
from services.lcluc.banten_sentinel_native import NATIVE, checked_rows
from services.lcluc.optical_quality import QA_VERSION, RADSAT_UNKNOWN, quality_view, usable_quality
from services.lcluc.province_optical_plan import PROJECT, SNAPSHOT_SHA256, boundary

S2 = ("blue", "green", "red", "nir", "swir16", "swir22")
LS = ("blue", "green", "red", "nir08", "swir16", "swir22")
STAGING = Path("data/staging/banten-optical-intake")
SCALE = 100
PHYSICAL_MIN = 0.95
CLEAR_MIN = 0.80


def load(path):
    return json.loads(path.read_bytes())


def crop_document(value):
    return {k: value[k] for k in ("path", "sha256", "bytes")}


def landsat_qa(item, folder):
    qa = item["assets"].get("qa_radsat")
    if qa is None:
        return None
    west = Path("data/raw/explorer/province/west-java-optical/landsat-qa")
    for entry in sorted([folder / "qa_radsat.receipt.json", *west.glob(f"**/{item['id']}/qa_radsat.receipt.json")]):
        if entry.is_file():
            registered = load(entry)
            if registered["uri"] != qa["href"]:
                raise ValueError("LANDSAT_QA_RADSAT_ITEM_MISMATCH")
            expected = entry.with_name("qa_radsat.tif").resolve()
            if Path(registered["path"]).resolve() != expected or not expected.is_relative_to(Path.cwd()):
                raise ValueError("LANDSAT_QA_RADSAT_RECEIPT_PATH_MISMATCH")
            return crop_document(registered) | {"path": expected.relative_to(Path.cwd()).as_posix()}
    return None


def ordered_scenes():
    by_year = {}
    for row in checked_rows():
        key = ("sentinel-2", row["year"])
        folder = NATIVE / str(row["year"]) / row["scene"]
        by_year.setdefault(key, {})[row["scene"]] = (folder, None, None)
    for year, item, _, stac in acquisition_plan():
        folder = SCENES / str(year) / item["id"]
        by_year.setdefault(("landsat", year), {})[item["id"]] = (folder, item, crop_document(stac))
    return by_year


def supplement_qa(path):
    plan = load(path)
    allowed = {(year, item["id"]): item for year, item, _, _ in acquisition_plan()}
    rows = plan["assets"]
    keys = {(row["year"], row["scene"]) for row in rows}
    if len(keys) != len(rows) or not keys <= allowed.keys() or not 0 < sum(row["bytes"] for row in rows) == plan["bytes"] <= 2_000_000:
        raise ValueError("LANDSAT_QA_SUPPLEMENT_SCOPE_INVALID")
    if any(allowed[(row["year"], row["scene"])]["assets"]["qa_radsat"]["href"] != row["uri"] for row in rows):
        raise ValueError("LANDSAT_QA_SUPPLEMENT_SOURCE_MISMATCH")
    provider = PlanetaryComputer()
    verified = []
    with worker_lock(path.with_suffix(".lock")):
        for row in rows:
            entry = allowed[(row["year"], row["scene"])]
            original = SCENES / str(row["year"]) / row["scene"] / "qa_radsat.tif"
            verified.append(get_asset(provider, entry["assets"]["qa_radsat"], original, expected=(row["bytes"], row["etag"])))
        checkpoint(path.with_name("qa-completion.json"), encode({"plan": pin(path, Path(".")), "assets": verified,
                                                                 "bytes": plan["bytes"], "checked_at": utcnow()}))


def source_item(folder, sensor, year, item, catalog):
    receipt = folder / "scene-receipt.json"
    verified = load(receipt)
    assets = {name: crop_document(entry) for name, entry in verified["assets"].items()}
    if sensor == "sentinel-2":
        catalog = crop_document(verified["stac_page"])
        entries = load(Pin.model_validate(catalog).local(Path(".")))["features"]
        item = next(row for row in entries if row["id"] == verified["scene"])
    qa = "scl" if sensor == "sentinel-2" else "qa_pixel"
    bands = S2 if sensor == "sentinel-2" else LS
    if item["id"] != verified["scene"] or item["properties"]["datetime"][:4] != str(year) or set(assets) != {*bands, qa}:
        raise ValueError("RECEIPT_DOES_NOT_MATCH_SENSOR_AND_YEAR")
    for name in (*bands, qa):
        if item["assets"][name]["href"] != verified["assets"][name]["uri"]:
            raise ValueError("RECEIPT_DOES_NOT_MATCH_STAC_ASSET")
    if sensor == "landsat":
        supplement = landsat_qa(item, folder)
        if supplement:
            assets["qa_radsat"] = supplement
    scale = [float(item["assets"][name]["raster:bands"][0]["scale"]) for name in bands]
    offset = [float(item["assets"][name]["raster:bands"][0]["offset"]) for name in bands]
    return item["id"], {"assets": assets, "catalog": catalog, "receipt": pin(receipt, Path(".")),
                       "observed_at": item["properties"]["datetime"], "scale": scale, "offset": offset}


def open_raster(stack, asset, expected, *, root=Path(".")):
    location = Pin.model_validate(asset).local(root)
    raster = stack.enter_context(rasterio.open(location))
    if not raster.crs or not raster.crs.is_projected or raster.count != 1 or raster.res != (expected, expected):
        raise ValueError("ORIGINAL_GRID_MISMATCH")
    return raster


def sample_stack(stack, source, grid, sensor, bands, *, root=Path(".")):
    qa_band = "scl" if sensor == "sentinel-2" else "qa_pixel"
    assets = source["assets"]
    quality = open_raster(stack, assets[qa_band], 20 if sensor == "sentinel-2" else 30, root=root)
    qa = quality_view(stack, quality, grid, 0 if sensor == "sentinel-2" else 1).read(1)
    values = []
    for index, name in enumerate(bands):
        resolution = (10 if index < 4 else 20) if sensor == "sentinel-2" else 30
        band = open_raster(stack, assets[name], resolution, root=root)
        warp = stack.enter_context(WarpedVRT(band, **grid, nodata=0, resampling=Resampling.nearest))
        values.append(warp.read(1))
    physical = np.logical_and.reduce([value > 0 for value in values])
    physical &= (qa > 0) if sensor == "sentinel-2" else ((qa & 1) == 0)
    radsat = None
    if "qa_radsat" in assets:
        source_qa = open_raster(stack, assets["qa_radsat"], 30, root=root)
        radsat = quality_view(stack, source_qa, grid, RADSAT_UNKNOWN).read(1)
    return values, physical, usable_quality(sensor, qa, radsat)


def measure(sensor, year, selected, grid, inside, root):
    bands = S2 if sensor == "sentinel-2" else LS
    folder = root / sensor / str(year)
    folder.mkdir(parents=True, exist_ok=True)
    held = dict(source_item(folder, sensor, year, item, stac) for folder, item, stac in selected.values())
    receipt = folder / "receipt.json"
    if receipt.is_file():
        previous = load(receipt)
        if (previous["native_receipts"] == held and previous["qa_policy"] == QA_VERSION
                and previous["resolution_m"] == SCALE and previous["boundary_sha256"] == SNAPSHOT_SHA256):
            for asset in previous["mosaics"].values():
                Pin.model_validate(asset).local(Path("."))
            print(sensor, year, "REUSED_VERIFIED_MOSAIC", flush=True)
            return previous
    physical, clear = np.zeros_like(inside), np.zeros_like(inside)
    mosaic = np.full((6, *inside.shape), np.nan, dtype="float32")
    support = np.zeros_like(inside, dtype="uint16")
    for _, source in sorted(held.items(), key=lambda row: (row[1]["observed_at"], row[0])):
        with ExitStack() as stack:
            values, available, usable = sample_stack(stack, source, grid, sensor, bands)
            take = inside & available & usable
            first = take & ~clear
            for index, image in enumerate(values):
                mosaic[index, first] = image[first] * source["scale"][index] + source["offset"][index]
            physical |= inside & available
            clear |= take
            support += take
    total = int(inside.sum())
    stages = {}
    for name, data, dtype, missing in (
        ("reflectance", mosaic, "float32", np.nan),
        ("support", np.stack((inside, physical, clear, support)).astype("uint16"), "uint16", 65535),
    ):
        path = folder / f"{name}.tif"
        partial = folder / f".{name}.tmp.tif"
        with rasterio.open(partial, "w", **raster_profile(grid, data.shape[0], dtype, missing)) as output:
            output.write(data)
        partial.replace(path)
        stages[name] = pin(path, Path("."))
    physical_count, clear_count = int(physical.sum()), int(clear.sum())
    ready = physical_count / total >= PHYSICAL_MIN and clear_count / total >= CLEAR_MIN
    record = {"sensor": sensor, "year": year, "qa_policy": QA_VERSION, "resolution_m": SCALE,
              "grid_method": "EPSG:6933 nearest native sample on complete One Map Banten AOI",
              "boundary_sha256": SNAPSHOT_SHA256, "native_receipts": held, "mosaics": stages,
              "aoi_pixels": total, "physical_pixels": physical_count, "clear_pixels": clear_count,
              "physical_fraction": physical_count / total, "clear_fraction": clear_count / total,
              "scene_count": len(held), "radsat_scenes": sum("qa_radsat" in s["assets"] for s in held.values()),
              "training_gate": "COVERAGE_PASSED_REVIEW_REFERENCE" if ready else "QUALITY_BLOCKED",
              "checked_at": utcnow()}
    checkpoint(receipt, encode(record))
    print(sensor, year, len(held), round(100 * physical_count / total, 2),
          round(100 * clear_count / total, 2), record["radsat_scenes"], flush=True)
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--years", type=int, nargs="+", default=list(range(2020, 2026)))
    parser.add_argument("--output", type=Path, default=STAGING / "annual")
    parser.add_argument("--qa-head-plan", type=Path)
    args = parser.parse_args(argv)
    if args.qa_head_plan:
        supplement_qa(args.qa_head_plan)
    geom = transform(PROJECT, boundary())
    grid = equal_area_grid(geom, SCALE)
    inside = geometry_mask([mapping(geom)], (grid["height"], grid["width"]), grid["transform"], invert=True)
    candidates = ordered_scenes()
    args.output.mkdir(parents=True, exist_ok=True)
    runs = [(sensor, year) for year in sorted(set(args.years), reverse=True) for sensor in ("sentinel-2", "landsat")]
    with worker_lock(args.output / "worker.lock"), ThreadPoolExecutor(max_workers=2) as pool:
        pending = {key: pool.submit(measure, *key, candidates[key], grid, inside, args.output) for key in runs}
        records = [future.result() for future in pending.values()]
    checkpoint(args.output / "coverage.json", encode({"rows": records, "thresholds": {
        "physical_fraction": PHYSICAL_MIN, "clear_fraction": CLEAR_MIN},
        "training_started": False, "production_deployment": "INDEPENDENT_VALIDATION_AND_HUMAN_APPROVAL_REQUIRED"}))


if __name__ == "__main__":
    main()
