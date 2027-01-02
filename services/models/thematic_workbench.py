"""Register bounded, private thematic evidence from pinned Banten Data Lake assets."""

import argparse
import json
import os
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from services.api.lcluc_boundaries import SNAPSHOT_SHA256
from services.spatial.registry import digest, encoded
from services.storage.objects import ObjectStore
from services.storage.store import LineageStore, StorageError

from .thematic_catalog import BANTEN, RECIPE_VERSION, RECIPES, SCHEMA

MAX_INPUT_BYTES = 12 * 1024**2
MAX_OUTPUT_BYTES = 6 * 1024**2
MAX_MAP_EDGE = 800
RESULT_PREFIX = "thematic-result-"


def read_input(objects, owner, pin, path):
    if not 0 < pin["byte_count"] <= MAX_INPUT_BYTES:
        raise StorageError("THEMATIC_INPUT_BUDGET_EXCEEDED")
    with path.open("wb") as stream:
        objects.verify(owner, pin["sha256"], pin["byte_count"], stream)


def measure_classes(src, class_codes):
    import numpy as np

    counts = {code: 0 for code in class_codes}
    valid = 0
    for _, window in src.block_windows(1):
        data = src.read(1, window=window, masked=True).compressed()
        classified = np.isin(data, (1, 2, 4, 5, 7, 8, 9, 11))
        valid += int(np.count_nonzero(classified))
        values, pixels = np.unique(data[classified], return_counts=True)
        for code, count in zip(values, pixels, strict=True):
            if code in counts:
                counts[code] += int(count)
    if not valid:
        raise StorageError("THEMATIC_EMPTY_OBSERVATION")
    return valid, counts


def raster_aoi(src, province):
    import rasterio.features
    from pyproj import Transformer
    from shapely.geometry import mapping
    from shapely.ops import transform

    to_native = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
    shape = transform(to_native.transform, province)
    return rasterio.features.geometry_mask(
        [mapping(shape)], out_shape=src.shape, transform=src.transform, invert=True,
    )


def same_grid(primary, other):
    if (primary.crs, primary.transform, primary.shape) != (other.crs, other.transform, other.shape):
        raise StorageError("THEMATIC_NATIVE_QA_GRID_MISMATCH")


def numeric_values(src, paths, recipe, province):
    import numpy as np
    import rasterio
    from rasterio.warp import Resampling, reproject

    cell = src.read(1, masked=True).astype("float32")
    cell.mask = np.ma.getmaskarray(cell) | ~raster_aoi(src, province)
    keep = ~np.ma.getmaskarray(cell) & np.isfinite(cell.filled(np.nan))
    values = cell.filled(np.nan) * recipe.scale[0] + recipe.scale[1]
    quality_metrics = []
    if recipe.kind == "sar":
        with rasterio.open(paths[1]) as later:
            if (later.crs != src.crs or later.res != src.res or max(*src.shape, *later.shape) > 2048):
                raise StorageError("THEMATIC_SAR_NATIVE_GRID_INVALID")
            joined = np.full(src.shape, np.nan, np.float32)
            reproject(
                later.read(1, masked=True).astype("float32").filled(np.nan), joined,
                src_transform=later.transform, src_crs=later.crs, dst_transform=src.transform, dst_crs=src.crs,
                src_nodata=np.nan, dst_nodata=np.nan, resampling=Resampling.nearest,
            )
            values = joined - values
            keep &= np.isfinite(joined)
    elif recipe.kind in ("ndvi", "burn", "lst"):
        with rasterio.open(paths[1]) as quality:
            same_grid(src, quality)
            quality_band = quality.read(1, masked=True)
            q = quality_band.filled(0).astype("uint16")
            keep &= ~np.ma.getmaskarray(quality_band)
        if recipe.kind == "ndvi":
            keep &= (q == 0) & (values >= -1) & (values <= 1)
        elif recipe.kind == "burn":
            keep &= ((q & 3) == 3) & (values >= 1) & (values <= 366)
        else:
            with rasterio.open(paths[2]) as saturation, rasterio.open(paths[3]) as uncertainty:
                same_grid(src, saturation)
                same_grid(src, uncertainty)
                radsat = saturation.read(1, masked=True)
                st_qa = uncertainty.read(1, masked=True)
                keep &= ((q & 63) == 0) & ~np.ma.getmaskarray(radsat) & (radsat.filled(1) == 0)
                keep &= ~np.ma.getmaskarray(st_qa) & (st_qa.filled(-1) >= 0)
                if np.any(keep):
                    quality_metrics.append({
                        "label": "ST_QA 평균 불확실성", "value": round(float(st_qa[keep].mean()) * 0.01, 3), "unit": "K",
                    })
    else:
        if recipe.unit == "%":
            keep &= (values >= 0) & (values <= 100)
        elif recipe.unit == "mm/day":
            keep &= values >= 0
    return np.where(keep, values, np.nan), quality_metrics


