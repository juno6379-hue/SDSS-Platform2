"""Re-audit held Banten Earth Engine samples without contacting the provider."""

import argparse
import json
from datetime import datetime, time, timezone
from pathlib import Path

import numpy as np
import rasterio

from services.datahub.collection_pipeline import Collection, checkpoint, encode
from services.datahub.collection_sources import CollectionBlocked
from services.datahub.earth_engine_collector import band_arrays
from services.datahub.earth_engine_profiles import PROFILES
from services.datahub.gee_climate_sample import BANDS, measure
from services.lcluc.annual_inputs import Pin

LANDSAT_ST = "gee-landsat-8-st"
SENTINEL_GRD = "gee-sentinel-1-grd"
TERRAIN = {
    "gee-srtm": ("elevation", "EGM96", "RADAR_SURFACE_ELEVATION"),
    "gee-glo30": ("dem", "EGM2008", "DSM"),
}
WATER = "gee-jrc-surface-water"
QA_PIXEL_BITS = {
    "fill": 0, "dilated_cloud": 1, "cirrus": 2, "cloud": 3, "cloud_shadow": 4, "snow": 5,
}


def require(condition, blocker):
    if not condition:
        raise CollectionBlocked(blocker)


def grid_for(dataset):
    return {
        "crs": dataset.crs.to_string(),
        "affine": list(dataset.transform[:6]),
        "height": dataset.height,
        "width": dataset.width,
    }


def statistics(values, unit):
    return {
        "unit": unit,
        "count": int(values.size),
        "min": float(values.min()) if values.size else None,
        "max": float(values.max()) if values.size else None,
        "mean_unweighted_native_pixels": float(values.mean()) if values.size else None,
    }


def load_scene(directory, scene, receipt, index):
    prefix = f"scene-{index:02d}"
    raw_assets, standard_assets = receipt["raw_assets"], receipt["standard_assets"]
    metadata_pin = Pin.model_validate(raw_assets[f"{prefix}-metadata"])
    metadata = json.loads(metadata_pin.local(directory).read_bytes())
    require(metadata.get("name") == scene["id"] and metadata.get("updateTime") == scene["updated_at"]
            and metadata.get("startTime") == scene["acquired"],
            "GEE_NATIVE_QC_ASSET_VERSION_MISMATCH")
    bands = {}
    for group_index, group in enumerate(scene["window_groups"], 1):
        role = f"{prefix}-g{group_index:02d}"
        source_pin = Pin.model_validate(raw_assets[f"{role}-source"])
        mask_pin = Pin.model_validate(raw_assets[f"{role}-mask"])
        native_grid, source_values, source_masks = band_arrays(source_pin.local(directory), mask_pin.local(directory), group)
        for band, raw, valid in zip(group["bands"], source_values, source_masks, strict=True):
            key = band.lower().replace("_", "-")
            require(key not in bands, "GEE_NATIVE_QC_DUPLICATE_BAND")
            standard_pin = Pin.model_validate(standard_assets[f"{role}-{key}"])
            with (rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"),
                  rasterio.open(standard_pin.local(directory)) as dataset):
                require(dataset.crs == native_grid["crs"] and dataset.count == 1 and dataset.shape == raw.shape
                        and dataset.transform == native_grid["transform"], "GEE_NATIVE_QC_STANDARD_GRID_MISMATCH")
                grid = grid_for(dataset)
                values = dataset.read(1, masked=True)
                require(np.array_equal(~np.ma.getmaskarray(values), valid)
                        and np.array_equal(values.data[valid], raw[valid])
                        and np.isfinite(raw[valid]).all(), "GEE_NATIVE_QC_STANDARD_PIXELS_MISMATCH")
            bands[key] = (values, {
                "grid": grid, "valid_pixels": int(valid.sum()), "total_pixels": int(valid.size),
                "source_sha256": source_pin.sha256, "source_mask_sha256": mask_pin.sha256,
                "standard_sha256": standard_pin.sha256,
            })
    return bands, metadata.get("properties", {}), metadata_pin.sha256


