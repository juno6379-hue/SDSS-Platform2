"""Read a bounded Banten Landsat 8 sample from pinned Earth Engine and STAC sources."""

import argparse
import json
import re
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin, xy
from rasterio.warp import reproject, transform
from rasterio.windows import Window

from services.datahub.sentinel.remote import NoRedirect, PinnedRangeReader, TransferError
from services.lcluc.optical_quality import QA_VERSION, usable_quality

ITEM_ID = "LC08_L2SP_122065_20220903_02_T1"
PRODUCT_ID = "LC08_L2SP_122065_20220903_20220913_02_T1"
SCENE_ID = "LC81220652022246LGN00"
HELD_ASSET = "projects/earthengine-public/assets/LANDSAT/LC08/C02/T1_L2/LC08_122065_20220903"
CATALOG = "https://planetarycomputer.microsoft.com/api"
ITEM_URL = f"{CATALOG}/stac/v1/collections/landsat-c2-l2/items/{ITEM_ID}"
TOKEN_URL = f"{CATALOG}/sas/v1/token/landsateuwest/landsat-c2"
COG_DIR = ("https://landsateuwest.blob.core.windows.net/landsat-c2"
           f"/level-2/standard/oli-tirs/2022/122/065/{PRODUCT_ID}")
BANDS = dict(zip((f"SR_B{band}" for band in range(2, 8)),
                 ("blue", "green", "red", "nir08", "swir16", "swir22"), strict=True))
ASSET_KEYS = BANDS | {"QA_PIXEL": "qa_pixel", "QA_RADSAT": "qa_radsat", "MTL": "mtl.json"}
URLS = {band: f"{COG_DIR}/{PRODUCT_ID}_{band}.TIF" for band in ASSET_KEYS if band != "MTL"}
URLS["MTL"] = f"{COG_DIR}/{PRODUCT_ID}_MTL.json"
SCALE, OFFSET = 0.0000275, -0.2
BYTE_CAP = 8 * 1024**2
RANGE = re.compile(r"bytes=(\d+)-(\d+)")
STRONG_ETAG = re.compile(r'"[A-Za-z0-9-]{1,100}"')
CHIP_SIZE = 36
PLAN_ID = "a9a80af88467bfe88f4036a7cc92b44c3852e327f3a54841c739ad3ac1a57848"
PROCESSOR_ID = "744cf2bd64a14db4393cd6184359d5487dd8d0de42d401a847f16e7458e6cd0a"


