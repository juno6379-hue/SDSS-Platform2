"""Find Banten Earth Engine observations with valid sample pixels before intake."""

import argparse
import json
from pathlib import Path

from shapely import force_2d
from shapely.geometry import box, mapping

from services.datahub.collection_pipeline import checkpoint, encode, utcnow
from services.datahub.earth_engine_banten import SDK_LOCK, session
from services.datahub.earth_engine_profiles import PROFILES
from services.lcluc.banten_mapbiomas_pilot import BOUNDS
from services.lcluc.province_optical_plan import SNAPSHOT_SHA256, boundary

SCANS = {
    "gee-modis-lst": ("2024-08-01", "2024-09-16", 46, 1000, ("LST_Day_1km", "LST_Night_1km")),
    "gee-s5p-no2": ("2024-08-01", "2024-09-16", 46, 1100, ("tropospheric_NO2_column_number_density",)),
    "gee-modis-burned-area": ("2019-01-01", "2026-01-01", 84, 500, ("BurnDate", "Uncertainty")),
}


def find(ee, key, region):
    start, end, limit, scale, bands = SCANS[key]
    fire = key == "gee-modis-burned-area"
    area = ee.Geometry(mapping(force_2d(region).simplify(0.002)) if fire else mapping(box(*BOUNDS)), None, False)
    profile = PROFILES[key]
    # ImageCollection.filterDate uses observation start and an exclusive end date.
    source = ee.ImageCollection(profile.asset).filterBounds(area).filterDate(start, end).sort("system:time_start")
    bounded = source.toList(limit)
    def observation(entry):
        image = ee.Image(entry)
        valid = image.select(list(bands)).mask().reduce(ee.Reducer.min()).gt(0).rename("joint")
        if fire:
            valid = valid.And(image.select("BurnDate").gt(0))
        count = valid.selfMask().reduceRegion(
            reducer=ee.Reducer.count(), geometry=area, scale=scale, maxPixels=10_000_000,
        ).get("joint")
        return ee.Feature(None, {"id": image.id(), "valid": count,
                                "date": ee.Date(image.get("system:time_start")).format("YYYY-MM-dd")})

    table = ee.FeatureCollection(bounded.map(observation)).filter(ee.Filter.gt("valid", 0)).sort("valid", False)
    options = [row["properties"] for row in table.limit(5).getInfo()["features"]]
    if not fire:
        for option in options:
            option["bbox"] = list(BOUNDS)
        return options

    for option in options:
        image = ee.Image(profile.asset + "/" + option["id"])
        valid = image.select("BurnDate").gt(0).And(image.select("Uncertainty").mask().gt(0)).rename("burn").toInt()
        sample = valid.selfMask().stratifiedSample(
            numPoints=30, classBand="burn", scale=500, region=area, seed=17,
            geometries=True, dropNulls=True,
        ).getInfo()["features"]
        for point in sample:
            x, y = point["geometry"]["coordinates"]
            bbox = [x - 0.008, y - 0.008, x + 0.008, y + 0.008]
            if region.covers(box(*bbox)):
                option["bbox"] = bbox
                break
    return [option for option in options if "bbox" in option]


def intake(root, source, evidence):
    from services.datahub.banten_gee_priority_optical import seal_plan
    from services.datahub.collection_pipeline import Collection, pin
    from services.datahub.collection_sources import CollectionBlocked
    from services.datahub.earth_engine_collector import metadata, native_windows

    evidence = evidence.resolve()
    record = json.loads(evidence.read_bytes())
    geo = boundary(root, province="banten")
    profile = PROFILES[source]
    if (record["source"] != source or record["boundary_sha256"] != SNAPSHOT_SHA256
            or not record["candidates"]):
        raise CollectionBlocked("BANTEN_GEE_VALID_OBSERVATION_REQUIRED")
    candidate = record["candidates"][0]
    if candidate["valid"] <= 0 or not geo.covers(box(*candidate["bbox"])):
        raise CollectionBlocked("BANTEN_GEE_VALID_OBSERVATION_OUTSIDE_SCOPE")
    name = profile.asset + "/" + candidate["id"]
    with session() as (_, project, _, authorized):
        asset, _ = metadata(authorized, project, name, profile.asset)
        if asset["startTime"][:10] != candidate["date"]:
            raise CollectionBlocked("BANTEN_GEE_VALID_OBSERVATION_DATE_MISMATCH")
        groups = native_windows(asset, profile, candidate["bbox"])
    collector = Collection(root)
    scope = {"scope": "EARTH_ENGINE_BANTEN_VALID_OBSERVATION", "sample_bbox": candidate["bbox"],
             "profile": profile.summary(), "discovery_sha256": pin(evidence, root)["sha256"],
             "provider_version": asset.get("updateTime")}
    selected = [{"id": name, "acquired": asset["startTime"], "updated_at": asset.get("updateTime"),
                 "window_groups": groups, "observed_valid_preflight": candidate["valid"]}]
    plan_id = seal_plan(collector, source, geo, scope, selected, candidate["date"], candidate["date"])
    print(json.dumps({"source": source, "plan_id": plan_id, "date": candidate["date"]}), flush=True)
    result = collector.run(plan_id, approval="operator-banten-gee-valid-observation", max_bytes=8 * 1024**2)
    print(json.dumps({key: result.get(key) for key in ("status", "blockers", "plan_id", "transferred_bytes", "qc")}),
          flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=SCANS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--intake", action="store_true", help="Use the verified candidate already saved at output")
    args = parser.parse_args()
    if args.intake:
        intake(Path.cwd(), args.source, args.output)
        return
    region = boundary(Path.cwd(), province="banten")
    with SDK_LOCK, session() as (ee, project, credentials, _):
        ee.Initialize(credentials=credentials, project=project)
        results = find(ee, args.source, region)
    report = {"source": args.source, "boundary_sha256": SNAPSHOT_SHA256, "checked_at": utcnow(), "candidates": results}
    checkpoint(args.output, encode(report))
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
