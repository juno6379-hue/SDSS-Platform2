"""Unit-checked native pixels for one held observation or projection timestep."""

import argparse
import json
from pathlib import Path

from services.datahub.collection_pipeline import Collection, checkpoint, encode
from services.datahub.collection_sources import CollectionBlocked
from services.lcluc.annual_inputs import Pin

# The explicit daily collections avoid reinterpreting an hourly accumulator or mixing product versions.
BANDS = {
    "gee-chirps": {"precipitation": ("mm/day", 1.0, 0.0)},
    "gee-era5-daily": {
        "temperature-2m": ("°C", 1.0, -273.15),
        "total-precipitation-sum": ("mm/day", 1000.0, 0.0),
    },
    "gee-cmip6-ssp245": {
        "tas": ("°C", 1.0, -273.15), "tasmax": ("°C", 1.0, -273.15),
        "tasmin": ("°C", 1.0, -273.15), "pr": ("mm/day", 86400.0, 0.0),
    },
}


def measure(collection, plan_id):
    import numpy as np
    import rasterio

    directory, plan = collection.load(plan_id)
    result = collection.status(plan_id)
    source = plan["source"]["id"]
    if (source not in BANDS or len(plan["selected"]) != 1 or plan["region"] != "banten"
            or result.get("status") not in {"STAGING_VALIDATED", "REGISTERED_PRIVATE"}
            or result.get("source") != plan["source"] or result["qc"].get("status") != "PASS"
            or result["qc"].get("source_masks_verified") is not True):
        raise CollectionBlocked("GEE_DAILY_SAMPLE_SCOPE_OR_QC_REQUIRED")
    scene = plan["selected"][0]
    is_projection = source == "gee-cmip6-ssp245"
    if is_projection and not scene["id"].rsplit("/", 1)[-1].startswith("ssp245_MIROC6_"):
        raise CollectionBlocked("GEE_DAILY_SAMPLE_SCENARIO_NOT_MATCHED")
    summary = {}
    for band, (unit, scale, offset) in BANDS[source].items():
        selected = [pin for role, pin in result["standard_assets"].items()
                    if role.startswith("scene-01-") and role.endswith("-" + band)]
        if len(selected) != 1:
            raise CollectionBlocked("GEE_DAILY_SAMPLE_BAND_PIN_REQUIRED")
        pin = Pin.model_validate(selected[0])
        with rasterio.open(pin.local(directory)) as raster:
            source_values = raster.read(1, masked=True).compressed().astype("float64")
            if source_values.size == 0 or not np.isfinite(source_values).all() or raster.crs is None:
                raise CollectionBlocked("GEE_DAILY_SAMPLE_VALID_PIXELS_REQUIRED")
            values = source_values * scale + offset
            summary[band] = {
                "unit": unit, "conversion": {"scale": scale, "offset": offset},
                "minimum": float(values.min()), "maximum": float(values.max()),
                "mean_unweighted_native_pixels": float(values.mean()),
                "valid_pixels": int(values.size), "native_grid_crs": raster.crs.to_string(),
                "native_resolution_coordinate_units": list(raster.res), "sha256": pin.sha256,
            }
    return {
        "schema": "sdss-gee-native-climate-sample/1", "region": "banten", "source": source,
        "date_utc": scene["acquired"][:10], "time_kind": "PROJECTION" if is_projection else (
            "REANALYSIS" if source == "gee-era5-daily" else "OBSERVATION_ESTIMATE"),
        "scenario": "ssp245" if is_projection else None, "model": "MIROC6" if is_projection else None,
        "scope": "SINGLE_DAILY_NATIVE_WINDOW", "evidence_level": "VERIFIED_REAL",
        "independent_validation": None, "bands": summary,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("plan_ids", nargs="+")
    args = parser.parse_args()
    rows = [measure(Collection(args.root, args.workspace), plan_id) for plan_id in args.plan_ids]
    checkpoint(args.output, encode({"samples": rows}))
    print(json.dumps({"sources": [row["source"] for row in rows], "output_rows": len(rows)}))


if __name__ == "__main__":
    main()