class BoundedPlanetaryComputer:
    """Read only the pinned metadata and COG byte ranges with an aggregate cap."""

    def __init__(self, prior_bytes=0):
        self.opener = build_opener(NoRedirect())
        self.started = monotonic()
        self.stopped = False
        if not 0 <= prior_bytes < BYTE_CAP:
            raise ValueError("LANDSAT_PC_INVALID_PRIOR_TRANSFER_TOTAL")
        self.prior_bytes = prior_bytes
        self.body_bytes = 0
        self.events = []
        self.pins = {}
        self.token = ""

    def signed(self, uri):
        # PinnedRangeReader passes the stable identifier back to request.
        return uri

    def request(self, method, url, headers, limit):
        byte_range = RANGE.fullmatch(headers.get("Range", ""))
        pin = self.pins.get(url)
        timeout = min(12, 140 - (monotonic() - self.started))
        allowed = False
        if url in (ITEM_URL, TOKEN_URL, URLS["MTL"]):
            allowed = (method == "GET" and not headers and 0 < limit <= 128 * 1024)
        elif url in URLS.values():
            if method == "HEAD":
                allowed = limit == 0 and not headers
            elif method == "GET" and pin and byte_range:
                start, end = map(int, byte_range.groups())
                allowed = (0 <= start <= end < pin["size"] and end - start + 1 == limit < pin["size"]
                           and headers.get("If-Match") == pin["etag"])
        if (not allowed or self.stopped or timeout <= 0 or len(self.events) >= 108
                or limit > BYTE_CAP - self.prior_bytes - self.body_bytes):
            self.stopped = True
            raise TransferError("LANDSAT_PC_READ_POLICY_OR_CAP")
        record = {"method": method, "name": url.rsplit("/", 1)[-1], "status": None, "bytes": 0}
        self.events.append(record)
        query = f"?{self.token}" if url in URLS.values() else ""
        try:
            with self.opener.open(Request(url + query, method=method,
                                         headers={"Accept-Encoding": "identity", **headers}),
                                  timeout=timeout) as response:
                metadata = {key.lower(): value for key, value in response.headers.items()}
                record["status"] = response.status
                size = int(metadata.get("content-length", "-1"))
                if (response.status != (206 if byte_range else 200)
                        or metadata.get("content-encoding", "identity") != "identity"):
                    raise TransferError("LANDSAT_PC_UNEXPECTED_RESPONSE")
                if method == "HEAD":
                    if size <= 0 or not STRONG_ETAG.fullmatch(metadata.get("etag", "")):
                        raise TransferError("LANDSAT_PC_INVALID_ETAG_OR_SIZE")
                    self.pins[url] = {"size": size, "etag": metadata["etag"], "source_uri": url}
                    return response.status, metadata, b""
                if byte_range and (size != limit or metadata.get("etag") != pin["etag"]
                                   or metadata.get("content-range") != f"bytes {start}-{end}/{pin['size']}"):
                    raise TransferError("LANDSAT_PC_RANGE_PIN_MISMATCH")
                if size == -1 and url in (ITEM_URL, TOKEN_URL):
                    size = limit
                if not 0 < size <= limit:
                    raise TransferError("LANDSAT_PC_UNBOUNDED_BODY")
                known_size = "content-length" in metadata
                chunks = []
                while record["bytes"] < size:
                    chunk = response.read1(min(64 * 1024, size - record["bytes"]))
                    if not chunk:
                        break
                    record["bytes"] += len(chunk)
                    self.body_bytes += len(chunk)
                    chunks.append(chunk)
                if (known_size and record["bytes"] != size) or (not known_size and record["bytes"] == size):
                    raise TransferError("LANDSAT_PC_BODY_SIZE_UNVERIFIABLE")
                return response.status, metadata, b"".join(chunks)
        except HTTPError as error:
            record["status"] = error.code
            error.close()
            self.stopped = not (url == URLS["MTL"] and error.code == 404)
            raise TransferError(f"LANDSAT_PC_HTTP_{error.code}") from None
        except (URLError, OSError, ValueError):
            self.stopped = True
            raise TransferError("LANDSAT_PC_TRANSPORT_OR_RESPONSE_INVALID") from None

    def authenticate(self):
        _, _, raw = self.request("GET", TOKEN_URL, {}, 16 * 1024)
        token = json.loads(raw)["token"].lstrip("?")
        if not token or any(mark in token for mark in ("#", "\r", "\n")):
            raise TransferError("LANDSAT_PC_INVALID_ANONYMOUS_TOKEN")
        self.token = token


def parse_item(raw, asset):
    """Bind every URL and its band metadata to the exact USGS production revision."""
    item = json.loads(raw)
    p = item["properties"]
    g = asset["properties"]
    time_difference = abs(datetime.fromisoformat(p["datetime"]) - datetime.fromisoformat(asset["startTime"]))
    if (item["id"] != ITEM_ID or item["collection"] != "landsat-c2-l2" or asset["name"] != HELD_ASSET
            or g.get("LANDSAT_PRODUCT_ID") != PRODUCT_ID or g.get("LANDSAT_SCENE_ID") != SCENE_ID
            or p.get("landsat:scene_id") != SCENE_ID or p.get("platform") != "landsat-8"
            or g.get("PROCESSING_LEVEL") != "L2SP"
            or (g.get("COLLECTION_NUMBER"), g.get("COLLECTION_CATEGORY")) != (2, "T1")
            or time_difference.total_seconds() > 0.001):
        raise ValueError("LANDSAT_PC_SAME_PRODUCER_SCENE_MISMATCH")
    for band, key in ASSET_KEYS.items():
        metadata = item["assets"][key]
        if metadata["href"] != URLS[band]:
            raise ValueError("LANDSAT_PC_ASSET_NOT_PINNED")
        if band == "MTL":
            continue
        meta, = metadata["raster:bands"]
        if (meta.get("data_type"), meta.get("spatial_resolution")) != ("uint16", 30):
            raise ValueError("LANDSAT_PC_ASSET_DTYPE_OR_RESOLUTION_MISMATCH")
        if band in BANDS and (meta.get("scale"), meta.get("offset"), meta.get("nodata"),
                              g.get("REFLECTANCE_MULT_BAND_" + band[-1]),
                              g.get("REFLECTANCE_ADD_BAND_" + band[-1])) != (SCALE, OFFSET, 0, SCALE, OFFSET):
            raise ValueError("LANDSAT_PC_REFLECTANCE_SCALE_OFFSET_MISMATCH")
        if band == "QA_PIXEL" and meta.get("nodata") != 1:
            raise ValueError("LANDSAT_PC_QA_PIXEL_FILL_MISMATCH")
        if band == "QA_RADSAT" and meta.get("nodata") is not None:
            raise ValueError("LANDSAT_PC_QA_RADSAT_ZERO_MUST_REMAIN_VALID")
    return {"item_id": ITEM_ID, "item_url": ITEM_URL, "item_sha256": sha256(raw).hexdigest(),
            "scene_id": SCENE_ID, "producer_product_id": PRODUCT_ID, "gee_asset": HELD_ASSET,
            "gee_observed_at": asset["startTime"], "gee_revision": asset["updateTime"],
            "observed_at": p["datetime"], "observed_time_delta_seconds": time_difference.total_seconds()}


