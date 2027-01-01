"""Check the native pixels of a bounded MapBiomas 4.1 Banten handoff."""

import argparse
import json
from contextlib import ExitStack
from datetime import datetime
from math import ceil, floor, isfinite
from pathlib import Path

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.transform import Affine
from rasterio.warp import transform_bounds
from rasterio.windows import from_bounds
from shapely.geometry import box

from services.lcluc.province_esri import SNAPSHOT_SHA256, digest
from services.lcluc.province_optical_plan import boundary
from services.lcluc.taxonomy import load_taxonomy, validate_class_codes

ASSET = "projects/mapbiomas-public/assets/indonesia/lulc/collection4_1/mapbiomas_indonesia_collection41_coverage_v1"
PRODUCT = "mapbiomas-id-4.1-l2"
YEAR = 2024
BAND = f"classification_{YEAR}"
BOUNDS = (106.12, -6.16, 106.16, -6.12)
MAX_DIMENSION = 256
MAX_BYTES = 2 * 1024**2


def source_window(metadata):
    """Derive the pilot window from provider-supplied native band metadata."""
    if metadata.get("name") != ASSET or metadata.get("type") != "IMAGE":
        raise ValueError("MAPBIOMAS_PILOT_WRONG_ASSET")
    try:
        timestamp = datetime.fromisoformat(metadata["updateTime"])
        band, = [item for item in metadata["bands"] if item["id"] == BAND]
        grid = band["grid"]
        transform = grid["affineTransform"]
        affine = Affine(*(transform.get(key, 0) for key in (
            "scaleX", "shearX", "translateX", "shearY", "scaleY", "translateY",
        )))
        crs = CRS.from_user_input(grid.get("crsCode") or grid["crsWkt"])
        width, height = (grid["dimensions"][key] for key in ("width", "height"))
        if (timestamp.utcoffset() is None or band["dataType"]["precision"] != "INT"
                or not all(isfinite(value) for value in affine[:6])
                or affine.a <= 0 or affine.e >= 0 or affine.b or affine.d
                or not all(type(value) is int and value > 0 for value in (width, height))):
            raise ValueError("invalid native grid")
    except (KeyError, TypeError, ValueError, rasterio.errors.CRSError) as error:
        raise ValueError("MAPBIOMAS_PILOT_BAND_METADATA_INVALID") from error

    requested = from_bounds(*transform_bounds("EPSG:4326", crs, *BOUNDS), transform=affine)
    left = floor(requested.col_off)
    top = floor(requested.row_off)
    right = ceil(requested.col_off + requested.width)
    bottom = ceil(requested.row_off + requested.height)
    if not (0 <= left < right <= width and 0 <= top < bottom <= height
            and right - left <= MAX_DIMENSION and bottom - top <= MAX_DIMENSION):
        raise ValueError("MAPBIOMAS_PILOT_OUTSIDE_NATIVE_GRID_OR_LIMIT")
    return crs, affine @ Affine.translation(left, top), (bottom - top, right - left)


def check_handoff(root, metadata_path, raster_path, *, metadata_sha256, raster_sha256):
    """Check the pins supplied by the operator with the provider's export receipt."""
    if not boundary(root, province="banten").covers(box(*BOUNDS)):
        raise ValueError("MAPBIOMAS_PILOT_ONEMAP_SCOPE_MISMATCH")
    for path, expected in ((metadata_path, metadata_sha256), (raster_path, raster_sha256)):
        if not 0 < path.stat().st_size <= MAX_BYTES or digest(path) != expected:
            raise ValueError("MAPBIOMAS_PILOT_SIZE_OR_HASH_MISMATCH")
    metadata = json.loads(metadata_path.read_bytes())
    crs, affine, dimensions = source_window(metadata)
    taxonomy = load_taxonomy(PRODUCT)
    with ExitStack() as stack:
        stack.enter_context(rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"))
        src = stack.enter_context(rasterio.open(raster_path, OVERVIEW_LEVEL="NONE"))
        if (src.driver != "GTiff" or src.count != 1 or src.crs != crs or src.shape != dimensions
                or not src.transform.almost_equals(affine, precision=min(affine.a, -affine.e) * 1e-6)
                or np.dtype(src.dtypes[0]).kind not in "ui" or src.nodata in taxonomy.codes):
            raise ValueError("MAPBIOMAS_PILOT_NATIVE_RASTER_MISMATCH")
        values = src.read(1, masked=True)
        valid = validate_class_codes(values, taxonomy, nodata=src.nodata)
        raw_codes, counts = np.unique(values.data[valid], return_counts=True)
        histogram = {int(code): int(count) for code, count in zip(raw_codes, counts, strict=True)}
        thematic = int(valid.sum()) - histogram.get(27, 0)
        if not thematic:
            raise ValueError("MAPBIOMAS_PILOT_NO_THEMATIC_PIXELS")
        return {
            "qc": "PASS_NATIVE_GRID_AND_CODE_DOMAIN",
            "publication": "NOT_REGISTERED",
            "product": PRODUCT, "region": "banten", "year": YEAR,
            "source_id": ASSET, "source_band": BAND, "source_update_time": metadata["updateTime"],
            "source_metadata_sha256": metadata_sha256, "boundary_sha256": SNAPSHOT_SHA256,
            "sha256": raster_sha256, "bytes": raster_path.stat().st_size,
            "crs": src.crs.to_string(), "transform": list(src.transform)[:6], "shape": list(src.shape),
            "nodata": src.nodata, "requested_bounds_wgs84": list(BOUNDS),
            "native_pixels": values.size, "thematic_pixels": thematic, "not_observed_pixels": histogram.get(27, 0),
            "structural_nodata_pixels": int(values.size - valid.sum()), "source_code_pixels": histogram,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("raster", type=Path)
    parser.add_argument("--metadata-sha256", required=True)
    parser.add_argument("--raster-sha256", required=True)
    args = parser.parse_args()
    report = check_handoff(Path.cwd(), args.metadata, args.raster,
                           metadata_sha256=args.metadata_sha256, raster_sha256=args.raster_sha256)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