def aligned(bands, names):
    grids = [bands[name][1]["grid"] for name in names]
    require(all(grid == grids[0] for grid in grids[1:]), "GEE_NATIVE_QC_PAIR_GRID_MISMATCH")
    values = [bands[name][0] for name in names]
    return values, np.logical_and.reduce([~np.ma.getmaskarray(row) for row in values])


def check_domain(values, lower, upper, *, integer=False):
    require((not integer or values.dtype.kind in "iu") and (values >= lower).all() and (values <= upper).all(),
            "GEE_NATIVE_QC_BAND_DOMAIN_INVALID")


def check_temperature(bands, properties):
    require(properties.get("PROCESSING_LEVEL") == "L2SP", "GEE_LANDSAT_ST_L2SP_REQUIRED")
    (temp, uncertainty, qa_pixel, qa_radsat), source_valid = aligned(
        bands, ("st-b10", "st-qa", "qa-pixel", "qa-radsat"),
    )
    for array in (temp, qa_pixel, qa_radsat):
        check_domain(array.compressed(), 0, 65535, integer=True)
    check_domain(uncertainty.compressed(), 0, 32767, integer=True)
    pixel_flags = {name: (qa_pixel.data & (1 << bit)) != 0 for name, bit in QA_PIXEL_BITS.items()}
    pixel_rejected = np.logical_or.reduce(list(pixel_flags.values()))
    terrain_occluded = (qa_radsat.data & (1 << 11)) != 0
    accepted = source_valid & (temp.data > 0) & ~pixel_rejected & ~terrain_occluded
    kelvin = temp.data[accepted].astype("float64") * 0.00341802 + 149
    return {
        "status": "PASS" if accepted.any() else "BLOCKED_NO_CLEAR_TEMPERATURE",
        "processing_level": properties["PROCESSING_LEVEL"],
        "landsat_product_id": properties.get("LANDSAT_PRODUCT_ID"),
        "source_common_valid_pixels": int(source_valid.sum()),
        "qa_rejected_pixels": int((source_valid & (pixel_rejected | terrain_occluded)).sum()),
        "qa_flags_on_source_valid_pixels_overlap_possible": {
            name: int((source_valid & mask).sum()) for name, mask in
            (pixel_flags | {"terrain_occlusion": terrain_occluded}).items()
        },
        "temperature_scale": 0.00341802,
        "temperature_offset_kelvin": 149,
        "uncertainty_scale_kelvin": 0.01,
        "temperature": statistics(kelvin - 273.15, "°C"),
        "uncertainty": statistics(uncertainty.data[accepted].astype("float64") * 0.01, "K"),
    }


def check_radar(bands, properties):
    orbit = properties.get("relativeOrbitNumber_start")
    orbit_pass = properties.get("orbitProperties_pass")
    require(properties.get("instrumentMode") == "IW"
            and set(properties.get("transmitterReceiverPolarisation", ())) == {"VV", "VH"}
            and orbit_pass in {"ASCENDING", "DESCENDING"} and isinstance(orbit, int) and 1 <= orbit <= 175
            and properties.get("resolution_meters") == 10, "GEE_GRD_IW_DUAL_POLARIZATION_ORBIT_REQUIRED")
    (vv, vh), valid = aligned(bands, ("vv", "vh"))
    angle = bands["angle"][0].compressed()
    check_domain(angle, 0, 90)
    require(angle.size > 0 and valid.any(), "GEE_GRD_NO_USABLE_BACKSCATTER_OR_ANGLE")
    vv_db, vh_db = (band.data[valid].astype("float64") for band in (vv, vh))
    vv_power, vh_power = (np.power(10.0, values / 10.0) for values in (vv_db, vh_db))
    require(all(np.isfinite(values).all() and (values > 0).all() for values in (vv_power, vh_power)),
            "GEE_GRD_POWER_DOMAIN_INVALID")
    return {
        "status": "PASS", "mode": "IW", "pass": orbit_pass, "relative_orbit": orbit,
        "vv_db": statistics(vv_db, "dB"), "vh_db": statistics(vh_db, "dB"),
        "vv_sigma0_linear": statistics(vv_power, "1"), "vh_sigma0_linear": statistics(vh_power, "1"),
        "incidence_angle_native_grid": statistics(angle, "degrees"), "insar_phase_available": False,
    }


