"""Measure Banten Sentinel-2 residual gaps and price a footprint-only shortlist."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from math import ceil
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import numpy as np
import rasterio
from PIL import Image
from rasterio.features import geometry_mask
from rasterio.transform import array_bounds
from shapely.geometry import shape
from shapely.ops import transform

from services.datahub.collection_pipeline import checkpoint, encode, pin, utcnow
from services.datahub.westjava_native import ROOT as WEST_NATIVE
from services.lcluc.annual_inputs import Pin
from services.lcluc.banten_optical_intake import S2, sample_stack
from services.lcluc.province_optical_plan import DEST, PROJECT, SNAPSHOT_SHA256, boundary

YEARS = (2021, 2022, 2025)
BANDS = (*S2, "scl")
WEST_NAMES = ("B02", "B03", "B04", "B08", "B11", "B12", "SCL")
OBJECT_HOST = "sentinel-cogs.s3.us-west-2.amazonaws.com"
STAGING = Path("data/staging/banten-optical-intake/annual/sentinel-2")
OUTPUT = Path("data/staging/datahub-collection/banten-sentinel-gaps")
COLORS = [(0, 0, 0, 0), (178, 39, 68, 255), (244, 155, 46, 255), (26, 126, 101, 255)]


def read(path):
    return json.loads(path.read_bytes())


def safe_pin(info, root):
    return Pin.model_validate({k: info[k] for k in ("path", "bytes", "sha256")}).local(root)


def west_supplement(root, year, polygon, grid, inside, physical, clear):
    """Use complete same-year West Java receipts only at a Banten intersection."""
    from contextlib import ExitStack

    batch_path = root / WEST_NATIVE / "sentinel-2" / str(year) / "batch-complete.json"
    if not batch_path.is_file():
        raise ValueError("WEST_JAVA_ARCHIVE_INDEX_UNAVAILABLE")
    batch = read(batch_path)
    if (batch["region"], batch["year"], batch["sensor"]) != ("west_java", year, "sentinel-2"):
        raise ValueError("WEST_JAVA_ARCHIVE_SCOPE_MISMATCH")
    used = []
    for receipt in batch["scenes"]:
        source = read(safe_pin(receipt, root))
        if (source["year"], source["sensor"]) != (year, "sentinel-2"):
            raise ValueError("WEST_JAVA_RECEIPT_SCOPE_MISMATCH")
        item = read(safe_pin(source["stac"], root))
        if (item["id"] != source["scene_id"] or item["properties"]["datetime"][:4] != str(year)
                or item["collection"] != "sentinel-2-l2a"):
            raise ValueError("WEST_JAVA_SCENE_OR_YEAR_MISMATCH")
        footprint = shape(item["geometry"])
        if not footprint.is_valid or footprint.intersection(polygon).area <= 0:
            continue
        assets = {
            target: {field: source["assets"][name][field] for field in ("path", "bytes", "sha256")}
            for target, name in zip(BANDS, WEST_NAMES, strict=True)
        }
        if any(source["assets"][name]["uri"] != item["assets"][name]["href"] for name in WEST_NAMES):
            raise ValueError("WEST_JAVA_ASSET_IDENTITY_MISMATCH")
        with ExitStack() as stack:
            _, footprint_pixels, qa = sample_stack(stack, {"assets": assets}, grid, "sentinel-2", S2, root=root)
        eligible = inside & footprint_pixels & qa
        gain = int((eligible & ~clear).sum())
        physical |= inside & footprint_pixels
        clear |= eligible
        used.append({"id": item["id"], "platform": item["properties"].get("platform"),
                     "tile": item["properties"].get("s2:mgrs_tile"),
                     "date": item["properties"]["datetime"][:10], "new_clear_pixels": gain})
    return used


def identity(item):
    props = item["properties"]
    return (props.get("platform", "").lower(), props.get("s2:mgrs_tile") or item["id"].split("_")[1],
            props["datetime"][:10])


def shortlist(page, already_held, gap, grid, year, needed, known_ids=()):
    candidates = []
    for item in page["features"]:
        props = item["properties"]
        if (item.get("collection") != "sentinel-2-l2a" or props["datetime"][:4] != str(year)
                or not set(BANDS) <= item["assets"].keys() or item["id"].lower() in known_ids):
            continue
        key = identity(item)
        if key in already_held:
            continue
        footprint = shape(item["geometry"])
        if not footprint.is_valid or footprint.is_empty:
            continue
        projection = transform(PROJECT, footprint)
        hit = gap & geometry_mask([projection], gap.shape, grid["transform"], invert=True)
        if hit.any():
            cloud = props.get("eo:cloud_cover")
            candidates.append((item, key, cloud if cloud is not None and 0 <= cloud <= 100 else 100.0, hit))
    remaining = gap.copy()
    chosen = []
    total = 0
    threshold = 0 if needed == 0 else None
    available = len(candidates)
    while candidates and len(chosen) < 8:
        ranked = [(int((mask & remaining).sum()), cloud, item["id"], i)
                  for i, (item, _, cloud, mask) in enumerate(candidates)]
        gain, _, _, index = max(ranked, key=lambda row: (row[0] * (1 - row[1] / 100), row[0], -row[1], row[2]))
        if gain == 0:
            break
        item, key, cloud, mask = candidates.pop(index)
        candidates = [row for row in candidates if row[1] != key]
        remaining &= ~mask
        total += gain
        chosen.append((item, cloud, gain))
        if threshold is None and total >= needed:
            threshold = len(chosen)
    return chosen, total, threshold, available


def head(url):
    parts = urlsplit(url)
    if (parts.scheme, parts.netloc) != ("https", OBJECT_HOST) or parts.query or parts.fragment \
            or not parts.path.startswith("/sentinel-s2-l2a-cogs/") or not parts.path.endswith(".tif"):
        raise ValueError("SENTINEL_ESTIMATE_URL_UNAPPROVED")
    try:
        response = httpx.head(url, timeout=12, follow_redirects=False)
        length = int(response.headers.get("content-length", "0"))
        if response.status_code != 200 or not 0 < length < 600_000_001:
            return {"status": f"HTTP_{response.status_code}", "bytes": None}
        return {"status": "HEAD_VERIFIED", "bytes": length, "etag": response.headers.get("etag")}
    except (httpx.HTTPError, ValueError) as error:
        return {"status": type(error).__name__, "bytes": None}


def measure(root, output, polygon, year):
    receipt_path = root / STAGING / str(year) / "receipt.json"
    receipt = read(receipt_path)
    if (receipt["year"], receipt["sensor"], receipt["boundary_sha256"]) != (year, "sentinel-2", SNAPSHOT_SHA256):
        raise ValueError("BANTEN_OPTICAL_RECEIPT_SCOPE_MISMATCH")
    support_path = safe_pin(receipt["mosaics"]["support"], root)
    with rasterio.open(support_path) as source:
        if source.crs.to_epsg() != 6933 or source.count != 4 or source.res != (100, 100):
            raise ValueError("BANTEN_SUPPORT_GRID_MISMATCH")
        grid = {"crs": source.crs, "transform": source.transform, "width": source.width, "height": source.height}
        inside, physical, clear = source.read([1, 2, 3]).astype(bool)
    if tuple(int(a.sum()) for a in (inside, physical, clear)) != tuple(receipt[k] for k in ("aoi_pixels", "physical_pixels", "clear_pixels")):
        raise ValueError("BANTEN_SUPPORT_COUNTER_MISMATCH")
    additional = west_supplement(root, year, polygon, grid, inside, physical, clear)
    gap = inside & ~clear
    values = np.zeros(inside.shape, dtype=np.uint8)
    values[inside], values[physical], values[clear] = 1, 2, 3
    tif, png = (output / f"{year}.{suffix}" for suffix in ("tif", "png"))
    tmp = tif.with_suffix(".tmp")
    with rasterio.open(tmp, "w", driver="GTiff", **grid, count=1, dtype="uint8", nodata=0,
                       tiled=True, compress="deflate") as dst:
        dst.write(values, 1)
        dst.write_colormap(1, dict(enumerate(COLORS)))
    tmp.replace(tif)
    image = Image.fromarray(np.asarray(COLORS, dtype=np.uint8)[values])
    image.thumbnail((960, 820), Image.Resampling.NEAREST)
    encoded = BytesIO()
    image.save(encoded, format="PNG", optimize=True)
    checkpoint(png, encoded.getvalue())

    page_path = root / DEST / f"sentinel-2-{year}.stac.json"
    held_plan = read(root / DEST / "scene-plan.json")
    plan = next(row for row in held_plan["entries"] if row["year"] == year and row["sensor"] == "sentinel-2")
    if safe_pin(plan["pinned_stac"], root) != page_path.resolve():
        raise ValueError("BANTEN_STAC_PAGE_PIN_MISMATCH")
    page = read(page_path)
    known = {(x["platform"].lower(), x["tile"], x["date"]) for x in additional
             if x["platform"] and x["tile"]}
    known |= {identity(item) for item in page["features"] if item["id"] in receipt["native_receipts"]}
    needed = max(0, ceil(0.8 * int(inside.sum())) - int(clear.sum()))
    chosen, covered, threshold, available = shortlist(
        page, known, gap, grid, year, needed, {key.lower() for key in receipt["native_receipts"]},
    )
    urls = list(dict.fromkeys(item["assets"][band]["href"] for item, _, _ in chosen for band in BANDS))
    with ThreadPoolExecutor(max_workers=4) as pool:
        sizes = dict(zip(urls, pool.map(head, urls), strict=True))
    estimates = []
    for item, cloud, gain in chosen:
        assets = {band: sizes[item["assets"][band]["href"]] for band in BANDS}
        complete = all(value["bytes"] is not None for value in assets.values())
        estimates.append({"id": item["id"], "observed_at": item["properties"]["datetime"],
                          "cloud_pct_whole_scene": cloud, "unique_gap_pixels": gain, "assets": assets,
                          "full_cog_bytes": sum(x["bytes"] for x in assets.values()) if complete else None})

    def total(rows):
        return sum(row["full_cog_bytes"] for row in rows) if all(row["full_cog_bytes"] is not None for row in rows) else None

    return {
        "year": year, "analysis_grid_m": 100, "crs": "EPSG:6933",
        "bounds": list(array_bounds(grid["height"], grid["width"], grid["transform"])),
        "aoi_pixels": int(inside.sum()), "clear_pixels": int(clear.sum()),
        "no_source_pixels": int((inside & ~physical).sum()), "qa_gap_pixels": int((physical & ~clear).sum()),
        "threshold_additional_clear_pixels": needed, "original_clear_pixels": receipt["clear_pixels"],
        "held_banten_scenes": receipt["scene_count"], "additional_held_overlap_scenes": additional,
        "catalog_scope": "PINNED_FIRST_PAGE_JUNE_TO_OCTOBER_NOT_FULL_CATALOG",
        "catalog_candidates_intersecting_gap": available, "catalog_pin": pin(page_path, root),
        "footprint_covered_gap_pixels": covered, "threshold_shortlist_scenes": threshold,
        "threshold_full_cog_bytes": total(estimates[:threshold]) if threshold is not None else None,
        "shortlist_full_cog_bytes": total(estimates), "shortlist": estimates,
        "acquisition_started": False, "data_body_transferred_bytes": 0,
        "files": {"png": pin(png, output), "tif": pin(tif, output)},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    root, polygon = Path.cwd(), boundary()
    rows = []
    for year in YEARS:
        row = measure(root, args.output, polygon, year)
        rows.append(row)
        print(year, row["clear_pixels"], row["qa_gap_pixels"], row["shortlist_full_cog_bytes"], flush=True)
    checkpoint(args.output / "index.json", encode({
        "schema": "sdss-banten-sentinel-gaps/1", "boundary_sha256": SNAPSHOT_SHA256,
        "checked_at": utcnow(), "rows": rows,
        "legend": {"1": "PHYSICAL_GAP", "2": "QA_GAP", "3": "VALID"},
    }))


if __name__ == "__main__":
    main()