def parse_mtl(raw):
    groups = json.loads(raw)["LANDSAT_METADATA_FILE"]
    product = groups["PRODUCT_CONTENTS"]
    if product.get("LANDSAT_PRODUCT_ID") != PRODUCT_ID:
        raise ValueError("LANDSAT_USGS_MTL_PRODUCER_REVISION_MISMATCH")
    return {"sha256": sha256(raw).hexdigest(), "processing_level": product.get("PROCESSING_LEVEL"),
            "product_id": product["LANDSAT_PRODUCT_ID"],
            "processing_date": groups.get("LEVEL2_PROCESSING_RECORD", {}).get("DATE_PRODUCT_GENERATED")}


def held_window(staging):
    collection = staging / "datahub-collection" / PLAN_ID
    processed = json.loads((staging / "banten-gee-processor" / PROCESSOR_ID / "processed-input.json").read_bytes())
    receipt = (collection / "receipt.json").read_bytes()
    tile = processed["tiles"][0]
    if (processed["source_plan_id"] != PLAN_ID or sha256(receipt).hexdigest() != processed["source_receipt_sha256"]
            or tile["source_asset"] != HELD_ASSET or tile["tile"] != "scene-01"
            or processed["region"] != "banten" or processed["year"] != 2022):
        raise ValueError("LANDSAT_GEE_RECEIPT_BINDING_INVALID")
    asset_path = collection / "earth-engine" / tile["tile"] / "asset.json"
    asset_raw = asset_path.read_bytes()
    asset = json.loads(asset_raw)
    if (asset["updateTime"] != tile["source_revision"]
            or datetime.fromisoformat(asset["startTime"]) != datetime.fromisoformat(tile["observed_at"])):
        raise ValueError("LANDSAT_GEE_ASSET_REVISION_MISMATCH")
    bands = {}
    with ExitStack() as stack:
        for name in URLS:
            if name == "MTL":
                continue
            pin = tile["source_pins"][name]
            path = collection / pin["path"]
            raw = path.read_bytes()
            if len(raw) != pin["bytes"] or sha256(raw).hexdigest() != pin["sha256"]:
                raise ValueError("LANDSAT_GEE_RAW_TIFF_PIN_MISMATCH")
            bands[name] = stack.enter_context(rasterio.open(path))
        f = bands["QA_PIXEL"]
        attrs = (f.crs, f.shape, f.transform)
        if (f.crs.to_epsg() != 32748 or f.res != (30, 30)
                or any((r.crs, r.shape, r.transform) != attrs or r.count != 1 or r.dtypes != ("uint16",)
                       for r in bands.values())):
            raise ValueError("LANDSAT_GEE_NATIVE_GRID_MISMATCH")
        qa = usable_quality("landsat", f.read(1), bands["QA_RADSAT"].read(1))
        qa &= np.logical_and.reduce([bands[name].read(1) != 0 for name in BANDS])
        good_y, good_x = np.where(qa)
        if not len(good_y):
            raise ValueError("LANDSAT_GEE_ALL_QA_INVALID")
        # Select the grid-aligned chip nearest the center of valid held pixels.
        y = int(np.median(good_y))
        x = int(np.median(good_x))
        chip = Window(max(0, min(x - CHIP_SIZE // 2, f.width - CHIP_SIZE)),
                      max(0, min(y - CHIP_SIZE // 2, f.height - CHIP_SIZE)), CHIP_SIZE, CHIP_SIZE)
        arrays = {name: raster.read(1, window=chip) for name, raster in bands.items()}
        return (asset, arrays, f.crs, f.window_transform(chip),
                {"plan_id": PLAN_ID, "scene": tile["tile"], "asset_metadata_sha256": sha256(asset_raw).hexdigest(),
                 "receipt_sha256": sha256(receipt).hexdigest(),
                 "band_sha256": {name: tile["source_pins"][name]["sha256"] for name in bands}})


def pixel_window(source, chip_crs, chip_transform):
    xs = [chip_transform.c, chip_transform.c + CHIP_SIZE * chip_transform.a]
    ys = [chip_transform.f, chip_transform.f + CHIP_SIZE * chip_transform.e]
    xs, ys = transform(chip_crs, source.crs, xs, ys)
    upper_col, upper_row = (~source.transform) * (xs[0], ys[0])
    lower_col, lower_row = (~source.transform) * (xs[1], ys[1])
    raw_indices = (upper_col, upper_row, lower_col, lower_row)
    uc, ur, lc, lr = (round(value) for value in raw_indices)
    if (source.crs.to_epsg() not in (32648, 32748) or source.res != (30, 30)
            or source.count != 1 or source.dtypes != ("uint16",)
            or max(abs(value - round(value)) for value in raw_indices) > 0.00001
            or (lc - uc, lr - ur) != (CHIP_SIZE, CHIP_SIZE)
            or min(uc, ur) < 0 or lc > source.width or lr > source.height):
        raise ValueError("LANDSAT_PC_AND_GEE_GRIDS_NOT_NATIVE_EQUIVALENT")
    return Window(uc, ur, CHIP_SIZE, CHIP_SIZE)


def read_cog_chip(remote, band, crs, affine):
    uri = URLS[band]
    remote.request("HEAD", uri, {}, 0)
    with PinnedRangeReader(remote, remote.pins[uri], block_size=8 * 1024) as reader:
        def open_named(path, mode="r"):
            if path != uri:
                raise FileNotFoundError("LANDSAT_PC_EXTERNAL_SIDECAR_FORBIDDEN")
            return reader

        try:
            with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
                with rasterio.open(uri, opener=open_named) as dataset:
                    window = pixel_window(dataset, crs, affine)
                    return dataset.read(1, window=window), dataset.crs.to_string(), list(window.flatten())
        except Exception:
            if reader.last_error:
                raise reader.last_error from None
            raise


def compare(gee, stac, crs, affine):
    quality = {name: {"equal_dn": int((gee[name] == stac[name]).sum()),
                      "pixels": int(gee[name].size)} for name in ("QA_PIXEL", "QA_RADSAT")}
    left = usable_quality("landsat", gee["QA_PIXEL"], gee["QA_RADSAT"])
    right = usable_quality("landsat", stac["QA_PIXEL"], stac["QA_RADSAT"])
    left &= np.logical_and.reduce([gee[name] != 0 for name in BANDS])
    right &= np.logical_and.reduce([stac[name] != 0 for name in BANDS])
    both = left & right
    if not both.any():
        raise ValueError("LANDSAT_PC_NO_COMMON_CLEAR_REFLECTANCE")
    lon, lat = xy(affine, [0, CHIP_SIZE - 1], [0, CHIP_SIZE - 1])
    xx, yy = transform(crs, "EPSG:6933", lon, lat)
    common_transform = from_origin(np.ceil(min(xx) / 100) * 100, np.floor(max(yy) / 100) * 100, 100, 100)
    common_shape = (int((common_transform.f - min(yy)) // 100), int((max(xx) - common_transform.c) // 100))
    if min(common_shape) < 1:
        raise ValueError("LANDSAT_PC_COMMON_100M_GRID_EMPTY")
    metrics = {}
    for name in BANDS:
        pair = []
        for side, mask in ((gee, left), (stac, right)):
            physical = np.where(mask, side[name].astype("float64") * SCALE + OFFSET, np.nan)
            destination = np.full(common_shape, np.nan, dtype="float64")
            reproject(physical, destination, src_transform=affine, src_crs=crs, src_nodata=np.nan,
                      dst_transform=common_transform, dst_crs="EPSG:6933", dst_nodata=np.nan,
                      resampling=Resampling.nearest)
            pair.append(destination)
        common_valid = np.isfinite(pair[0]) & np.isfinite(pair[1])
        delta = pair[0][common_valid] - pair[1][common_valid]
        native = gee[name][both].astype("int32") - stac[name][both].astype("int32")
        metrics[name] = {"native_pixels": int(native.size), "native_equal_dn": int((native == 0).sum()),
                         "native_max_abs_reflectance_difference": float(abs(native).max() * SCALE),
                         "grid_100m_common_valid": int(delta.size),
                         "grid_100m_max_abs_reflectance_difference": float(abs(delta).max()) if delta.size else None}
    return {"qa_policy": QA_VERSION, "qa_equality": quality, "common_clear_native_pixels": int(both.sum()),
            "gee_clear_native_pixels": int(left.sum()), "stac_clear_native_pixels": int(right.sum()),
            "clear_mask_disagreements": int((left ^ right).sum()), "sample_native_pixels": CHIP_SIZE**2,
            "grid_100m": {"crs": "EPSG:6933", "transform": list(common_transform)[:6], "shape": list(common_shape),
                          "resampling": "nearest_after_native_QA"},
            "reflectance": metrics, "surface_reflectance_multiplier": SCALE, "surface_reflectance_offset": OFFSET}


def run(staging, prior_bytes=0):
    remote = BoundedPlanetaryComputer(prior_bytes)
    result = {"schema": "sdss-banten-gee-b3-landsat-same-scene/1",
              "scope": "one held Banten 2022 native Landsat 8 micro-window", "chip_side_pixels": CHIP_SIZE,
              "max_new_response_body_bytes": BYTE_CAP, "status": "BLOCKED",
              "export_submitted": False, "data_lake_registration_written": False}
    try:
        asset, gee, crs, affine, result["held"] = held_window(staging)
        _, _, item_raw = remote.request("GET", ITEM_URL, {}, 128 * 1024)
        result["identity"] = parse_item(item_raw, asset)
        remote.authenticate()
        try:
            _, _, metadata = remote.request("GET", URLS["MTL"], {}, 128 * 1024)
        except TransferError as error:
            if str(error) != "LANDSAT_PC_HTTP_404":
                raise
            result["usgs_mtl"] = {"status": "UNAVAILABLE_HTTP_404",
                                  "identity_basis": "exact_producer_path_and_pinned_gee_metadata"}
        else:
            result["usgs_mtl"] = parse_mtl(metadata)
        stac = {}
        result["stac_window"] = {}
        for band in ("QA_PIXEL", "QA_RADSAT", *BANDS):
            stac[band], source_crs, window = read_cog_chip(remote, band, crs, affine)
            result["stac_window"][band] = {"crs": source_crs, "col_row_width_height": window,
                                           "native_chip_sha256": sha256(stac[band].tobytes()).hexdigest(),
                                           "etag": remote.pins[URLS[band]]["etag"]}
        result["gee_window"] = {"crs": crs.to_string(), "transform": list(affine)[:6],
                                "native_chip_sha256": {band: sha256(array.tobytes()).hexdigest()
                                                       for band, array in gee.items()}}
        result["comparison"] = compare(gee, stac, crs, affine)
        comparison = result["comparison"]
        fully_equal = (comparison["clear_mask_disagreements"] == 0
                       and all(qa["equal_dn"] == qa["pixels"] for qa in comparison["qa_equality"].values())
                       and all(row["native_equal_dn"] == row["native_pixels"] and row["grid_100m_common_valid"] > 0
                               for row in comparison["reflectance"].values()))
        result["status"] = "VERIFIED_NATIVE_SAME_SCENE" if fully_equal else "VERIFIED_DIFFERENCES_REQUIRE_REVIEW"
    except (TransferError, ValueError, KeyError, OSError) as error:
        label = error.args[0] if error.args and isinstance(error.args[0], str) else ""
        result["blocker"] = label if re.fullmatch(r"LANDSAT_[A-Z_0-9]+", label) else type(error).__name__
    result["response_body_bytes"] = remote.body_bytes
    result["prior_response_body_bytes"] = prior_bytes
    result["total_response_body_bytes"] = prior_bytes + remote.body_bytes
    result["request_count"] = len(remote.events)
    result["http_429_seen"] = any(event["status"] == 429 for event in remote.events)
    result["requests"] = remote.events
    result["verified_at"] = datetime.now(timezone.utc).isoformat()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("staging", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--prior-response-body-bytes", type=int, default=0)
    args = parser.parse_args()
    args.output.write_text(json.dumps(run(args.staging, args.prior_response_body_bytes), indent=2) + "\n",
                           encoding="utf-8")


if __name__ == "__main__":
    main()