def check_elevation(source, bands):
    elevation_band, datum, kind = TERRAIN[source]
    values = bands[elevation_band][0].compressed()
    require(values.size > 0, "GEE_DEM_NO_VALID_ELEVATION")
    report = {
        "status": "PASS", "source_vertical_datum": datum, "elevation_kind": kind,
        "source_vertical_datum_basis": "PROVIDER_PRODUCT_SPECIFICATION",
        "elevation": statistics(values, "m"),
    }
    if source == "gee-glo30":
        hem = bands["hem"][0].compressed()
        require(hem.size > 0 and (hem >= 0).all(), "GEE_DEM_HEIGHT_ERROR_INVALID")
        report["provider_height_error"] = statistics(hem, "m")
        for name, allowed in (("edm", range(14)), ("flm", (*range(10), 100, 101)), ("wbm", range(4))):
            values = bands[name][0].compressed()
            require(values.size and values.dtype.kind in "iu" and np.isin(values, list(allowed)).all(),
                    "GEE_DEM_MASK_CLASS_INVALID")
            classes, counts = np.unique(values, return_counts=True)
            report[f"{name}_code_counts"] = {str(code): int(count) for code, count in zip(classes, counts, strict=True)}
    return report


def check_surface_water(bands):
    report = {"status": "PASS", "reference_period": [1984, 2021], "scope": "LONG_TERM_SURFACE_WATER_CONTEXT"}
    for name, maximum, unit in (
        ("occurrence", 100, "%"), ("recurrence", 100, "%"), ("seasonality", 12, "months"),
        ("transition", 10, "category"), ("max-extent", 1, "category"),
    ):
        values = bands[name][0].compressed()
        require(values.size > 0, "GEE_JRC_NO_VALID_WATER_CONTEXT")
        check_domain(values, 0, maximum, integer=True)
        report[name] = (
            statistics(values, unit) if unit != "category" else
            {str(code): int(count) for code, count in zip(*np.unique(values, return_counts=True), strict=True)}
        )
    return report


def utc_time(value):
    parsed = datetime.fromisoformat(value)
    require(parsed.utcoffset() is not None, "GEE_NATIVE_QC_TIME_ZONE_REQUIRED")
    return parsed.astimezone(timezone.utc)


def check_daily(collection, plan_id, source, scene, receipt, properties, bands):
    report = measure(collection, plan_id)
    acquired = utc_time(scene["acquired"])
    require(acquired.time() == time.min, "GEE_DAILY_SAMPLE_MIDNIGHT_UTC_REQUIRED")
    timestamp = acquired.strftime("%Y%m%d")
    require(scene["id"].endswith(timestamp), "GEE_DAILY_SAMPLE_DATE_MISMATCH")
    if source == "gee-cmip6-ssp245":
        require(properties.get("scenario") == "ssp245" and properties.get("model") == "MIROC6"
                and properties.get("version") is not None, "GEE_DAILY_SAMPLE_PROJECTION_METADATA_REQUIRED")
        (low, mean, high), valid = aligned(bands, ("tasmin", "tas", "tasmax"))
        require(valid.any() and (low.data[valid] <= mean.data[valid]).all()
                and (mean.data[valid] <= high.data[valid]).all(), "GEE_DAILY_SAMPLE_TEMPERATURE_ORDER_INVALID")
        require((bands["pr"][0].compressed() >= 0).all(), "GEE_DAILY_SAMPLE_PRECIPITATION_DOMAIN_INVALID")
        report.update({"provider_model_version": properties["version"], "ensemble_size": 1})
    else:
        name = "precipitation" if source == "gee-chirps" else "total-precipitation-sum"
        negative = int((bands[name][0].compressed() < 0).sum())
        require(not negative, "GEE_DAILY_SAMPLE_NEGATIVE_PRECIPITATION_REVIEW_REQUIRED")
        report["retained_sample_lag_days"] = (utc_time(receipt["checked_at"]) - acquired).days
        report["lag_definition"] = "ACQUISITION_TO_LOCAL_RECEIPT_NOT_PROVIDER_PUBLICATION_LATENCY"
    return report | {"status": "PASS", "temporal_sample_count": 1, "time_basis": "UTC_PROVIDER_DAILY_TIMESTEP"}


