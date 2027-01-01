"""Bounded PostGIS polygon analysis and GDAL/Rasterio native-grid statistics."""

import json
from contextlib import ExitStack
from io import BytesIO
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory

from services.lcluc.banten_area_comparison import ESRI_CLASSES

from .registry import SpatialError, verify_asset

THEMATIC = tuple(code for code, _ in ESRI_CLASSES if code != 10)
CLASS_NAMES = dict(ESRI_CLASSES)
PALETTE = {1: "#1a5bab", 2: "#358221", 4: "#87d19e", 5: "#ffdb5c", 7: "#ed022a",
           8: "#ede9e4", 9: "#f2faff", 11: "#dfc35a", 12: "#f7941d",
           13: "#e12564", 14: "#a15ce8", 15: "#31c6d6"}
VECTOR_SQL = {
    "intersect": "ST_Intersection(a, b)", "clip": "ST_Intersection(a, b)",
    "union": "ST_Union(a, b)", "difference": "ST_Difference(a, b)",
    "buffer": "ST_Buffer(a, %s)",
    "dissolve": "ST_UnaryUnion(a)", "spatial-join": "a", "vector-metrics": "a",
}


def geometry(tx, objects, layer):
    cache = BytesIO()
    verify_asset(objects, tx.institution, layer, cache)
    if layer["id"] == "banten":
        # The GeoLLM study sealed the exact One Map province geometry in PostGIS.
        return tx.get_node("dataset", layer["dataset_id"])["coverage"]
    source = json.loads(cache.getvalue())
    if source.get("type") != "FeatureCollection" or "crs" in source:
        raise SpatialError("GEOJSON_CRS84_REQUIRED")
    matches = [item["geometry"] for item in source["features"]
               if str(item["properties"]["kdpkab"]) == layer["id"]]
    if len(matches) != 1:
        raise SpatialError("DISTRICT_GEOMETRY_NOT_UNIQUE")
    # The approved BIG receipt excludes Z from the horizontal analysis.
    return tx.connection.execute(
        "SELECT ST_AsGeoJSON(ST_Force2D(ST_GeomFromGeoJSON(%s)),15)::jsonb AS geometry",
        (json.dumps(matches[0]),),
    ).fetchone()["geometry"]


def prepare_polygon(tx, value):
    if not isinstance(value, dict) or value.get("type") not in {"Polygon", "MultiPolygon"}:
        raise SpatialError("POLYGON_REQUIRED")
    row = tx.connection.execute(
        """
        SELECT ST_IsValid(g) AND NOT ST_IsEmpty(g) AND ST_NDims(g) = 2
               AND ST_CoveredBy(g,ST_MakeEnvelope(-180,-90,180,90,4326)) AS valid,
               ST_NPoints(g) AS vertices
          FROM (SELECT ST_SetSRID(ST_GeomFromGeoJSON(%s),4326) AS g) AS input
        """, (json.dumps(value, allow_nan=False),),
    ).fetchone()
    if not row["valid"] or not 4 <= row["vertices"] <= 500_000:
        raise SpatialError("GEOMETRY_INVALID_OR_TOO_COMPLEX")
    return value


def preview_geometry(tx, value):
    return tx.connection.execute(
        """
        SELECT ST_AsGeoJSON(ST_Transform(ST_SimplifyPreserveTopology(
                 ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%s),4326),6933), 25),4326),8)::jsonb AS geometry
        """, (json.dumps(value),),
    ).fetchone()["geometry"]


def feature(geometry, properties):
    return {"type": "Feature", "geometry": geometry, "properties": properties}


