"""Publish QA-screened West Java optical previews from local annual batches."""

import json
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from io import BytesIO
from itertools import combinations
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT

from services.datahub.westjava_annual_coverage import band_on_grid
from services.datahub.westjava_native import ROOT
from services.lcluc.annual_inputs import Pin
from services.lcluc.banten_sentinel_explorer import QUALITY_PALETTE, rgba_categories, rgba_index
from services.lcluc.classifiers import CLEAR_SCL
from services.lcluc.province_esri import SNAPSHOT_SHA256, YEARS, digest, write_json
from services.lcluc.province_esri_preview import OUTPUT as ESRI_DISPLAY
from services.lcluc.province_esri_preview import preview_grid
from services.lcluc.province_optical_contract import LAYERS, SCHEMA, index_path
from services.lcluc.province_optical_plan import boundary
from services.lcluc.regional_mosaic import CLOUD_MASK, LANDSAT_RADSAT_MASK
from services.lcluc.westjava_native_intake import asset_pin, parse_calibration

INDEX = index_path("west_java")
OUTPUT = INDEX.parent
S2 = ("B02", "B03", "B04", "B08", "B11", "B12")
LANDSAT = ("blue", "green", "red", "nir08", "swir16", "swir22")
RGB = {
    "natural": (2, 1, 0),
    "cir": (3, 2, 1),
    "agriculture": (4, 3, 0),
    "urban": (5, 4, 2),
    "swir": (5, 3, 2),
}
INDICES = {
    "ndvi": (3, 2),
    "ndwi": (1, 3),
    "ndmi": (3, 4),
    "mndwi": (1, 4),
    "nbr": (3, 5),
}


def read_pin(root, row, *, verify=False):
    pin = Pin.model_validate(asset_pin(row))
    path = pin.source_path(root)
    if path.stat().st_size != pin.bytes or (verify and digest(path) != pin.sha256):
        raise ValueError("West Java optical asset integrity mismatch")
    return path


def display_band(path, grid):
    """Use an existing reflectance overview finer than the web display grid."""
    with rasterio.open(path) as source:
        # Use only radiometric overviews here. The QA masks use native pixels.
        scale = grid["transform"].a / max(source.res)
        level = max(
            (i for i, factor in enumerate(source.overviews(1)) if factor <= scale), default=-1
        )
    options = {"OVERVIEW_LEVEL": level if level >= 0 else "NONE"}
    with rasterio.open(path, **options) as source:
        with WarpedVRT(
            source, **grid, src_nodata=0, nodata=0, resampling=Resampling.nearest
        ) as vrt:
            return vrt.read(1)


