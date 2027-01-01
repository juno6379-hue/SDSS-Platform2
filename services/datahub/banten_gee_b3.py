"""Bounded B3 comparison of one held GEE/Sentinel-2 and its exact Earth Search item."""

import argparse
import json
import re
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
from math import ceil, floor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.error import HTTPError
from urllib.request import Request, build_opener

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.io import MemoryFile
from rasterio.warp import transform_bounds
from rasterio.windows import Window, bounds, from_bounds
from shapely.geometry import box
from shapely.ops import transform

from services.datahub.banten_gee_priority_optical import load_support
from services.datahub.collection_pipeline import Collection, pin
from services.datahub.gee_processor import (
    EQUAL_AREA,
    candidate_core,
    collection_inputs,
    geometry_cells,
    native_reflectance,
    open_tile,
    source_grid,
    warp_array,
)
from services.datahub.sentinel.remote import NoRedirect, PinnedRangeReader, TransferError
from services.lcluc.annual_inputs import Pin
from services.lcluc.optical_quality import QA_VERSION
from services.lcluc.province_optical_plan import SNAPSHOT_SHA256, boundary

SCHEMA = "sdss-banten-same-scene-comparison/1"
PLAN_ID = "db8414a6ca8c6100e710de3857b0639a5aaaacd311bb95ddeaa3b8d6af5744f3"
ITEM_ID = "S2B_48MXU_20220703_0_L2A"
PRODUCT_ID = "S2B_MSIL2A_20220703T025529_N0400_R032_T48MXU_20220703T062516"
ITEM_URL = f"https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a/items/{ITEM_ID}"
ASSET_PREFIX = (
    "https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs"
    f"/48/M/XU/2022/7/{ITEM_ID}/"
)
BAND_KEYS = {"B2": "blue", "B3": "green", "B4": "red", "B8": "nir",
             "B11": "swir16", "B12": "swir22", "SCL": "scl"}
TRANSFER_ORDER = ("B4", "SCL", "B2", "B3", "B8", "B11", "B12")
METERS = {"B2": 10, "B3": 10, "B4": 10, "B8": 10, "B11": 20, "B12": 20, "SCL": 20}
ASSET_URLS = {
    band: ASSET_PREFIX + (f"B0{band[-1]}" if len(band) == 2 and band.startswith("B") else band) + ".tif"
    for band in BAND_KEYS
}
SCALE = 0.0001
BYTE_CAP = 16 * 1024**2
MAX_REQUESTS = 72
MAX_SECONDS = 100
RANGE = re.compile(r"bytes=(\d+)-(\d+)")
ETAG = re.compile(r'"[0-9a-f]{32}(?:-\d+)?"')