def preview_grid(src):
    from affine import Affine
    from rasterio.transform import array_bounds
    from rasterio.warp import calculate_default_transform, transform_bounds

    affine, width, height = calculate_default_transform(
        src.crs, "EPSG:3857", src.width, src.height, *src.bounds,
    )
    if width < 1 or height < 1 or src.transform.b or src.transform.d:
        raise StorageError("THEMATIC_WARP_GRID_INVALID")
    max_edge = max(width, height)
    if max_edge > MAX_MAP_EDGE:
        new_width = max(1, round(width * MAX_MAP_EDGE / max_edge))
        new_height = max(1, round(height * MAX_MAP_EDGE / max_edge))
        affine *= Affine.scale(width / new_width, height / new_height)
        width, height = new_width, new_height
    bounds = transform_bounds("EPSG:3857", "EPSG:4326", *array_bounds(height, width, affine))
    return affine, width, height, list(bounds)


def make_preview(src, data, recipe):
    import numpy as np
    from PIL import Image
    from rasterio.warp import Resampling, reproject

    affine, width, height, bounds = preview_grid(src)
    codes = recipe.thematic
    empty = 0 if codes else np.nan
    out = np.full((height, width), empty, dtype="uint16" if codes else "float32")
    reproject(
        data, out, src_transform=src.transform, src_crs=src.crs, dst_transform=affine, dst_crs="EPSG:3857",
        src_nodata=empty, dst_nodata=empty, resampling=Resampling.nearest,
    )
    rgba = np.zeros((*out.shape, 4), dtype=np.uint8)
    if codes:
        legend = []
        for code, label, color in codes:
            rgba[out == code] = (*bytes.fromhex(color[1:]), 255)
            legend.append({"label": label, "color": color})
    else:
        minimum, maximum = recipe.bounds
        low, high = (39, 107, 174), (253, 177, 59)
        valid = np.isfinite(out)
        values = np.clip((out[valid] - minimum) / (maximum - minimum), 0, 1)
        for index, (a, b) in enumerate(zip(low, high, strict=True)):
            rgba[:, :, index][valid] = (a + (b - a) * values).astype("uint8")
        rgba[:, :, 3][valid] = 255
        legend = [{"label": f"{minimum:g} {recipe.unit}", "color": "#276bae"},
                  {"label": f"{maximum:g} {recipe.unit}", "color": "#fdb13b"}]
    data = BytesIO()
    Image.fromarray(rgba).save(data, "PNG")
    return {"bounds": bounds, "legend": legend}, data.getvalue()