def audit(collection, plan_id):
    directory, plan = collection.load(plan_id)
    receipt = collection.status(plan_id)
    source = plan["source"]["id"]
    require(source in {LANDSAT_ST, SENTINEL_GRD, WATER, *TERRAIN, *BANDS}, "GEE_NATIVE_QC_PRODUCT_NOT_SUPPORTED")
    require(plan["region"] == "banten" and plan["scope"] == "BOUNDED_CANDIDATE_SAMPLE" and plan["selected"]
            and receipt.get("status") in {"STAGING_VALIDATED", "REGISTERED_PRIVATE"}
            and receipt.get("region") == plan["region"] and receipt.get("plan_id") == plan_id
            and receipt.get("source") == plan["source"] and receipt.get("boundary_sha256") == plan["boundary_sha256"]
            and receipt.get("qc", {}).get("status") == "PASS"
            and receipt["qc"].get("source_masks_verified") is True, "GEE_NATIVE_QC_HELD_SAMPLE_REQUIRED")
    samples = []
    for index, scene in enumerate(plan["selected"], 1):
        require(scene["id"] == PROFILES[source].asset or scene["id"].startswith(PROFILES[source].asset + "/"),
                "GEE_NATIVE_QC_PROVIDER_PRODUCT_MISMATCH")
        bands, props, metadata_sha = load_scene(directory, scene, receipt, index)
        if source == LANDSAT_ST:
            result = check_temperature(bands, props)
        elif source == SENTINEL_GRD:
            result = check_radar(bands, props)
        elif source in TERRAIN:
            result = check_elevation(source, bands)
        elif source == WATER:
            result = check_surface_water(bands)
        else:
            result = check_daily(collection, plan_id, source, scene, receipt, props, bands)
        samples.append({
            "asset_id": scene["id"], "provider_acquisition_stamp": scene["acquired"],
            "provider_updated_at": scene["updated_at"], "provider_metadata_sha256": metadata_sha,
            "bands": {key: row[1] for key, row in bands.items()}, "results": result,
        })
    report = {
        "source": source, "source_reference": PROFILES[source].docs, "plan_id": plan_id,
        "native_window_bbox_wgs84": plan["source"]["sample_bbox"], "boundary_sha256": plan["boundary_sha256"],
        "local_intake_status": receipt["status"], "independent_validation": None, "samples": samples,
    }
    if source == SENTINEL_GRD and len(samples) == 2:
        first, second = samples
        report["pair_comparability"] = {
            "same_pass_and_relative_orbit": all(first["results"][key] == second["results"][key]
                                                for key in ("pass", "relative_orbit")),
            "exact_backscatter_grid_match": first["bands"]["vv"]["grid"] == second["bands"]["vv"]["grid"],
            "pixel_change_executed": False,
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("plan_ids", nargs="+")
    args = parser.parse_args()
    collection = Collection(args.root, args.workspace)
    rows = [audit(collection, plan_id) for plan_id in args.plan_ids]
    checkpoint(args.output, encode({"schema": "sdss-gee-native-product-qc/1", "region": "banten",
                                    "scope": "BOUNDED_EXISTING_NATIVE_WINDOWS", "evidence_level": "VERIFIED_REAL",
                                    "products": rows}))
    print(json.dumps({"products": len(rows), "scenes": sum(len(row["samples"]) for row in rows)}))


if __name__ == "__main__":
    main()
