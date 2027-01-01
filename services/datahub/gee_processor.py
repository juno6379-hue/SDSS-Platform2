"""Process an intake-pinned Banten optical batch without fetching or publishing data."""

import argparse
import json
from contextlib import ExitStack
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import numpy as np
import rasterio
from affine import Affine
from pydantic import Field, PositiveInt
from pyproj import Transformer
from rasterio.crs import CRS
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.io import MemoryFile
from rasterio.shutil import copy as raster_copy
from rasterio.warp import reproject
from rasterio.windows import Window, bounds
from shapely import force_2d
from shapely.geometry import box, mapping
from shapely.ops import transform

from services.datahub.banten_gee_priority_optical import PROFILE, SCOPE, load_support
from services.datahub.collection_pipeline import Collection, checkpoint, encode, pin, worker_lock
from services.datahub.collection_sources import CollectionBlocked, canonical_digest
from services.lcluc.annual_inputs import Bands, Input, Pin, Sensor, Sha
from services.lcluc.annual_rasters import equal_area_grid
from services.lcluc.optical_quality import QA_VERSION, RADSAT_UNKNOWN, usable_quality
from services.lcluc.province_optical_plan import PROJECT

RECIPE_ID = "gee-optical-gap-reflectance"
RECIPE_VERSION = "1.0.0"
RECEIPT_SCHEMA = "sdss-gee-processing-receipt/1"
PROCESSED_SCHEMA = "lcluc-processed-input/1"
STATUS = "PROCESSED_PRIVATE_REVIEW"
EQUAL_AREA = "EPSG:6933"
INDEX_NAMES = ("NDVI", "EVI", "NDWI", "MNDWI", "NDMI", "NDBI", "NBR")
MAX_CELLS_PER_TILE = 65_536
MAX_NATIVE_CELLS = 1024**2

S2 = ("B2", "B3", "B4", "B8", "B11", "B12")
PROFILES = {
    "gee-sentinel-2-l2a": ("sentinel-2", S2, "SCL", 0.0001, 0.0),
    "gee-landsat-8-sr": ("landsat", Bands["landsat"], "QA_PIXEL", 0.0000275, -0.2),
    "gee-landsat-9-sr": ("landsat", Bands["landsat"], "QA_PIXEL", 0.0000275, -0.2),
}


class Grid(Input):
    crs: Literal["EPSG:6933"]
    affine: tuple[float, float, float, float, float, float]
    width: PositiveInt
    height: PositiveInt
    pixel_m: Literal[30, 100]


class Tile(Input):
    tile: str
    source_asset: str
    observed_at: datetime
    source_revision: str
    source_pins: dict[str, Pin]
    grid: Grid
    native_pixel_size_m: dict[str, int]
    assets: dict[str, Pin]
    inside_cells: int = Field(ge=0)
    physical_cells: int = Field(ge=0)
    valid_cells: int = Field(ge=0)
    valid_cells_in_prior_gap: int = Field(ge=0)


class ProcessedInput(Input):
    schema_version: Literal["lcluc-processed-input/1"]
    region: Literal["banten"]
    sensor: Sensor
    year: int = Field(ge=2017, le=2100)
    source_plan_id: Sha
    source_receipt_sha256: Sha
    boundary_sha256: Sha
    source_support_sha256: Sha
    recipe_id: Literal["gee-optical-gap-reflectance"]
    recipe_version: Literal["1.0.0"]
    recipe_sha256: Sha
    qa_policy: Literal["native-mask-before-resampling-v2"]
    reflectance_scale_applied: Literal[True]
    taxonomy_sha256: None = None
    training_approval: None = None
    tiles: list[Tile] = Field(min_length=1, max_length=4)


def grid_record(grid, pixel_m):
    return Grid(crs=grid["crs"], affine=grid["transform"][:6], width=grid["width"],
                height=grid["height"], pixel_m=pixel_m)