def mosaic(root, sensor, year, grid, inside, expected_batch):
    batch_path = root / ROOT / sensor / str(year) / "batch-complete.json"
    batch_digest = digest(batch_path)
    batch = json.loads(batch_path.read_bytes())
    if batch_digest != expected_batch or (
        batch["schema_version"],
        batch["region"],
        batch["sensor"],
        batch["year"],
    ) != ("westjava-native-batch/1", "west_java", sensor, year):
        raise ValueError("West Java optical batch and coverage audit do not match")
    sentinel = sensor == "sentinel-2"
    band_keys = S2 if sentinel else LANDSAT
    qa_key, qa_nodata = ("SCL", 0) if sentinel else ("qa_pixel", 1)
    stack = np.zeros((6, *inside.shape), dtype=np.float32)
    clear = np.zeros_like(inside)
    physical = np.zeros_like(inside)
    cloud = np.zeros_like(inside)
    shadow = np.zeros_like(inside)
    scenes = []
    for receipt in batch["scenes"]:
        scene = json.loads(read_pin(root, receipt, verify=True).read_bytes())
        item = json.loads(read_pin(root, scene["stac"], verify=True).read_bytes())
        if (scene["region"], scene["sensor"], scene["year"], scene["scene_id"]) != (
            "west_java",
            sensor,
            year,
            item["id"],
        ):
            raise ValueError("West Java optical scene identity mismatch")
        assets = scene["assets"]
        paths = {name: read_pin(root, row) for name, row in assets.items()}
        if sentinel:
            xml = read_pin(root, assets["product-metadata"], verify=True)
            calibration = parse_calibration(xml, item, assets["product-metadata"]["uri"])
            scales, offsets = calibration["scale"], calibration["offset"]
        else:
            scales, offsets = (0.0000275,) * 6, (-0.2,) * 6
        qa = band_on_grid(paths[qa_key], grid, qa_nodata)
        present = inside & ((qa != 0) if sentinel else ((qa & 1) == 0))
        if sentinel:
            good = np.isin(qa, CLEAR_SCL)
        else:
            saturation = band_on_grid(paths["qa_radsat"], grid, 0)
            good = ((qa & CLOUD_MASK) == 0) & ((saturation & LANDSAT_RADSAT_MASK) == 0)
        if present.any():
            values = [display_band(paths[key], grid) for key in band_keys]
            for values_for_band in values:
                present &= values_for_band > 0
            use = present & good & ~clear
            for index, values_for_band in enumerate(values):
                stack[index, use] = values_for_band[use] * scales[index] + offsets[index]
            clear |= use
            physical |= present
            if sentinel:
                cloud |= present & np.isin(qa, (8, 9, 10))
                shadow |= present & (qa == 3)
        scenes.append(
            {
                "id": scene["scene_id"],
                "date": item["properties"]["datetime"][:10],
                "receipt_sha256": receipt["sha256"],
            }
        )
    if not clear.any() or len({scene["id"] for scene in scenes}) != len(scenes):
        raise ValueError("West Java optical clear coverage or scene list is invalid")
    quality = np.zeros(inside.shape, dtype=np.uint8)
    quality[inside & ~clear] = 3
    quality[shadow & ~clear] = 2
    quality[cloud & ~clear] = 1
    return stack, clear, physical, quality, scenes, batch_digest


def index_image(layer, bands, clear):
    a, b = [np.maximum(bands[index], 0) for index in INDICES[layer]]
    denominator = a + b
    return np.divide(
        a - b, denominator, out=np.full_like(a, np.nan), where=clear & (denominator > 0)
    )


def encode(pixels):
    png = BytesIO()
    Image.fromarray(pixels).save(png, format="PNG")
    return png.getvalue()


def render(sensor, layer, bands, clear, physical, quality, inside):
    pixels = np.zeros((*inside.shape, 4), dtype=np.uint8)
    if layer == "quality":
        if sensor == "sentinel-2":
            return encode(rgba_categories(quality, QUALITY_PALETTE))
        pixels[inside & ~physical] = (99, 102, 112, 220)
        pixels[physical & ~clear] = (226, 154, 43, 215)
        pixels[clear] = (20, 124, 88, 180)
    elif layer in RGB:
        for channel, index in enumerate(RGB[layer]):
            pixels[:, :, channel][clear] = np.rint(
                np.sqrt(bands[index, clear].clip(0, 0.32) / 0.32) * 255
            ).astype(np.uint8)
        pixels[:, :, 3][clear] = 255
    else:
        return encode(rgba_index(index_image(layer, bands, clear)))
    return encode(pixels)


def write_asset(root, sensor, year, layer, content):
    checksum = sha256(content).hexdigest()
    path = OUTPUT / f"{sensor}-{year}-{layer}-{checksum}.png"
    with NamedTemporaryFile(dir=root / OUTPUT, suffix=".part", delete=False) as file:
        temporary = Path(file.name)
        file.write(content)
    try:
        temporary.replace(root / path)
    finally:
        temporary.unlink(missing_ok=True)
    return {"path": path.as_posix(), "bytes": len(content), "sha256": checksum}