def cover_change(before, after, recipe):
    import numpy as np
    import rasterio
    from PIL import Image
    from rasterio.warp import Resampling, reproject

    same_grid(before, after)
    if before.crs.to_epsg() != 6933:
        raise StorageError("THEMATIC_ESRI_EQUAL_AREA_REQUIRED")
    classes = {code: label for code, label, _ in recipe.thematic}
    codes = tuple(classes)
    transitions = np.zeros(144, dtype="int64")
    for _, window in before.block_windows(1):
        left = before.read(1, window=window, masked=True)
        right = after.read(1, window=window, masked=True)
        valid = (~np.ma.getmaskarray(left) & ~np.ma.getmaskarray(right)
                 & np.isin(left.data, codes) & np.isin(right.data, codes))
        pairs = left.data[valid].astype("int16") * 12 + right.data[valid]
        transitions += np.bincount(pairs, minlength=144)
    observed = int(transitions.sum())
    if not observed:
        raise StorageError("THEMATIC_EMPTY_OBSERVATION")
    stable = sum(transitions[code * 13] for code in codes)
    pixel_ha = before.res[0] * before.res[1] / 10_000
    metrics = [
        {"label": "공통 유효 면적", "value": round(observed * pixel_ha, 2), "unit": "ha"},
        {"label": "클래스가 바뀐 면적", "value": round((observed - stable) * pixel_ha, 2), "unit": "ha"},
    ]
    ranked = sorted(((n, a, b) for a in codes for b in codes if a != b and (n := transitions[a*12+b])),
                    reverse=True)
    metrics.extend({"label": classes[a] + " → " + classes[b], "value": round(n * pixel_ha, 2), "unit": "ha"}
                   for n, a, b in ranked[:4])
    affine, width, height, bounds = preview_grid(before)
    views = []
    for src in (before, after):
        data = np.zeros((height, width), dtype=np.uint8)
        reproject(rasterio.band(src, 1), data, src_nodata=0, dst_nodata=0,
                  dst_transform=affine, dst_crs="EPSG:3857", resampling=Resampling.nearest)
        views.append(data)
    comparable = np.isin(views[0], codes) & np.isin(views[1], codes)
    changed = comparable & (views[0] != views[1])
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[comparable] = (84, 111, 132, 185)
    rgba[changed] = (239, 121, 51, 255)
    png = BytesIO()
    Image.fromarray(rgba).save(png, "PNG")
    return metrics, {"bounds": bounds, "legend": [
        {"label": "유지", "color": "#546f84"}, {"label": "분류 변화", "color": "#ef7933"},
    ]}, png.getvalue()


def raster_result(paths, recipe, province):
    import numpy as np
    import rasterio

    with rasterio.open(paths[0]) as src:
        if src.count != 1 or not src.crs or src.width * src.height > 260_000_000:
            raise StorageError("THEMATIC_NATIVE_RASTER_LIMIT")
        grid = {"crs": src.crs.to_string(), "shape": list(src.shape),
                "pixel_size": list(src.res), "pixel_unit": "degree" if src.crs.is_geographic else "m"}
        if recipe.kind == "esri-change":
            with rasterio.open(paths[1]) as later:
                metrics, image, preview = cover_change(src, later, recipe)
        elif recipe.kind == "esri":
            if src.crs.to_epsg() != 6933:
                raise StorageError("THEMATIC_ESRI_EQUAL_AREA_REQUIRED")
            total, counts = measure_classes(src, [code for code, _, _ in recipe.thematic])
            extent = src.res[0] * src.res[1] / 10_000
            metrics = [{"label": f"{label} 면적", "value": round(counts[code] * extent, 2), "unit": "ha"}
                       for code, label, _ in recipe.thematic]
            metrics.append({"label": "유효 분류 면적", "value": round(total * extent, 2), "unit": "ha"})
            image, preview = make_preview(src, rasterio.band(src, 1), recipe)
        elif recipe.kind == "mapbiomas":
            observed = src.read(1, masked=True)
            keep = ~np.ma.getmaskarray(observed) & raster_aoi(src, province) & ~np.isin(observed.data, (0, 27, 65535))
            data = np.where(keep, observed.data, 0).astype("uint16")
            total = int(np.count_nonzero(keep))
            if not total:
                raise StorageError("THEMATIC_EMPTY_OBSERVATION")
            metrics = [{"label": f"{label} 픽셀", "value": int(np.count_nonzero(data == code)), "unit": "픽셀"}
                       for code, label, _ in recipe.thematic]
            metrics.append({"label": "반텐 경계 내 비교 유효 픽셀", "value": total, "unit": "픽셀"})
            image, preview = make_preview(src, data, recipe)
        else:
            data, quality = numeric_values(src, paths, recipe, province)
            values = data[np.isfinite(data)]
            if not values.size:
                raise StorageError("THEMATIC_EMPTY_OBSERVATION")
            metrics = [{"label": "유효 픽셀", "value": int(values.size), "unit": "픽셀"}]
            metrics += [{"label": label, "value": round(float(func(values)), 4), "unit": recipe.unit}
                        for label, func in (("최솟값", np.min), ("평균", np.mean), ("최댓값", np.max))]
            metrics += quality
            image, preview = make_preview(src, data, recipe)
    return grid, metrics, image, {"preview": preview}


