"""Publish six-province Esri map previews from the held annual COGs."""

import json
from hashlib import sha256
from io import BytesIO
from math import ceil, floor
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT
from shapely.geometry import mapping, shape
from shapely.ops import transform

from services.lcluc.banten_esri_preview import WEB, WGS
from services.lcluc.province_esri import (
    BASE,
    DEST,
    SNAPSHOT_SHA256,
    SOURCE,
    YEAR_ENDS,
    YEARS,
    digest,
    plan,
    write_json,
)
from services.lcluc.taxonomy import load_taxonomy

OUTPUT = Path("data/curated/explorer/province-esri-preview")
SCHEMA = "sdss-province-esri-preview/1"
MAX_PREVIEW_BYTES = 8 * 1024 * 1024


def verified_cogs(root, requests):
    taxonomy = load_taxonomy("esri-io-v003")
    sources = {}
    for tile, year in requests:
        end = YEAR_ENDS.get(year, f"{year + 1}0101")
        name = f"{tile}_{year}0101-{end}.tif"
        relative = DEST / str(year) / name
        raster = root / relative
        pin = json.loads(raster.with_suffix(".receipt.json").read_bytes())
        if (
            (pin["tile"], pin["year"], pin["path"]) != (tile, year, relative.as_posix())
            or pin["uri"] != f"{BASE}/lc{year}/{name}"
            or pin["boundary_sha256"] != SNAPSHOT_SHA256
            or pin["taxonomy_sha256"] != taxonomy.sha256
            or raster.stat().st_size != pin["bytes"]
            or digest(raster) != pin["sha256"]
        ):
            raise ValueError(f"ESRI_SOURCE_MISMATCH:{tile}:{year}")
        sources[tile, year] = pin
    return sources


def preview_grid(geometry):
    projected = transform(WEB.transform, geometry)
    west, south, east, north = projected.bounds
    size = ceil(max(east - west, north - south) / 1280)
    left, top = size * floor(west / size), size * ceil(north / size)
    width, height = ceil((east - left) / size), ceil((top - south) / size)
    affine = from_origin(left, top, size, size)
    inside = geometry_mask(
        [mapping(projected)], out_shape=(height, width), transform=affine, invert=True
    )
    bounds = [*WGS.transform(left, top - height * size), *WGS.transform(left + width * size, top)]
    return affine, inside, bounds, size


def compose(root, pins, affine, inside):
    height, width = inside.shape
    pixels = np.zeros((height, width), dtype=np.uint8)
    for pin in pins:
        with rasterio.open(root / pin["path"]) as source:
            if source.count != 1 or source.dtypes != ("uint8",) or source.crs is None:
                raise ValueError("ESRI_RASTER_FORMAT_INVALID")
            with WarpedVRT(
                source,
                crs="EPSG:3857",
                transform=affine,
                width=width,
                height=height,
                src_nodata=0,
                nodata=0,
                resampling=Resampling.nearest,
            ) as vrt:
                values = vrt.read(1)
        available = inside & (pixels == 0) & (values != 0)
        pixels[available] = values[available]
    return pixels


def publish(root=Path(".")):
    from services.api.lcluc_cases import ESRI_PALETTE

    tiles, requests = plan(root=root)
    geometries = {
        row["properties"]["province_id"]: shape(row["geometry"])
        for row in json.loads((root / SOURCE).read_bytes())["features"]
    }
    sources = verified_cogs(root, requests)
    for region, region_tiles in tiles.items():
        directory = root / OUTPUT / region
        directory.mkdir(parents=True, exist_ok=True)
        affine, inside, bounds, grid_size = preview_grid(geometries[region])
        years = {}
        for year in YEARS:
            pins = [sources[tile, year] for tile in region_tiles]
            pixels = compose(root, pins, affine, inside)
            classes = set(map(int, np.unique(pixels))) - {0}
            if not classes <= ESRI_PALETTE.keys() or not (classes - {10}):
                raise ValueError(f"ESRI_PREVIEW_CLASSES_INVALID:{region}:{year}")
            rgba = np.zeros((*inside.shape, 4), dtype=np.uint8)
            for code in classes:
                rgba[pixels == code] = (*bytes.fromhex(ESRI_PALETTE[code][1:]), 255)
            content = BytesIO()
            Image.fromarray(rgba).save(content, format="PNG")
            png = content.getvalue()
            if len(png) > MAX_PREVIEW_BYTES:
                raise ValueError("ESRI_PREVIEW_TOO_LARGE")
            checksum = sha256(png).hexdigest()
            filename = f"esri-{year}-{checksum}.png"
            with NamedTemporaryFile(dir=directory, suffix=".part", delete=False) as stream:
                staged = Path(stream.name)
                stream.write(png)
            try:
                staged.replace(directory / filename)
            finally:
                staged.unlink(missing_ok=True)
            years[str(year)] = {
                "bytes": len(png),
                "sha256": checksum,
                "sources": [{key: pin[key] for key in ("tile", "uri", "sha256")} for pin in pins],
            }
        write_json(
            directory / "index.json",
            {
                "schema_version": SCHEMA,
                "region": region,
                "boundary_sha256": SNAPSHOT_SHA256,
                "bounds": bounds,
                "data_resolution_m": 10,
                "preview_resolution_map_m": grid_size,
                "years": years,
            },
        )
        print(f"{region}: {len(years)} annual previews", flush=True)


if __name__ == "__main__":
    publish()