def publish_year(root, sensor, year, grid, inside, coverage):
    if coverage["boundary_sha256"] != SNAPSHOT_SHA256:
        raise ValueError("West Java optical coverage boundary mismatch")
    bands, clear, physical, quality, scenes, pin = mosaic(
        root, sensor, year, grid, inside, coverage["batch_sha256"]
    )
    result = {
        "batch_sha256": pin,
        "scene_count": len(scenes),
        "scenes": scenes,
        "display_clear_pct": 100 * int(clear.sum()) / int(inside.sum()),
        "coverage_audit_valid_pct": coverage["eligible_pct"],
        "layers": {
            layer: write_asset(
                root,
                sensor,
                year,
                layer,
                render(sensor, layer, bands, clear, physical, quality, inside),
            )
            for layer in LAYERS[sensor]
        },
    }
    print(sensor, year, len(scenes), round(result["display_clear_pct"], 2), flush=True)
    return result, index_image("ndvi", bands, clear) if sensor == "landsat" else None


def publish_comparisons(root, esri, ndvi):
    directory = root / ESRI_DISPLAY / "west_java"
    annual = {}
    for year in YEARS:
        pin = esri["years"][str(year)]
        path = directory / f"esri-{year}-{pin['sha256']}.png"
        if path.stat().st_size != pin["bytes"] or digest(path) != pin["sha256"]:
            raise ValueError("West Java Esri display hash mismatch")
        with Image.open(path) as image:
            annual[year] = np.asarray(image.convert("RGBA"))
    comparisons = {sensor: {} for sensor in LAYERS}
    for start, end in combinations(YEARS, 2):
        first, last = annual[start], annual[end]
        valid = (first[:, :, 3] != 0) & (last[:, :, 3] != 0)
        for image in (first, last):
            valid &= ~np.all(image[:, :, :3] == 97, axis=-1)
        change = valid & np.any(first[:, :, :3] != last[:, :, :3], axis=-1)
        delta = ndvi[end] - ndvi[start]
        direction = np.zeros(delta.shape, dtype=np.uint8)
        direction[delta <= -0.20] = 1
        direction[delta >= 0.20] = 2
        key = f"{start}-{end}"
        comparisons["sentinel-2"][key] = write_asset(
            root,
            "sentinel-2",
            key,
            "change",
            encode(rgba_categories(change, {1: (242, 32, 128, 220)})),
        )
        comparisons["landsat"][key] = write_asset(
            root,
            "landsat",
            key,
            "change",
            encode(rgba_categories(direction, {1: (231, 76, 43, 215), 2: (31, 161, 108, 215)})),
        )
    return comparisons


def publish(root=Path(".")):
    from services.lcluc.westjava_esri_statistics import OPTICAL

    geometry = boundary(root, province="west_java")
    affine, inside, bounds, display_resolution = preview_grid(geometry)
    esri = json.loads((root / ESRI_DISPLAY / "west_java" / "index.json").read_bytes())
    if esri["boundary_sha256"] != SNAPSHOT_SHA256 or esri["bounds"] != bounds:
        raise ValueError("West Java optical and land-cover display grid mismatch")
    evidence = json.loads((root / OPTICAL).read_bytes())["rows"]
    coverage = {(row["sensor"], row["year"]): row for row in evidence}
    grid = dict(crs="EPSG:3857", height=inside.shape[0], width=inside.shape[1], transform=affine)
    (root / OUTPUT).mkdir(exist_ok=True, parents=True)
    result = {
        "schema_version": SCHEMA,
        "region": "west_java",
        "bounds": bounds,
        "boundary_sha256": SNAPSHOT_SHA256,
        "preview_resolution_map_m": display_resolution,
        "sensors": {},
    }
    with ProcessPoolExecutor(max_workers=3) as pool:
        pending = {
            (sensor, year): pool.submit(
                publish_year, root, sensor, year, grid, inside, coverage[sensor, year]
            )
            for year in YEARS
            for sensor in LAYERS
        }
        ndvi = {}
        for sensor in LAYERS:
            result["sensors"][sensor] = {}
            for year in YEARS:
                result["sensors"][sensor][year], values = pending[sensor, year].result()
                if values is not None:
                    ndvi[year] = values
    result["changes"] = publish_comparisons(root, esri, ndvi)
    write_json(root / INDEX, result)


if __name__ == "__main__":
    publish()