def coast_result(path, province):
    from pyproj import Geod
    from shapely import get_parts
    from shapely.geometry import MultiLineString, mapping, shape

    features = json.loads(path.read_bytes())["features"]
    lines = []
    for feature in features:
        geom = shape(feature["geometry"])
        if geom.geom_type not in ("LineString", "MultiLineString") or not geom.is_valid:
            raise StorageError("THEMATIC_COAST_SOURCE_INVALID")
        clipped = geom.intersection(province)
        lines.extend(item for item in get_parts(clipped) if item.geom_type == "LineString")
    if not lines:
        raise StorageError("THEMATIC_EMPTY_OBSERVATION")
    clipped = MultiLineString(lines)
    simplified = clipped.simplify(0.00015, preserve_topology=True)
    geometry = {"type": "Feature", "geometry": mapping(simplified), "properties": {"title": "BIG 해안선 표본"}}
    metrics = [{"label": "반텐 경계 내 표본 해안선 길이", "value": round(Geod(ellps="WGS84").geometry_length(clipped), 2),
                "unit": "m"}, {"label": "원천 선형 객체", "value": len(features), "unit": "개"}]
    return {"crs": "EPSG:4326"}, metrics, {"bounds": list(simplified.bounds), "legend": [
        {"label": "등록 해안선 표본", "color": "#efaf35"},
    ]}, {"geometry": encoded(geometry)}


def dataset_inputs(tx, recipe):
    src = tx.get_node("dataset", recipe.key)
    boundary = tx.get_node("dataset", BANTEN)
    border = tx.get_asset("dataset", BANTEN, "source")
    if not src or not boundary or not border or border["sha256"] != SNAPSHOT_SHA256:
        raise StorageError("THEMATIC_BANTEN_SOURCE_MISSING")
    doc = src["document"]
    qc = doc.get("qc")
    if recipe.kind not in ("esri", "esri-change", "line") and (not isinstance(qc, dict) or qc.get("status") != "PASS"):
        raise StorageError("THEMATIC_SOURCE_QC_REQUIRED")
    roles = [tx.get_asset("dataset", recipe.key, role) for role in recipe.roles]
    if not all(roles):
        raise StorageError("THEMATIC_SOURCE_ASSET_MISSING")
    provenance = {
        "dataset_id": recipe.key, "dataset_sha256": src["sha256"], "product": recipe.source_name,
        "source_url": recipe.source_url or None, "version": (
            "v003" if recipe.kind.startswith("esri") else "4.1 2024" if recipe.kind == "mapbiomas" else src["sha256"][:16]
        ),
        "period": recipe.period,
        "assets": [{"purpose": purpose, **asset} for purpose, asset in zip(recipe.roles, roles, strict=True)],
        "boundary_dataset_id": BANTEN, "boundary_dataset_sha256": boundary["sha256"],
        "boundary_sha256": SNAPSHOT_SHA256,
    }
    if isinstance(qc, dict):
        if qc.get("acquired"):
            provenance["observed_at"] = qc["acquired"]
        if qc.get("acquired_end"):
            provenance["observed_end"] = qc["acquired_end"]
    return provenance, border