def vector(tx, plan, geometries):
    operation = plan["operation"]
    epsg = 32748 if operation == "buffer" else 6933
    encoded = [json.dumps(geometries.get(name)) if name in geometries else None for name in ("a", "b", "aoi")]
    # Expressions come solely from the operation registry. All values are bound parameters.
    expression = VECTOR_SQL[operation]
    params = [part for shape in encoded for part in (shape, epsg)]
    if operation == "buffer":
        params.append(plan["distance_m"])
    row = tx.connection.execute(
        f"""
        WITH inputs AS (
          SELECT ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%s),4326), %s) a,
                 ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%s),4326), %s) b,
                 ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%s),4326), %s) aoi
        ), clipped AS (
          SELECT ST_CollectionExtract(ST_Intersection({expression},aoi),3) g,
                 ST_Intersects(ST_Intersection(a,aoi),ST_Intersection(b,aoi)) matched FROM inputs
        ), measured AS (
          SELECT ST_Transform(g,4326) result, ST_IsEmpty(g) empty, matched FROM clipped
        )
        SELECT CASE WHEN empty THEN NULL ELSE ST_AsGeoJSON(result,12)::jsonb END geometry,
               COALESCE(ST_Area(ST_Transform(result,6933)),0) / 10000.0 AS area_ha,
               COALESCE(ST_Perimeter(result::geography),0) AS perimeter_m, matched
          FROM measured
        """, params,
    ).fetchone()
    metrics = {"area_ha": round(row["area_ha"], 6), "perimeter_m": round(row["perimeter_m"], 3)}
    attributes = {"a_id": plan["a"]["id"], "b_id": plan.get("b", {}).get("id"), **metrics}
    if operation == "spatial-join":
        attributes["intersects"] = row["matched"]
    final = feature(row["geometry"], attributes)
    display = feature(preview_geometry(tx, row["geometry"]) if row["geometry"] else None, attributes)
    return ({"rows": [attributes], "metrics": metrics, "geometry": display,
            "qa": {"execution_crs": f"EPSG:{epsg}", "area_crs": "EPSG:6933", "display_generalization_m": 25,
                   "area_unit": "ha", "perimeter_method": "WGS84 spheroid",
                   "geometry_empty": row["geometry"] is None, "attributes": "pinned input layer IDs"}},
            {"geojson": (".geojson", json.dumps(final, allow_nan=False).encode())})


def raster_preview(image, transform, crs, thermal, change):
    import numpy as np
    from PIL import Image
    from rasterio.transform import array_bounds
    from rasterio.warp import Resampling, calculate_default_transform, reproject

    h, w = image.shape
    bounds = array_bounds(h, w, transform)
    target, width, height = calculate_default_transform(crs, "EPSG:4326", w, h, *bounds)
    destination = np.zeros((height, width), dtype="uint8")
    reproject(image, destination, src_transform=transform, src_crs=crs, src_nodata=0,
              dst_transform=target, dst_crs="EPSG:4326", dst_nodata=0, resampling=Resampling.nearest)
    palette = np.zeros((256, 4), dtype="uint8")
    if thermal:
        for value in range(1, 256):
            palette[value] = (value, 76, 255 - value, 215)
        legend = [{"label": "20–55 °C · 표시 범위", "color": "#b44c74"}]
    else:
        for code, color in PALETTE.items():
            palette[code] = (*bytes.fromhex(color[1:]), 214)
        names = {12: "수목 감소", 13: "시가지 확대", 14: "수목 → 시가지", 15: "기타 변화"} if change else {
            code: CLASS_NAMES[code] for code in THEMATIC}
        legend = [{"label": label, "color": PALETTE[code]} for code, label in names.items()]
    output = BytesIO()
    Image.fromarray(palette[destination]).save(output, format="PNG")
    return {"bounds": list(array_bounds(height, width, target)), "legend": legend}, output.getvalue()


def check_grids(a, b, thermal):
    import numpy as np

    expected = (32648, 30, -9999, 3) if thermal else (6933, 10, 0, 1)
    for src in (a, b) if b else (a,):
        if (src.crs is None or src.crs.to_epsg() != expected[0] or src.res != (expected[1],) * 2
                or src.nodata != expected[2] or src.count != expected[3]
                or src.transform.b != 0 or src.transform.d != 0 or src.width * src.height > 300_000_000):
            raise SpatialError("RASTER_GRID_PROFILE_MISMATCH")
    if thermal and (a.units[1] != "degC" or a.units[2] != "K" or a.tags().get("resampled") != "false"):
        raise SpatialError("THERMAL_UNIT_OR_QC_MISMATCH")
    if not thermal and (a.dtypes[0] != "uint8" or (b and b.dtypes[0] != "uint8")):
        raise SpatialError("CLASS_RASTER_TYPE_MISMATCH")
    if b and (a.shape != b.shape or not np.allclose(tuple(a.transform), tuple(b.transform), rtol=0, atol=1e-8)):
        raise SpatialError("COMMON_GRID_REQUIRED")