def geometry_cells(geo, grid):
    return geometry_mask([mapping(geo)], out_shape=(grid["height"], grid["width"]),
                         transform=grid["transform"], invert=True)


def source_grid(src):
    return {"crs": src.crs, "transform": src.transform, "width": src.width, "height": src.height}


def warp_array(values, native, target, fill, resampling=Resampling.nearest, *, src_nodata=None):
    result = np.full((target["height"], target["width"]), fill, dtype=values.dtype)
    reproject(values, result, src_crs=native["crs"], src_transform=native["transform"],
              src_nodata=src_nodata, dst_crs=target["crs"], dst_transform=target["transform"],
              dst_nodata=fill, resampling=resampling)
    return result


def native_reflectance(sensor, source, qa, saturation, scale, offset):
    """Mask before interpolation; valid scaled negative Landsat values remain valid."""
    grid = source_grid(source)
    raw = source.read(1, masked=True)
    qa_fill = 0 if sensor == "sentinel-2" else 1
    quality = warp_array(qa.read(1, masked=True).filled(qa_fill), source_grid(qa), grid, qa_fill)
    radsat = (warp_array(saturation.read(1, masked=True).filled(RADSAT_UNKNOWN),
                         source_grid(saturation), grid, RADSAT_UNKNOWN)
              if saturation is not None else None)
    physical = ~np.ma.getmaskarray(raw) & (raw.data > 0)
    clear = physical & usable_quality(sensor, quality, radsat)
    reflectance = raw.data.astype("float32") * np.float32(scale) + np.float32(offset)
    reflectance[~clear] = np.nan
    return reflectance, physical, clear


def index_cube(data):
    blue, green, red, nir, swir1, swir2 = data
    pairs = (
        (nir - red, nir + red),
        (2.5 * (nir - red), nir + 6 * red - 7.5 * blue + 1),
        (green - nir, green + nir),
        (green - swir1, green + swir1),
        (nir - swir1, nir + swir1),
        (swir1 - nir, swir1 + nir),
        (nir - swir2, nir + swir2),
    )
    return np.stack([np.divide(a, b, out=np.full_like(a, np.nan), where=np.isfinite(b) & (b != 0))
                     for a, b in pairs])


def write_cog(output, folder, grid, values, descriptions, nodata=None):
    cube = values if values.ndim == 3 else values[None, ...]
    with MemoryFile() as memory:
        with memory.open(**grid, driver="GTiff", dtype=cube.dtype, count=len(cube), nodata=nodata) as work:
            work.write(cube)
            work.descriptions = descriptions
        with memory.open() as work:
            raster_copy(work, output, driver="COG", BLOCKSIZE=256, COMPRESS="DEFLATE",
                        OVERVIEWS="AUTO", RESAMPLING="NEAREST")
    with rasterio.open(output) as result:
        if (result.tags(ns="IMAGE_STRUCTURE").get("LAYOUT") != "COG" or result.descriptions != descriptions
                or result.shape != tuple(cube.shape[1:]) or result.transform != grid["transform"]):
            raise CollectionBlocked("GEE_PROCESSOR_COG_READBACK_FAILED")
    return Pin.model_validate(pin(output, folder))


def read_source(stack, folder, sealed, grid_spec):
    source = stack.enter_context(rasterio.open(sealed.local(folder)))
    t = grid_spec["affineTransform"]
    planned = Affine(t["scaleX"], t["shearX"], t["translateX"], t["shearY"], t["scaleY"], t["translateY"])
    if (source.count != 1 or np.dtype(source.dtypes[0]).kind not in "ui"
            or source.crs != CRS.from_user_input(grid_spec["crsCode"]) or source.transform != planned
            or source.shape != (grid_spec["dimensions"]["height"], grid_spec["dimensions"]["width"])
            or source.width * source.height > MAX_NATIVE_CELLS
            or planned.a <= 0 or planned.e != -planned.a or planned.b != 0 or planned.d != 0):
        raise CollectionBlocked("GEE_PROCESSOR_NATIVE_GRID_INVALID")
    return source


