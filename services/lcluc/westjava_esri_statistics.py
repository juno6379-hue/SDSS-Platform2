"""Publish West Java's annual and pairwise Esri statistics from pinned COGs."""

from contextlib import ExitStack
from hashlib import sha256
from io import BytesIO
from itertools import combinations
from math import ceil, floor
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT
from rasterio.warp import reproject
from rasterio.windows import Window
from rasterio.windows import transform as window_transform
from shapely.geometry import box, mapping
from shapely.ops import transform

from services.lcluc.province_esri import SNAPSHOT_SHA256, YEARS, plan, write_json
from services.lcluc.province_esri_preview import preview_grid, verified_cogs
from services.lcluc.province_optical_plan import PROJECT, boundary
from services.lcluc.taxonomy import load_taxonomy

REGION = "west_java"
OUTPUT = Path("data/curated/explorer/west-java-province")
AUDIT = OUTPUT / "esri-coverage-and-change.json"
REPORTS = OUTPUT / "reports"
OPTICAL = Path("evidence/westjava/annual-coverage-20261129.json")
CRS = "EPSG:6933"
RESOLUTION = 10
CELL = 100
BLOCK = 1000
LABELS = 12


def open_tiles(stack, root, pins, grid):
    return [
        stack.enter_context(
            WarpedVRT(
                stack.enter_context(rasterio.open(root / pin["path"])),
                **grid,
                src_nodata=0,
                nodata=0,
                resampling=Resampling.nearest,
            )
        )
        for pin in pins
    ]