class PublicCogTransport:
    """Apply one shared body/request cap and allow only the exact public item and seven COGs."""

    def __init__(self):
        self.body_bytes = 0
        self.events = []
        self.stopped = False
        self.clock = monotonic()
        self.sizes = {}
        self.opener = build_opener(NoRedirect())

    def signed(self, url):
        return url

    def request(self, method, url, headers, limit):
        left = MAX_SECONDS - (monotonic() - self.clock)
        is_item = url == ITEM_URL
        raster = url in ASSET_URLS.values()
        requested = RANGE.fullmatch(headers.get("Range", ""))
        full_size = self.sizes.get(url, 0)
        if is_item:
            allowed = method == "GET" and not headers and 0 < limit <= 128 * 1024
        elif raster and method == "HEAD":
            allowed = not headers and limit == 0
        elif raster and method == "GET" and requested and ETAG.fullmatch(headers.get("If-Match", "")):
            start, end = map(int, requested.groups())
            allowed = 0 <= start <= end < full_size and end - start + 1 == limit < full_size
        else:
            allowed = False
        if not allowed or self.stopped or left <= 0 or len(self.events) >= MAX_REQUESTS:
            self.stopped = True
            raise TransferError("B3_PUBLIC_IO_POLICY_OR_CAP")
        if limit > BYTE_CAP - self.body_bytes:
            self.stopped = True
            raise TransferError("B3_BYTE_CAP_REACHED")
        event = {"method": method, "file": url.rsplit("/", 1)[-1], "status": None, "bytes": 0}
        self.events.append(event)
        headers = {"Accept-Encoding": "identity", **headers}
        try:
            with self.opener.open(Request(url, method=method, headers=headers), timeout=min(left, 10)) as stream:
                response = {key.lower(): value for key, value in stream.headers.items()}
                event["status"] = stream.status
                expected_status = 206 if requested else 200
                response_size = int(response.get("content-length", "-1"))
                if stream.status != expected_status or response.get("content-encoding", "identity") != "identity":
                    raise TransferError("B3_UNEXPECTED_STATUS_NO_BODY_READ")
                if method == "HEAD":
                    if response_size <= 0 or not ETAG.fullmatch(response.get("etag", "")):
                        raise TransferError("B3_HEAD_PIN_INVALID")
                    self.sizes[url] = response_size
                    return stream.status, response, b""
                if not 0 < response_size <= limit or (requested and response_size != limit):
                    raise TransferError("B3_CONTENT_LENGTH_NOT_BOUNDED")
                if requested and (response.get("content-range") != f"bytes {start}-{end}/{full_size}"
                                  or response.get("etag") != headers["If-Match"]):
                    raise TransferError("B3_RANGE_PIN_MISMATCH_NO_BODY_READ")
                chunks = []
                while event["bytes"] < response_size:
                    remaining = response_size - event["bytes"]
                    chunk = stream.read1(min(remaining, 64 * 1024))
                    if not chunk:
                        raise TransferError("B3_INCOMPLETE_BODY")
                    event["bytes"] += len(chunk)
                    self.body_bytes += len(chunk)
                    chunks.append(chunk)
                    if monotonic() - self.clock > MAX_SECONDS:
                        raise TransferError("B3_PUBLIC_TOTAL_TIME_LIMIT")
                return stream.status, response, b"".join(chunks)
        except HTTPError as exc:
            event["status"] = exc.code
            self.stopped = True
            exc.close()
            raise TransferError(f"B3_HTTP_{exc.code}_STOP") from None
        except Exception:
            self.stopped = True
            raise

    def audit(self):
        return {
            "request_count": len(self.events), "request_limit": MAX_REQUESTS, "body_bytes": self.body_bytes,
            "byte_cap": BYTE_CAP, "requests": self.events, "stop_on_first_error": True,
            "http_429": any(row["status"] == 429 for row in self.events), "whole_assets_requested": 0,
            "gee_exports_started": 0, "scheduled": False,
        }


def compare_pixels(gee, stac, common):
    if gee.shape != stac.shape or gee.shape != common.shape:
        raise ValueError("B3_PIXEL_GRID_MISMATCH")
    use = common & np.isfinite(gee) & np.isfinite(stac)
    if not np.any(use):
        return {"cells": 0, "bias_gee_minus_stac": None, "mae": None, "rmse": None,
                "min_difference": None, "max_difference": None, "within_one_dn": None}
    delta = gee[use].astype("float64") - stac[use].astype("float64")
    return {
        "cells": int(use.sum()), "bias_gee_minus_stac": float(delta.mean()),
        "mae": float(np.abs(delta).mean()), "rmse": float(np.sqrt(np.square(delta).mean())),
        "min_difference": float(delta.min()), "max_difference": float(delta.max()),
        "within_one_dn": int((np.abs(delta) <= SCALE + 2e-7).sum()),
    }


def parse_item(raw, held):
    item = json.loads(raw)
    props = item["properties"]
    identity = held["properties"]
    gee_time = datetime.fromisoformat(held["startTime"])
    stac_time = datetime.fromisoformat(props["datetime"])
    if (item["id"] != ITEM_ID or item["collection"] != "sentinel-2-l2a"
            or identity["PRODUCT_ID"] != PRODUCT_ID or props["s2:product_uri"] != f"{PRODUCT_ID}.SAFE"
            or gee_time != stac_time or gee_time.utcoffset() is None
            or identity["PROCESSING_BASELINE"] != "04.00" or props["s2:processing_baseline"] != "04.00"
            or identity["MGRS_TILE"] != "48MXU" or props["platform"] != "sentinel-2b"
            or props.get("earthsearch:boa_offset_applied") is not True
            or any(identity.get(f"BOA_ADD_OFFSET_{band}") != -1000 for band in BAND_KEYS if band != "SCL")):
        raise ValueError("B3_EXACT_PRODUCER_SCENE_MISMATCH")
    for band, key in BAND_KEYS.items():
        record = item["assets"][key]
        meta, = record["raster:bands"]
        if (record["href"] != ASSET_URLS[band] or meta.get("nodata") != 0
                or meta.get("spatial_resolution") != METERS[band]
                or meta.get("data_type") != ("uint8" if band == "SCL" else "uint16")):
            raise ValueError("B3_PINNED_STAC_ASSET_METADATA_MISMATCH")
        if band != "SCL" and (meta.get("scale"), meta.get("offset")) != (SCALE, -0.1):
            raise ValueError("B3_STAC_SCALE_OFFSET_MISMATCH")
    return {"product_id": PRODUCT_ID, "processing_baseline": "04.00", "observed_at": gee_time.isoformat(),
            "stac_item": ITEM_ID, "stac_item_href": ITEM_URL, "stac_metadata_sha256": sha256(raw).hexdigest(),
            "gee_asset": held["name"], "gee_held_revision": held["updateTime"], "mgrs_tile": "48MXU"}