def open_tile(stack, folder, selected, prefix, pins, names):
    sources, source_pins = {}, {}
    for idx, group in enumerate(selected["window_groups"], 1):
        role = f"{prefix}-g{idx:02d}"
        for band in group["bands"]:
            key = f"{role}-{band.lower().replace('_', '-')}"
            if band not in names or band in sources or key not in pins:
                raise CollectionBlocked("GEE_PROCESSOR_BAND_BINDING_INVALID")
            source_pins[band] = Pin.model_validate(pins[key])
            sources[band] = read_source(stack, folder, source_pins[band], group["grid"])
    if set(sources) != names:
        raise CollectionBlocked("GEE_PROCESSOR_BAND_BINDING_INVALID")
    return sources, source_pins


def process_tile(folder, stage, selected, i, pins, profile, geo, grid, baseline, resolution):
    sensor, bands, qa_band, scale, offset = profile
    prefix = f"scene-{i:02d}"
    tile_dir = stage / prefix
    tile_dir.mkdir()
    inside = geometry_cells(geo, grid)
    physical, clear = inside.copy(), inside.copy()
    norm, assets, sizes = [], {}, {}
    names = {*bands, qa_band} | ({"QA_RADSAT"} if sensor == "landsat" else set())
    with ExitStack() as stack:
        sources, source_pins = open_tile(stack, folder, selected, prefix, pins, names)
        for label, band in zip(Bands[sensor], bands, strict=True):
            src = sources[band]
            native = source_grid(src)
            pixels, present, valid = native_reflectance(sensor, src, sources[qa_band],
                                                        sources.get("QA_RADSAT"), scale, offset)
            sizes[label] = int(src.res[0])
            aligned = warp_array(pixels, native, grid, np.nan, Resampling.bilinear, src_nodata=np.nan)
            physical &= warp_array(present.astype("uint8"), native, grid, 0).astype(bool)
            clear &= warp_array(valid.astype("uint8"), native, grid, 0).astype(bool) & np.isfinite(aligned)
            norm.append(aligned)
            native_transform = Transformer.from_crs(EQUAL_AREA, src.crs, always_xy=True).transform
            native_geometry = transform(native_transform, geo)
            pixels[~geometry_cells(native_geometry, native)] = np.nan
            role = f"native-{label.lower().replace('_', '-')}"
            assets[role] = write_cog(tile_dir / f"{role}.tif", stage, native, pixels, (label,), np.nan)
    image = np.stack(norm)
    image[:, ~clear] = np.nan
    prior_window = Window(*selected["support_window"])
    prior = warp_array(baseline.read(3, window=prior_window),
                       {"crs": baseline.crs, "transform": baseline.window_transform(prior_window)}, grid, 0)
    status = np.where(inside, 1 + physical.astype("uint8") + clear.astype("uint8"), 0).astype("uint8")
    support = np.stack([status, physical.astype("uint8"), clear.astype("uint8")])
    payloads = (("reflectance", image, Bands[sensor], np.nan),
                ("support", support, ("cell_status", "physical_observations", "valid_observations"), None),
                ("indices", index_cube(image), INDEX_NAMES, np.nan))
    for role, data, descriptions, nodata in payloads:
        assets[role] = write_cog(tile_dir / f"{role}.tif", stage, grid, data, descriptions, nodata)
    return Tile(tile=prefix, source_asset=selected["id"], observed_at=selected["acquired"],
                source_revision=selected["updated_at"], source_pins=source_pins, grid=grid_record(grid, resolution),
                native_pixel_size_m=sizes, assets=assets, inside_cells=int(inside.sum()),
                physical_cells=int(physical.sum()), valid_cells=int(clear.sum()),
                valid_cells_in_prior_gap=int((clear & ~prior.astype(bool)).sum()))