def count_windows(root, pins, polygon, codes, permitted):
    west, south, east, north = polygon.bounds
    left, top = RESOLUTION * floor(west / RESOLUTION), RESOLUTION * ceil(north / RESOLUTION)
    cols = ceil((east - left) / (RESOLUTION * CELL))
    rows = ceil((top - south) / (RESOLUTION * CELL))
    affine = from_origin(left, top, RESOLUTION, RESOLUTION)
    width, height = cols * CELL, rows * CELL
    grid = dict(crs=CRS, transform=affine, width=width, height=height)
    histograms = {year: np.zeros(LABELS, dtype=np.int64) for year in YEARS}
    matrices = {pair: np.zeros((LABELS, LABELS), dtype=np.int64) for pair in combinations(YEARS, 2)}
    grids = {pair: np.zeros((2, rows, cols), dtype=np.int64) for pair in matrices}
    valid_code = np.zeros(LABELS, dtype=bool)
    valid_code[list(codes)] = True
    aoi_pixels = 0
    with ExitStack() as stack:
        rasters = {year: open_tiles(stack, root, files, grid) for year, files in pins.items()}
        for y in range(0, height, BLOCK):
            for x in range(0, width, BLOCK):
                h, w = min(BLOCK, height - y), min(BLOCK, width - x)
                window = Window(x, y, w, h)
                frame = window_transform(window, affine)
                clipped = polygon.intersection(
                    box(frame.c, frame.f - h * RESOLUTION, frame.c + w * RESOLUTION, frame.f)
                )
                if clipped.is_empty or clipped.area == 0:
                    continue
                inside = geometry_mask(
                    [mapping(clipped)], out_shape=(h, w), transform=frame, invert=True
                )
                aoi_pixels += int(inside.sum())
                values = {}
                for year, tiles in rasters.items():
                    labels = tiles[0].read(1, window=window)
                    for tile in tiles[1:]:
                        missing = inside & (labels == 0)
                        if missing.any():
                            labels[missing] = tile.read(1, window=window)[missing]
                    labels[~inside] = 0
                    histogram = np.bincount(labels[inside], minlength=LABELS)
                    if set(np.flatnonzero(histogram)) - permitted:
                        raise ValueError(f"Unexpected Esri class in {year}")
                    histograms[year] += histogram
                    values[year] = labels
                spatial_shape = (h // CELL, CELL, w // CELL, CELL)
                row_slice = slice(y // CELL, (y + h) // CELL)
                col_slice = slice(x // CELL, (x + w) // CELL)
                for (start, end), matrix in matrices.items():
                    a, b = values[start], values[end]
                    joint = valid_code[a] & valid_code[b]
                    # The largest packed code is 11 * 12 + 11, which fits uint8.
                    matrix += np.bincount((a * LABELS + b).ravel(), minlength=LABELS**2).reshape(
                        LABELS, LABELS
                    )
                    counts = grids[start, end]
                    counts[0, row_slice, col_slice] = joint.reshape(spatial_shape).sum(axis=(1, 3))
                    counts[1, row_slice, col_slice] = (
                        (joint & (a != b)).reshape(spatial_shape).sum(axis=(1, 3))
                    )
    return aoi_pixels, histograms, matrices, grids, left, top


def spatial_result(root, pair, polygon, display, left, top, counts):
    valid, changed = counts
    scale = CELL * RESOLUTION
    cells = sorted(zip(*np.where(changed > 0), strict=True), key=lambda point: -changed[point])
    geographic = Transformer.from_crs(CRS, 4326, always_xy=True).transform
    hotspots = []
    for rank, (row, col) in enumerate(cells[:20], 1):
        cell = box(
            left + col * scale,
            top - (row + 1) * scale,
            left + (col + 1) * scale,
            top - row * scale,
        )
        hotspots.append(
            {
                "rank": rank,
                "changed_area_ha": int(changed[row, col]) / 100,
                "common_valid_area_ha": int(valid[row, col]) / 100,
                "rate_pct": float(100 * changed[row, col] / valid[row, col]),
                "geometry": mapping(transform(geographic, polygon.intersection(cell))),
            }
        )
    frame, inside, bounds, _ = display
    rate = np.divide(
        changed * 100.0, valid, out=np.full(valid.shape, -1, np.float32), where=valid > 0
    )
    view = np.full(inside.shape, -1, dtype=np.float32)
    reproject(
        rate,
        view,
        src_crs=CRS,
        src_transform=from_origin(left, top, scale, scale),
        src_nodata=-1,
        dst_crs="EPSG:3857",
        dst_transform=frame,
        dst_nodata=-1,
        resampling=Resampling.nearest,
    )
    image = np.zeros((*inside.shape, 4), dtype=np.uint8)
    for low, high, color in (
        (0, 1, (231, 234, 237, 160)),
        (1, 10, (254, 215, 170, 220)),
        (10, 25, (251, 146, 60, 235)),
        (25, 50, (234, 88, 12, 245)),
        (50, 101, (153, 27, 27, 255)),
    ):
        image[inside & (view >= low) & (view < high)] = color
    buffer = BytesIO()
    Image.fromarray(image).save(buffer, format="PNG")
    png = buffer.getvalue()
    checksum = sha256(png).hexdigest()
    path = OUTPUT / f"change-{pair[0]}-{pair[1]}-{checksum}.png"
    temporary = (root / path).with_suffix(".tmp")
    temporary.write_bytes(png)
    temporary.replace(root / path)
    return {
        "bounds": bounds,
        "visual_grid_m": scale,
        "changed_grid_cells": len(cells),
        "hotspots": hotspots,
        "preview": {"path": path.as_posix(), "bytes": len(png), "sha256": checksum},
    }


def publish(root=Path(".")):
    taxonomy = load_taxonomy("esri-io-v003")
    codes = sorted(taxonomy.thematic_codes)
    tiles, requests = plan(REGION, root=root)
    source = verified_cogs(root, requests)
    pins = {year: [source[tile, year] for tile in sorted(tiles[REGION])] for year in YEARS}
    geometry = boundary(root, province=REGION)
    polygon = transform(PROJECT, geometry)
    aoi, histograms, matrices, grids, left, top = count_windows(
        root, pins, polygon, codes, {taxonomy.nodata, *taxonomy.codes}
    )
    if not aoi or any(int(values.sum()) != aoi for values in histograms.values()):
        raise ValueError("West Java annual counts do not match the evaluation grid")
    print(f"West Java equal-area scan finished: {aoi:,} pixels", flush=True)
    (root / OUTPUT).mkdir(parents=True, exist_ok=True)
    display = preview_grid(geometry)
    labels = {item.code: item.label for item in taxonomy.classes}
    pairs = []
    for pair, matrix in matrices.items():
        thematic = matrix[np.ix_(codes, codes)]
        common = int(thematic.sum())
        changed = common - int(thematic.trace())
        valid_cells, changed_cells = grids[pair]
        if not common or (common, changed) != (int(valid_cells.sum()), int(changed_cells.sum())):
            raise ValueError(f"Grid and matrix totals differ for {pair}")
        pairs.append(
            {
                "from_year": pair[0],
                "to_year": pair[1],
                "common_valid_area_ha": common / 100,
                "changed_area_ha": changed / 100,
                "change_rate_pct": 100 * changed / common,
                "transition_matrix_ha": (thematic / 100).tolist(),
                "spatial": spatial_result(root, pair, polygon, display, left, top, grids[pair]),
            }
        )
    document = {
        "schema_version": "sdss-province-esri-statistics/1",
        "region": REGION,
        "region_name": "서자바주",
        "scope": "province_boundary",
        "boundary_sha256": SNAPSHOT_SHA256,
        "grid_crs": CRS,
        "grid_resolution_m": RESOLUTION,
        "source": "Esri / Impact Observatory v003",
        "boundary_area_ha": aoi / 100,
        "boundary_approval": "PROJECT_STATISTICS_PENDING",
        "independent_accuracy_measured": False,
        "classes": [{"code": code, "name": labels[code]} for code in codes],
        "annual_area": [
            {
                "year": year,
                "areas_ha": {str(code): int(histograms[year][code]) / 100 for code in codes},
                "thematic_valid_pct": 100 * int(histograms[year][codes].sum()) / aoi,
                "sources": [
                    {key: pin[key] for key in ("tile", "uri", "sha256", "bytes")}
                    for pin in pins[year]
                ],
            }
            for year in YEARS
        ],
        "pairs": pairs,
    }
    write_json(root / AUDIT, document)
    print(
        f"{len(document['annual_area'])} annual statistics, {len(pairs)} transitions and change maps",
        flush=True,
    )


if __name__ == "__main__":
    publish()
