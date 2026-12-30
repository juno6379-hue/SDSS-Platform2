"""Shared native optical quality policy and mask-aware reflectance reprojection."""

from math import ceil, floor

import numpy as np
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import Window, bounds, from_bounds, transform

from services.lcluc.classifiers import CLEAR_SCL

CLOUD_MASK = 0b111111
LANDSAT_RADSAT_MASK = (0b111111 << 1) | (1 << 11)
RADSAT_UNKNOWN = 65535
QA_VERSION = "native-mask-before-resampling-v2"


def usable_quality(sensor, qa, saturation=None):
    if sensor == "sentinel-2":
        return np.isin(qa, CLEAR_SCL)
    if saturation is None:
        return np.zeros(qa.shape, dtype=bool)
    return ((qa & CLOUD_MASK) == 0) & (saturation != RADSAT_UNKNOWN) & (
        (saturation & LANDSAT_RADSAT_MASK) == 0
    )


def quality_view(stack, source, grid, nodata):
    # A valid zero QA_RADSAT value is carried through the warp, while lack of raster
    # coverage or source NoData is emitted as RADSAT_UNKNOWN.
    return stack.enter_context(WarpedVRT(
        source, **grid, nodata=nodata, resampling=Resampling.nearest,
    ))


class MaskedOpticalBand:
    """Read a small native window, exclude QA failures, and then interpolate."""

    def __init__(self, stack, source, quality, saturation, sensor, target):
        self.source = source
        self.sensor = sensor
        self.target = target
        native = {
            "crs": source.crs, "transform": source.transform,
            "width": source.width, "height": source.height,
        }
        self.qa = quality_view(stack, quality, native, 0 if sensor == "sentinel-2" else 1)
        self.saturation = (
            quality_view(stack, saturation, native, RADSAT_UNKNOWN) if saturation is not None else None
        )
        self.physical = stack.enter_context(WarpedVRT(
            source, **target, src_nodata=0, nodata=0, resampling=Resampling.nearest,
        ))

    def read(self, window):
        source = self.source
        target = self.target
        extent = transform_bounds(target["crs"], source.crs, *bounds(window, target["transform"]))
        native = from_bounds(*extent, transform=source.transform)
        left = max(0, floor(native.col_off) - 2)
        top = max(0, floor(native.row_off) - 2)
        right = min(source.width, ceil(native.col_off + native.width) + 2)
        bottom = min(source.height, ceil(native.row_off + native.height) + 2)
        result = np.full((int(window.height), int(window.width)), np.nan, dtype="float32")
        if right <= left or bottom <= top:
            return result
        cropped = Window(left, top, right - left, bottom - top)
        values = source.read(1, window=cropped, masked=True).astype("float32").filled(np.nan)
        qa = self.qa.read(1, window=cropped)
        saturation = self.saturation.read(1, window=cropped) if self.saturation is not None else None
        values[~usable_quality(self.sensor, qa, saturation) | (values <= 0)] = np.nan
        reproject(
            values, result, src_crs=source.crs, src_transform=source.window_transform(cropped),
            src_nodata=np.nan, dst_crs=target["crs"], dst_transform=transform(window, target["transform"]),
            dst_nodata=np.nan, resampling=Resampling.bilinear,
        )
        return result