def collection_inputs(collection, plan_id):
    folder, plan = collection.load(plan_id)
    receipt_path = folder / "receipt.json"
    if not receipt_path.is_file():
        raise CollectionBlocked("GEE_PROCESSOR_NO_QC_RECEIPT")
    raw = receipt_path.read_bytes()
    receipt = json.loads(raw)
    qc = receipt.get("qc", {})
    profile = PROFILES.get(plan["source"]["id"])
    if (profile is None or plan["region"] != "banten" or plan["source"].get("scope") != SCOPE
            or receipt.get("status") not in {"STAGING_VALIDATED", "REGISTERED_PRIVATE"}
            or receipt.get("source") != plan["source"] or receipt.get("boundary_sha256") != plan["boundary_sha256"]
            or qc.get("technical_profile") != PROFILE or qc.get("status") != "PASS"
            or qc.get("source_masks_verified") is not True or not 1 <= len(plan["selected"]) <= 4):
        raise CollectionBlocked("GEE_PROCESSOR_PINNED_OPTICAL_QC_REQUIRED")
    year = plan["source"]["reference_year"]
    if any(datetime.fromisoformat(row["acquired"]).year != year or not row.get("updated_at")
           for row in plan["selected"]):
        raise CollectionBlocked("GEE_PROCESSOR_SAME_YEAR_REQUIRED")
    return folder, plan, receipt, sha256(raw).hexdigest(), profile


def candidate_core(selected, baseline, boundary, cores, resolution):
    window = Window(*selected["support_window"])
    if (min(window.col_off, window.row_off) < 0 or not 0 < window.width <= 48 or not 0 < window.height <= 48
            or tuple(window.flatten()) != tuple(int(value) for value in window.flatten())
            or window.col_off + window.width > baseline.width or window.row_off + window.height > baseline.height):
        raise CollectionBlocked("GEE_PROCESSOR_SUPPORT_WINDOW_INVALID")
    core = box(*bounds(window, baseline.transform))
    if any(held.intersection(core).area > 0 for held in cores):
        raise CollectionBlocked("GEE_PROCESSOR_OVERLAPPING_TILES")
    geo = boundary.intersection(core)
    if geo.is_empty or geo.area == 0:
        raise CollectionBlocked("GEE_PROCESSOR_WINDOW_OUTSIDE_BANTEN")
    grid = equal_area_grid(core, resolution)
    if grid["width"] * grid["height"] > MAX_CELLS_PER_TILE:
        raise CollectionBlocked("GEE_PROCESSOR_CELL_CAP")
    return core, geo, grid


def verify_processed(folder, processed_id):
    receipt = json.loads((folder / "receipt.json").read_bytes())
    if receipt.get("processed_id") != processed_id or receipt.get("status") != STATUS:
        raise CollectionBlocked("GEE_PROCESSOR_RECEIPT_MISMATCH")
    manifest = ProcessedInput.model_validate_json(Pin.model_validate(receipt["manifest"]).local(folder).read_bytes())
    for tile in manifest.tiles:
        for item in tile.assets.values():
            item.local(folder)
    return receipt