def compare_reference(tx, objects, plan, data, metrics):
    if plan["aoi"]["id"] != "banten" or plan["a"]["kind"] != "classification":
        return {"reference_consistency": "REFERENCE_NOT_DEFINED_FOR_SCOPE"}
    asset = tx.get_asset("dataset", plan["a"]["dataset_id"], "audit")
    if not asset:
        return {"reference_consistency": "PUBLISHED_AUDIT_UNAVAILABLE"}
    output = BytesIO()
    verify_asset(objects, tx.institution, {**asset, "asset_sha256": asset["sha256"]}, output)
    audit = json.loads(output.getvalue())
    if tuple(audit["classes"]) != THEMATIC or audit["grid_crs"] != "EPSG:6933":
        raise SpatialError("REFERENCE_CLASS_SCHEMA_MISMATCH")
    if "b" in plan:
        pair = next(
            row for row in audit["pairs"]
            if (row["from_year"], row["to_year"]) == (plan["a"]["year"], plan["b"]["year"])
        )
        prior = [value for row in pair["transition_matrix_ha"] for value in row]
        delta = abs(pair["changed_area_ha"] - metrics["changed_area_ha"])
    else:
        annual = next(row for row in audit["annual"] if row["year"] == plan["a"]["year"])
        prior = [annual["area_ha_by_source_code"][str(code)] for code in THEMATIC]
        delta = abs(sum(prior) - metrics["valid_grid_area_ha"])
    largest_delta = max(abs(expected - observed["area_ha"]) for expected, observed in zip(prior, data, strict=True))
    return {
        "reference_consistency": "MATCH" if max(delta, largest_delta) < 0.00001 else "DIFFERS",
        "reference_audit_sha256": asset["sha256"],
        "reference_total_delta_ha": round(delta, 6),
        "reference_max_cell_delta_ha": round(largest_delta, 6),
    }


