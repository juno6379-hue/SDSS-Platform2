"""Serve the pinned West Java Esri statistics and report assets."""

import json
from typing import Annotated, Literal

from fastapi import HTTPException, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .lcluc_boundaries import SNAPSHOT_SHA256
from .lcluc_province_optical import read_json
from .results import check_local

PREFIX = "/api/lcluc/west-java-province"
Year = Annotated[int, Path(ge=2020, le=2025)]
ReportID = Annotated[str, Path(pattern=r"^[0-9a-f]{64}$")]


class YearPair(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_year: int = Field(ge=2020, le=2025, strict=True)
    to_year: int = Field(ge=2020, le=2025, strict=True)


def checked_audit(store):
    from services.lcluc.province_esri import YEARS
    from services.lcluc.province_esri_preview import OUTPUT as DISPLAY
    from services.lcluc.westjava_esri_statistics import AUDIT, REGION

    try:
        audit = read_json(store, AUDIT)
        map_index = read_json(store, DISPLAY / REGION / "index.json")
        if (
            audit["schema_version"] != "sdss-province-esri-statistics/1"
            or audit["region"] != REGION
            or audit["boundary_sha256"] != SNAPSHOT_SHA256
            or map_index["boundary_sha256"] != SNAPSHOT_SHA256
            or map_index["region"] != REGION
            or [row["year"] for row in audit["annual_area"]] != list(YEARS)
            or any(
                [{key: tile[key] for key in ("tile", "uri", "sha256")} for tile in row["sources"]]
                != map_index["years"][str(row["year"])]["sources"]
                for row in audit["annual_area"]
            )
        ):
            raise ValueError("West Java map and analysis source pins differ")
        return audit
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise HTTPException(409, detail="WEST_JAVA_STATISTICS_UNAVAILABLE") from error


def select_pair(store, start, end):
    if not 2020 <= start < end <= 2025:
        raise HTTPException(422, detail="WEST_JAVA_YEAR_PAIR_INVALID")
    audit = checked_audit(store)
    pair = next(
        (row for row in audit["pairs"] if (row["from_year"], row["to_year"]) == (start, end)),
        None,
    )
    if pair is None:
        raise HTTPException(409, detail="WEST_JAVA_STATISTICS_UNAVAILABLE")
    base = {key: value for key, value in audit.items() if key != "pairs"}
    return base, pair


def comparison(store, start, end):
    base, pair = select_pair(store, start, end)
    spatial = {**pair["spatial"], "preview": f"{PREFIX}/change-preview/{start}/{end}"}
    return {
        **base,
        **pair,
        "spatial": spatial,
        "annual": [row for row in base["annual_area"] if row["year"] in (start, end)],
    }


def optical_collection(store):
    from services.lcluc.province_esri import YEARS
    from services.lcluc.westjava_esri_statistics import OPTICAL

    try:
        audit = read_json(store, OPTICAL)
        rows = audit["rows"]
        sensors = {"sentinel-2", "landsat"}
        if (
            audit["schema_version"] != "westjava-optical-coverage/1"
            or len(rows) != len(YEARS) * len(sensors)
            or {(row["sensor"], row["year"]) for row in rows}
            != {(sensor, year) for sensor in sensors for year in YEARS}
            or any(row["boundary_sha256"] != SNAPSHOT_SHA256 for row in rows)
        ):
            raise ValueError("West Java optical evidence is incomplete")
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    by_sensor = {sensor: [row for row in rows if row["sensor"] == sensor] for sensor in sensors}
    return {
        "sentinel_scenes": sum(row["approved_scenes"] for row in by_sensor["sentinel-2"]),
        "landsat_scenes": sum(row["approved_scenes"] for row in by_sensor["landsat"]),
        "optical_qa": {
            sensor: [
                {
                    "year": row["year"],
                    "six_band_present_pct": row["physical_pct"],
                    "eligible_pct": row["eligible_pct"],
                }
                for row in subset
            ]
            for sensor, subset in by_sensor.items()
        },
    }


def mount_westjava_statistics(app, store, pinned_bytes):
    @app.get(f"{PREFIX}/comparison")
    def compare(request: Request, from_year: int, to_year: int):
        check_local(request)
        return comparison(store, from_year, to_year)

    @app.post(f"{PREFIX}/analysis")
    def analyze(request: Request, pair: YearPair):
        check_local(request)
        return comparison(store, pair.from_year, pair.to_year)

    @app.get(f"{PREFIX}/collection")
    def collection(request: Request):
        check_local(request)
        return {
            "esri_years": [
                {key: row[key] for key in ("year", "sources", "thematic_valid_pct")}
                for row in checked_audit(store)["annual_area"]
            ],
            **optical_collection(store),
        }

    @app.get(f"{PREFIX}/change-preview/{{start}}/{{end}}")
    def change_preview(request: Request, start: Year, end: Year):
        check_local(request)
        _, pair = select_pair(store, start, end)
        return Response(pinned_bytes(store, pair["spatial"]["preview"]), media_type="image/png")

    @app.post(f"{PREFIX}/reports", status_code=201)
    def publish(request: Request, pair: YearPair):
        check_local(request)
        from services.lcluc.banten_reports import store_report
        from services.lcluc.westjava_esri_statistics import REPORTS

        result = comparison(store, pair.from_year, pair.to_year)
        key = store_report(store.root, result, REPORTS)
        return {
            "id": key,
            "assets": {kind: f"{PREFIX}/reports/{key}/{kind}" for kind in ("html", "json", "csv")},
        }

    @app.get(f"{PREFIX}/reports/{{key}}/{{kind}}")
    def report(request: Request, key: ReportID, kind: Literal["html", "json", "csv"]):
        check_local(request)
        from services.lcluc.banten_reports import load_report, matrix_csv, report_html
        from services.lcluc.westjava_esri_statistics import REPORTS

        try:
            raw = load_report(store.root, key, REPORTS)
        except FileNotFoundError as error:
            raise HTTPException(404, detail="WEST_JAVA_REPORT_NOT_FOUND") from error
        except ValueError as error:
            raise HTTPException(409, detail="WEST_JAVA_REPORT_INTEGRITY_MISMATCH") from error
        if kind == "html":
            return Response(report_html(json.loads(raw)), media_type="text/html")
        headers = {"Content-Disposition": f'attachment; filename="west-java-{key[:12]}.{kind}"'}
        if kind == "csv":
            return Response(matrix_csv(json.loads(raw)), media_type="text/csv", headers=headers)
        return Response(raw, media_type="application/json", headers=headers)