def process_plan(collection, plan_id, output, *, resolution=30):
    """Replay an intake receipt against fixed AOI windows and produce immutable private review files."""
    if resolution not in {30, 100}:
        raise CollectionBlocked("GEE_PROCESSOR_GRID_REQUIRED")
    folder, plan, receipt, receipt_sha, profile = collection_inputs(collection, plan_id)
    sensor, year = profile[0], plan["source"]["reference_year"]
    support = load_support(collection.root, sensor, year)
    if plan["source"]["support_sha256"] != support.sha256:
        raise CollectionBlocked("GEE_PROCESSOR_BASELINE_CHANGED")
    geo, boundary_hash = collection.polygon("banten", plan["boundary_sha256"])
    geo = transform(PROJECT, force_2d(geo))
    recipe = {"id": RECIPE_ID, "version": RECIPE_VERSION, "qa_policy": QA_VERSION,
              "code_sha256": sha256(Path(__file__).read_text(encoding="utf-8").encode("utf-8")).hexdigest(),
              "pre_mask": "native_qa_and_positive_dn_before_bilinear",
              "spectral_scale": profile[-2], "spectral_offset": profile[-1]}
    recipe_sha = canonical_digest(recipe)
    process_id = canonical_digest({"plan": plan_id, "receipt": receipt_sha, "resolution": resolution,
                                   "recipe": recipe_sha})
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    destination = output / process_id
    with worker_lock(output / ".locks" / process_id):
        if destination.exists():
            return verify_processed(destination, process_id)
        with TemporaryDirectory(dir=output, prefix=".gee-review-") as temporary:
            stage = Path(temporary) / "result"
            stage.mkdir()
            tiles, cores = [], []
            with rasterio.open(support.local(collection.root)) as base:
                if base.crs != CRS.from_user_input(EQUAL_AREA) or base.res != (100, 100) or base.count < 3:
                    raise CollectionBlocked("GEE_PROCESSOR_BASELINE_GRID_INVALID")
                for i, row in enumerate(plan["selected"], 1):
                    core, tile_geo, grid = candidate_core(row, base, geo, cores, resolution)
                    tiles.append(process_tile(folder, stage, row, i, receipt["standard_assets"], profile,
                                              tile_geo, grid, base, resolution))
                    cores.append(core)
            inside, physical, valid, prior_gap = (
                sum(getattr(tile, field) for tile in tiles)
                for field in ("inside_cells", "physical_cells", "valid_cells", "valid_cells_in_prior_gap")
            )
            if not 0 < valid <= physical <= inside:
                raise CollectionBlocked("GEE_PROCESSOR_NO_VALID_REVIEW_CELLS")
            manifest = ProcessedInput(schema_version=PROCESSED_SCHEMA, region="banten", sensor=sensor, year=year,
                                      source_plan_id=plan_id, source_receipt_sha256=receipt_sha,
                                      boundary_sha256=boundary_hash, source_support_sha256=support.sha256,
                                      recipe_id=RECIPE_ID, recipe_version=RECIPE_VERSION, recipe_sha256=recipe_sha,
                                      qa_policy=QA_VERSION, reflectance_scale_applied=True, tiles=tiles)
            checkpoint(stage / "processed-input.json", encode(manifest.model_dump(mode="json")))
            qc = {"status": "PASS_TILE_SCOPE", "scope": "BANTEN_PINNED_PRIORITY_WINDOWS",
                  "inside_cells": inside, "physical_cells": physical, "valid_cells": valid,
                  "valid_cells_in_prior_gap": prior_gap, "physical_fraction": physical / inside,
                  "valid_fraction": valid / inside, "independent_accuracy": None}
            result = {"schema": RECEIPT_SCHEMA, "processed_id": process_id, "plan_id": plan_id,
                      "status": STATUS, "sensor": sensor, "year": year, "grid_m": resolution,
                      "recipe": recipe | {"sha256": recipe_sha}, "qc": qc,
                      "evidence_level": "VERIFIED_REAL", "tiles": len(tiles),
                      "distinct_source_scenes": len({tile.source_asset for tile in tiles}),
                      "manifest": pin(stage / "processed-input.json", stage),
                      "training_gate": "BLOCKED_APPROVAL_AND_INDEPENDENT_VALIDATION_REQUIRED",
                      "registered": False}
            checkpoint(stage / "receipt.json", encode(result))
            stage.rename(destination)
    return verify_processed(destination, process_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan_id")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resolution", type=int, choices=(30, 100), default=30)
    args = parser.parse_args()
    try:
        result = process_plan(Collection(args.root, args.workspace), args.plan_id, args.output,
                              resolution=args.resolution)
    except (CollectionBlocked, FileNotFoundError, ValueError) as error:
        print(json.dumps({"status": "BLOCKED", "reason": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