def register_layer(store, objects, institution, key):
    from shapely.geometry import shape

    recipe = RECIPES[key]
    with store.transaction(institution) as tx:
        provenance, border = dataset_inputs(tx, recipe)
    with TemporaryDirectory(prefix="sdss-theme-") as directory:
        root = Path(directory)
        aoi = root / "aoi.geojson"
        read_input(objects, institution, border, aoi)
        province = shape(next(feature["geometry"] for feature in json.loads(aoi.read_bytes())["features"]
                              if feature["properties"]["province_id"] == "banten"))
        if not province.is_valid or province.is_empty:
            raise StorageError("THEMATIC_BANTEN_GEOMETRY_INVALID")
        paths = [root / f"input-{index}" for index in range(len(recipe.roles))]
        for pin, target in zip(provenance["assets"], paths, strict=True):
            read_input(objects, institution, pin, target)
        grid, metrics, layout, files = (coast_result(paths[0], province) if recipe.kind == "line" else
                                         raster_result(paths, recipe, province))
        core = {
            "schema": SCHEMA, "key": key, "title": recipe.title, "recipe": RECIPE_VERSION, "region": "banten",
            "provenance": provenance, "native_grid": grid, "layout": layout, "metrics": metrics,
            "limitation": recipe.limitation, "evidence_level": "VERIFIED_REAL",
            "usage": "PRIVATE_STAGING_REFERENCE", "independent_accuracy": None,
            "deployment": "BLOCKED", "institutional_approval": "NOT_APPROVED",
        }
        files["report"] = encoded(core)
        pins = {}
        for role, value in files.items():
            if not 0 < len(value) <= MAX_OUTPUT_BYTES:
                raise StorageError("THEMATIC_RESULT_BUDGET_EXCEEDED")
            artifact = root / role
            artifact.write_bytes(value)
            pin = {"sha256": sha256(value).hexdigest(), "byte_count": len(value)}
            objects.put(institution, artifact, pin["sha256"], pin["byte_count"])
            pins[role] = pin
    key_digest = digest(core | {"artifacts": pins})
    result_id = RESULT_PREFIX + key_digest
    job_id = "thematic-job-" + key_digest
    result = core | {"result_id": result_id, "job_id": job_id, "artifacts": pins}
    job = {"schema": "sdss-thematic-job/1", "result_id": result_id, "source_dataset_id": recipe.key,
           "boundary_dataset_id": BANTEN, "recipe": RECIPE_VERSION, "status": "SUCCEEDED_STAGING"}
    with store.transaction(institution) as tx:
        if dataset_inputs(tx, recipe) != (provenance, border):
            raise StorageError("THEMATIC_INPUT_CHANGED_DURING_PROCESSING")
        tx.put_node("job", job_id, digest(job), job)
        tx.put_node("result", result_id, digest(result), result)
        tx.link("dataset", recipe.key, "job", job_id)
        tx.link("dataset", BANTEN, "job", job_id)
        tx.link("job", job_id, "result", result_id)
        for role, pin in pins.items():
            tx.bind_asset("result", result_id, role, pin["sha256"], pin["byte_count"])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layers", nargs="+", choices=tuple(RECIPES))
    args = parser.parse_args()
    if os.getenv("SDSS_THEMATIC_WRITE_ENVIRONMENT") != "staging":
        raise SystemExit("THEMATIC_STAGING_WRITE_DISABLED")
    owner = os.environ["SDSS_STORAGE_INSTITUTION"]
    store = LineageStore(os.environ["SDSS_STORAGE_DSN"])
    objects = ObjectStore.from_env()
    for layer in dict.fromkeys(args.layers):
        result = register_layer(store, objects, owner, layer)
        print(json.dumps({key: result[key] for key in ("key", "result_id", "metrics", "artifacts")},
                         ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