def read_stac_window(remote, src, band, destination):
    url = ASSET_URLS[band]
    _, head, _ = remote.request("HEAD", url, {}, 0)
    reader = PinnedRangeReader(remote, {"size": int(head["content-length"]), "source_uri": url, "etag": head["etag"]},
                               block_size=16 * 1024)
    try:
        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
            def single_file_open(path, mode="r"):
                if path != url:
                    raise FileNotFoundError("B3_EXTERNAL_SIDECAR_FORBIDDEN")
                return reader

            with rasterio.open(url, opener=single_file_open) as stac:
                meter = METERS[band]
                x, y = (~stac.transform) * (src.transform.c, src.transform.f)
                limits = (round(x), round(y), src.width, src.height)
                window = Window(*limits)
                shape = {10: (10980, 10980), 20: (5490, 5490)}[meter]
                if (stac.crs != src.crs or stac.shape != shape or stac.count != 1 or
                        stac.window_transform(window) != src.transform or stac.nodata != 0
                        or stac.dtypes[0] != ("uint8" if band == "SCL" else "uint16")
                        or min(limits[:2]) < 0 or window.col_off + window.width > stac.width
                        or window.row_off + window.height > stac.height):
                    raise ValueError("B3_NATIVE_STAC_GEE_GEOREGISTRATION_MISMATCH")
                arr = stac.read(1, window=window, masked=True)
                target = stac.profile | {"driver": "GTiff", "width": src.width, "height": src.height,
                                         "transform": src.transform, "tiled": False, "compress": "deflate"}
                target.pop("blockxsize", None)
                target.pop("blockysize", None)
                with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True), rasterio.open(destination, "w", **target) as dst:
                    dst.write(arr.filled(0), 1)
                    dst.write_mask((~np.ma.getmaskarray(arr)).astype("uint8") * 255)
    except Exception:
        if reader.last_error is not None:
            raise reader.last_error from None
        raise
    finally:
        reader.close()
    return {"href": url, "etag": head["etag"], "full_object_bytes": int(head["content-length"]),
            "native_window": list(limits), "native_resolution_m": meter, "window_data": pin(destination, destination.parent)}


def reflectance_inputs(sources, target, inside, offset, region):
    physical, clear = inside.copy(), inside.copy()
    aligned, native = {}, {}
    for band, src in sources.items():
        if band == "SCL":
            continue
        data, observed, valid = native_reflectance("sentinel-2", src, sources["SCL"], None, SCALE, offset)
        values = warp_array(data, source_grid(src), target, np.nan, Resampling.bilinear, src_nodata=np.nan)
        physical &= warp_array(observed.astype("uint8"), source_grid(src), target, 0).astype(bool)
        clear &= warp_array(valid.astype("uint8"), source_grid(src), target, 0).astype(bool) & np.isfinite(values)
        aligned[band] = values
        native_region = transform(Transformer.from_crs(EQUAL_AREA, src.crs, always_xy=True).transform, region)
        native[band] = data, geometry_cells(native_region, source_grid(src))
    return aligned, np.where(inside, 1 + physical.astype("uint8") + clear.astype("uint8"), 0), native