def raster(tx, objects, plan, aoi_geometry, cancelled):
    import numpy as np
    import rasterio
    from affine import Affine
    from rasterio.features import geometry_mask, geometry_window
    from rasterio.warp import transform_geom
    from rasterio.windows import Window

    thermal = plan["a"]["kind"] == "thermal"
    change = "b" in plan
    clip = plan["operation"] == "raster-clip"
    with TemporaryDirectory() as temp, ExitStack() as stack:
        paths = []
        for name in ("a", "b") if change else ("a",):
            path = Path(temp) / (name + ".tif")
            with path.open("wb") as file:
                verify_asset(objects, tx.institution, plan[name], file)
            paths.append(path)
        sources = [stack.enter_context(rasterio.open(path)) for path in paths]
        a, *rest = sources
        b = rest[0] if rest else None
        check_grids(a, b, thermal)
        projected = transform_geom("EPSG:4326", a.crs, aoi_geometry)
        from rasterio.errors import WindowError
        try:
            bounds = geometry_window(a, [projected])
        except WindowError as exc:
            raise SpatialError("NO_RASTER_AOI_OVERLAP") from exc
        cols, rows = int(bounds.width), int(bounds.height)
        stride = max(1, ceil(max(cols, rows) / 1024))
        miniature = np.zeros((ceil(rows / stride), ceil(cols / stride)), dtype="uint8")
        affine = a.window_transform(bounds)
        n = inside_count = valid_a = valid_b = 0
        total = uncertainty = 0.0
        lo, hi = float("inf"), -float("inf")
        bins = np.zeros((12, 12) if change else 12, dtype="int64")
        path_out = Path(temp) / "clip.tif"
        writer = None
        if clip:
            profile = a.profile.copy()
            profile.update(width=cols, height=rows, transform=affine, compress="deflate", tiled=False)
            profile.pop("blockxsize", None)
            profile.pop("blockysize", None)
            writer = stack.enter_context(rasterio.open(path_out, "w", **profile))
            writer.descriptions = a.descriptions
            writer.units = a.units
            writer.update_tags(**a.tags())
        block_rows = 32 * stride
        for offset in range(0, rows, block_rows):
            if cancelled():
                raise SpatialError("JOB_CANCELLED")
            height = min(block_rows, rows - offset)
            window = Window(bounds.col_off, bounds.row_off + offset, cols, height)
            mask = geometry_mask([projected], out_shape=(height, cols), invert=True, transform=a.window_transform(window))
            inside_count += int(mask.sum())
            if thermal:
                values = a.read((2, 3), window=window, masked=True)
                valid = mask & ~np.ma.getmaskarray(values).any(axis=0) & np.isfinite(values.data).all(axis=0)
                x = values.data[0][valid]
                n += x.size
                if x.size:
                    total += x.sum(dtype="float64")
                    uncertainty += values.data[1][valid].sum(dtype="float64")
                    lo, hi = min(lo, x.min()), max(hi, x.max())
                image = np.zeros(mask.shape, dtype="uint8")
                image[valid] = np.clip((x - 20) / 35 * 254 + 1, 1, 255)
                if writer:
                    raw = a.read(window=window)
                    raw[:, ~valid] = a.nodata
                    writer.write(raw, window=Window(0, offset, cols, height))
            else:
                first = a.read(1, window=window)
                if (mask & ~np.isin(first, (0, 10, *THEMATIC))).any():
                    raise SpatialError("UNKNOWN_CLASS_CODE")
                valid = mask & np.isin(first, THEMATIC)
                valid_a += int(valid.sum())
                if b:
                    last = b.read(1, window=window)
                    if (mask & ~np.isin(last, (0, 10, *THEMATIC))).any():
                        raise SpatialError("UNKNOWN_CLASS_CODE")
                    last_valid = mask & np.isin(last, THEMATIC)
                    valid_b += int(last_valid.sum())
                    valid &= last_valid
                    bins += np.bincount(first[valid].astype("int32") * 12 + last[valid], minlength=144).reshape(12, 12)
                    changed = valid & (first != last)
                    loss = changed & (first == 2)
                    gain = changed & (last == 7)
                    image = np.select((loss & gain, loss, gain, changed), (14, 12, 13, 15), 0).astype("uint8")
                else:
                    bins += np.bincount(first[valid], minlength=12)
                    image = np.where(valid, first, 0)
                n += int(valid.sum())
            miniature[offset // stride:ceil((offset + height) / stride)] = image[::stride, ::stride]

        if not n:
            raise SpatialError("NO_VALID_PIXELS")
        preview, png = raster_preview(miniature, affine * Affine.scale(stride), a.crs, thermal, change)
        area = a.res[0] * a.res[1] / 10000
        metrics = {"inside_pixels_on_input_grid": inside_count, "valid_pixels": n, "excluded_pixels": inside_count - n,
                   "valid_grid_area_ha": round(n * area, 6)}
        if thermal:
            metrics.update(min_degC=round(float(lo), 6), max_degC=round(float(hi), 6),
                           mean_degC=round(float(total / n), 6),
                           mean_reported_uncertainty_K=round(float(uncertainty / n), 6))
            data = [{"zone": plan["aoi"]["title"], **metrics}]
        elif change:
            changed_count = int(bins.sum() - bins.trace())
            metrics.update(changed_pixels=changed_count, changed_area_ha=round(changed_count * area, 6),
                           tree_loss_area_ha=round(int(bins[2].sum() - bins[2, 2]) * area, 6),
                           built_gain_area_ha=round(int(bins[:, 7].sum() - bins[7, 7]) * area, 6),
                           a_valid_pixels=valid_a, b_valid_pixels=valid_b)
            data = [{"from": CLASS_NAMES[src], "to": CLASS_NAMES[dst], "pixels": int(bins[src, dst]),
                     "area_ha": round(int(bins[src, dst]) * area, 6)} for src in THEMATIC for dst in THEMATIC]
        else:
            data = [{"code": code, "class": CLASS_NAMES[code], "pixels": int(bins[code]),
                     "area_ha": round(int(bins[code]) * area, 6), "percent": round(int(bins[code]) / n * 100, 6)}
                    for code in THEMATIC]
        assets = {"preview": (".png", png)}
        if writer:
            writer.close()
            assets["raster"] = (".tif", path_out.read_bytes())
        reference = compare_reference(tx, objects, plan, data, metrics)
        return {"metrics": metrics, "rows": data, "preview": preview, "qa": {
            "execution_crs": a.crs.to_string(), "resolution_m": list(a.res), "nodata": a.nodata,
            "sampling": "pixel_center", "preview_stride": stride, "preview_crs": "OGC:CRS84",
            "source_window": "BANTEN_NATIVE_GRID_WINDOW" if thermal else "BANTEN_ESRI_V003_EQUAL_AREA",
            "excluded_classes": [] if thermal else [0, 10],
            "independent_accuracy": "NOT_MEASURED", **reference}}, assets