def compare_sources(gee, stac, target, core):
    inside = geometry_cells(core, target)
    gee_data, gee_support, gee_native = reflectance_inputs(gee, target, inside, 0.0, core)
    # This legacy item declares a producer offset on assets despite also marking it
    # applied to COG pixels. Preserve both declarations and test the double-offset
    # hypothesis on the identical, frozen pixels without altering the source.
    stac_data, stac_support, stac_native = reflectance_inputs(stac, target, inside, 0.0, core)
    common = (gee_support == 3) & (stac_support == 3)
    support = np.bincount((3 * (gee_support[inside] - 1) + stac_support[inside] - 1), minlength=9)
    qa = {}
    for label, src in (("gee", gee["SCL"]), ("stac", stac["SCL"])):
        qa[label] = warp_array(src.read(1, masked=True).filled(0), source_grid(src), target, 0)
    qa_common = inside & (qa["gee"] > 0) & (qa["stac"] > 0)
    return {
        "inside_cells": int(inside.sum()), "joint_clear_cells": int(common.sum()),
        "support_classes": ["NO_DATA", "PHYSICAL_QA_EXCLUDED", "CLEAR"],
        "gee_by_stac_support_counts": support.reshape(3, 3).tolist(),
        "joint_scl_nonzero_cells": int(qa_common.sum()), "joint_scl_exact_cells": int((qa_common & (
            qa["gee"] == qa["stac"])).sum()),
        "reflectance_100m": {band: compare_pixels(gee_data[band], stac_data[band], common) for band in gee_data},
        "stac_declared_offset_counterfactual_100m": {
            band: compare_pixels(gee_data[band], stac_data[band] - 0.1, common) for band in gee_data},
        "reflectance_native": {
            band: {"nominal_resolution_m": METERS[band], **compare_pixels(
                gee_native[band][0], stac_native[band][0], gee_native[band][1] & stac_native[band][1])}
            for band in gee_data
        },
    }


def crop_gee_band(stack, src, grid, extent):
    coords = transform_bounds(grid["crs"], src.crs, *extent)
    floating = from_bounds(*coords, transform=src.transform)
    col = max(0, floor(floating.col_off) - 2)
    row = max(0, floor(floating.row_off) - 2)
    right = min(src.width, ceil(floating.col_off + floating.width) + 2)
    bottom = min(src.height, ceil(floating.row_off + floating.height) + 2)
    win = Window(col, row, right - col, bottom - row)
    if not 0 < win.height <= 64 or not 0 < win.width <= 64:
        raise ValueError("B3_NATIVE_MICRO_WINDOW_LIMIT")
    arr = src.read(1, window=win, masked=True)
    memory = stack.enter_context(MemoryFile())
    with (rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True),
          memory.open(driver="GTiff", count=1, crs=src.crs, dtype=src.dtypes[0], nodata=0,
                      width=win.width, height=win.height, transform=src.window_transform(win)) as dst):
        dst.write(arr.filled(0), 1)
        dst.write_mask((~np.ma.getmaskarray(arr)).astype("uint8") * 255)
    return stack.enter_context(memory.open())


def run(root, output, report, execute):
    remote = PublicCogTransport()
    folder, plan, intake, source_receipt_sha, profile = collection_inputs(Collection(root), PLAN_ID)
    if plan["boundary_sha256"] != SNAPSHOT_SHA256 or profile[0] != "sentinel-2":
        raise ValueError("B3_GEE_ONE_MAP_OR_PROFILE_MISMATCH")
    selected = plan["selected"][0]
    held_pin = Pin.model_validate(intake["raw_assets"]["scene-01-metadata"])
    held_meta = json.loads(held_pin.local(folder).read_bytes())
    if (held_meta["name"] != selected["id"] or held_meta["updateTime"] != selected["updated_at"]
            or held_meta["startTime"] != selected["acquired"]):
        raise ValueError("B3_GEE_HELD_REVISION_MISMATCH")
    _, _, stac_raw = remote.request("GET", ITEM_URL, {}, 128 * 1024)
    identity = parse_item(stac_raw, held_meta)
    summary = {"schema_version": SCHEMA, "stage": "B3", "scope": "BANTEN_2022_PINNED_4X4_100M_SAMPLE",
               "checked_at": datetime.now(timezone.utc).isoformat(), "source_receipt_sha256": source_receipt_sha,
               "source_plan_id": PLAN_ID, "gee_held_metadata_sha256": held_pin.sha256,
               "boundary_sha256": SNAPSHOT_SHA256, "identity": identity, "qa_policy": QA_VERSION,
               "status": "VERIFIED_MATCHED_METADATA", "science_independent_accuracy": None,
               "stac_window_offsets": {"scale": SCALE, "gee_harmonized_offset": 0.0, "stac_declared_offset": -0.1,
                                       "stac_boa_already_applied": True, "stac_applied_offset": 0.0}}
    try:
        if execute:
            summary.update(compare_window(root, output, remote, stac_raw, folder, selected, intake))
    except (TransferError, OSError, ValueError) as error:
        summary.update(status="BLOCKED", blocker=str(error))
        raise
    finally:
        summary["transfer"] = remote.audit()
        report.write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def compare_window(root, output, remote, stac_raw, folder, selected, intake):
    province = transform(Transformer.from_crs(4326, EQUAL_AREA, always_xy=True).transform, boundary(root))
    support = load_support(root, "sentinel-2", 2022)
    with (TemporaryDirectory(prefix="b3-", dir=output.parent) as staging, ExitStack() as stack):
        staging = Path(staging)
        baseline = stack.enter_context(rasterio.open(support.local(root)))
        _, parent_region, grid = candidate_core(selected, baseline, province, [], 100)
        parent = Window(*selected["support_window"])
        if (baseline.crs.to_epsg() != 6933 or grid["transform"] != baseline.window_transform(parent)
                or grid["width"] != parent.width or grid["height"] != parent.height
                or min(parent.width, parent.height) < 4):
            raise ValueError("B3_EXISTING_100M_GRID_MISMATCH")
        window = Window(parent.col_off + (parent.width - 4) // 2, parent.row_off + (parent.height - 4) // 2, 4, 4)
        extent = bounds(window, baseline.transform)
        region = parent_region.intersection(box(*extent))
        grid |= {"transform": baseline.window_transform(window), "width": 4, "height": 4}
        if region.is_empty or not geometry_cells(region, grid).any():
            raise ValueError("B3_NO_ONE_MAP_SAMPLED_CELL")
        gee_held, gee_pins = open_tile(stack, folder, selected, "scene-01", intake["standard_assets"], set(BAND_KEYS))
        gee = {}
        stac = {}
        stac_pins = {}
        remainder_blocker = None
        for band in TRANSFER_ORDER:
            path = staging / f"{band}.tif"
            band_view = crop_gee_band(stack, gee_held[band], grid, extent)
            try:
                stac_pins[band] = read_stac_window(remote, band_view, band, path)
            except (TransferError, OSError, ValueError) as error:
                if not {"B4", "SCL"} <= set(stac):
                    raise
                remainder_blocker = str(error)
                break
            gee[band] = band_view
            stac[band] = stack.enter_context(rasterio.open(path))
        measurements = compare_sources(gee, stac, grid, region)
        if not measurements["joint_clear_cells"]:
            raise ValueError("B3_NO_JOINT_CLEAR_PIXELS")
        # Close open descriptors before copying on Windows.
        stack.close()
        output.mkdir(exist_ok=False)
        (output / "stac-item.json").write_bytes(stac_raw)
        for band in stac:
            (output / f"{band}.tif").write_bytes((staging / f"{band}.tif").read_bytes())
    return {"status": "VERIFIED_REAL", "baseline_support_sha256": support.sha256,
            "complete_six_bands_plus_scl": set(stac) == set(BAND_KEYS), "remaining_band_blocker": remainder_blocker,
            "compared_spectral_bands": [band for band in BAND_KEYS if band != "SCL" and band in stac],
            "target_grid": {"crs": EQUAL_AREA, "affine": list(grid["transform"])[:6], "pixel_m": 100,
                            "width": grid["width"], "height": grid["height"], "baseline_window": list(window.flatten())},
            "gee_bands": {band: {"sha256": gee_pins[band].sha256, "bytes": gee_pins[band].bytes} for band in stac},
            "stac_bands": stac_pins, "measurements": measurements}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="SDSS workspace with the approved local GEE receipt")
    parser.add_argument("--report", type=Path, required=True, help="JSON evidence path (must not already exist)")
    parser.add_argument("--output", type=Path, help="new private output folder for seven local native windows")
    parser.add_argument("--execute-ranges", action="store_true", help="read one explicitly bounded public COG window")
    args = parser.parse_args()
    if args.report.exists() or (args.execute_ranges and (args.output is None or args.output.exists())):
        parser.error("Use fresh report and output paths")
    run(args.root, args.output, args.report, args.execute_ranges)


if __name__ == "__main__":
    main()
