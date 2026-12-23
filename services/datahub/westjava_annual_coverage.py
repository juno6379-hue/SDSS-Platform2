"""Audit annual optical coverage of the pinned West Java province boundary."""

import argparse
import csv
import json
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.vrt import WarpedVRT
from shapely.geometry import mapping

from services.datahub.westjava_inventory import geographic_inputs
from services.datahub.westjava_native import ASSETS, ROOT
from services.datahub.westjava_optical_gaps import collection_sources
from services.lcluc.annual import load_json, store_json
from services.lcluc.annual_inputs import Pin
from services.lcluc.annual_rasters import equal_area_grid, raster_profile
from services.lcluc.classifiers import CLEAR_SCL
from services.lcluc.province_esri import SNAPSHOT_SHA256, YEARS, digest, utc
from services.lcluc.regional_mosaic import CLOUD_MASK, LANDSAT_RADSAT_MASK

LABELS = ("경계 밖", "물리 공백", "품질 부적격", "유효 피복")
COLORS = ((232, 240, 247), (180, 43, 59), (237, 166, 65), (28, 124, 100))
OUTPUT = Path("artifacts/lcluc/west-java-annual-coverage")


def write_report(output):
    rows = []
    for year in YEARS:
        for sensor in ASSETS:
            folder = output / f"{year}-{sensor}"
            row = load_json(folder / "row.json")
            if not row or (row["year"], row["sensor"], row["boundary_sha256"]) != (
                year,
                sensor,
                SNAPSHOT_SHA256,
            ):
                raise ValueError(f"ANNUAL_COVERAGE_ROW_MISMATCH:{folder.name}")
            if digest(folder / "coverage.tif") != row["coverage_tif_sha256"]:
                raise ValueError(f"ANNUAL_COVERAGE_RASTER_SHA_MISMATCH:{folder.name}")
            with Image.open(folder / "coverage.png") as preview:
                preview.verify()
            rows.append(row)
    if len({(row["analysis_grid_m"], row["grid_aoi_km2"]) for row in rows}) != 1:
        raise ValueError("ANNUAL_COVERAGE_REPORT_INCOMPLETE")
    cols = [
        "year",
        "sensor",
        "approved_scenes",
        "additional_archived_sources",
        "grid_aoi_km2",
        "physical_pct",
        "eligible_pct",
        "physical_gap_km2",
        "qa_only_gap_km2",
        "gap_after_qa_km2",
        "eligible_km2",
        "analysis_grid_m",
        "checked_at",
    ]
    with (output / "west-java-coverage.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    values = {f"{row['year']}-{row['sensor']}": row for row in rows}
    year_options = "".join(f"<option>{year}</option>" for year in reversed(YEARS))
    table = "".join(
        f"<tr><th scope=row>{r['year']}</th><td>{r['sensor']}</td><td>{r['physical_pct']:.2f}%</td>"
        f"<td><b>{r['eligible_pct']:.2f}%</b></td><td>{r['physical_gap_km2']:,.2f}</td>"
        f"<td>{r['qa_only_gap_km2']:,.2f}</td><td>{r['gap_after_qa_km2']:,.2f}</td></tr>"
        for r in rows
    )
    legend = "".join(
        f'<span><i style="background:rgb{color}"></i>{label}</span>'
        for label, color in zip(LABELS[1:], COLORS[1:], strict=True)
    )
    html = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>서자바 연차 위성영상 유효 피복</title><style>
body{{margin:0;background:#eef4f8;color:#132b42;font:16px system-ui,sans-serif}}
main{{max-width:1200px;margin:auto;padding:24px}} h1{{font-size:clamp(24px,4vw,38px);margin-bottom:8px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));gap:14px}}
article,section{{background:white;border:1px solid #d5e1ed;border-radius:12px;padding:16px}}
article h2{{margin-top:0}} img{{width:100%;display:block;border-radius:6px}}
.legend{{display:flex;flex-wrap:wrap;gap:14px;margin:16px 0}} .legend i{{display:inline-block;width:16px;height:16px;border-radius:3px;vertical-align:-2px;margin-right:6px}}
button,select{{font:inherit;padding:6px}} section{{margin-top:16px;overflow:auto}}
table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}} th,td{{padding:9px;text-align:right;white-space:nowrap;border-bottom:1px solid #e1e9ef}} thead{{background:#e9f2f7}} a{{color:#075988}}
</style><main><h1>서자바 연차 위성영상 유효 피복</h1>
<p>One Map 서자바 경계 · EPSG:6933 {rows[0]["analysis_grid_m"]}m · 분모 {rows[0]["grid_aoi_km2"]:,.2f}㎢</p>
<label for="year">연도 </label><select id="year">{year_options}</select><div class="legend">{legend}</div>
<div class="grid" id="maps"></div>
<section><h2>연도별 피복과 공백</h2><p>공백 면적 단위 ㎢ · QA 공백은 관측이 있으나 적격 관측이 없는 구역입니다.</p>
<table><thead><tr><th>연도</th><th>센서</th><th>물리 피복</th><th>유효 피복</th><th>물리 공백</th><th>QA 공백</th><th>전체 유효 공백</th></tr></thead><tbody>{table}</tbody></table>
<p><a href="west-java-coverage.csv">CSV 내려받기</a></p></section>
<p>저장된 동년 장면 중 하나라도 같은 위치에서 여섯 밴드와 QA 조건을 충족하면 유효로 집계합니다. 연차별 조사 대상 장면의 촬영 시기와 수량은 다를 수 있습니다.</p></main>
<script>const rows={json.dumps(values, ensure_ascii=False)};
const year=document.getElementById('year');
function render(){{document.getElementById('maps').innerHTML=['sentinel-2','landsat'].map(sensor=>{{
const key=year.value+'-'+sensor; const r=rows[key];
return '<article><h2>'+(sensor==='landsat'?'Landsat':'Sentinel-2')+'</h2><p>유효 '+r.eligible_pct.toFixed(2)+'% · 공백 '+r.gap_after_qa_km2.toFixed(2)+'㎢</p><img alt="'+year.value+'년 '+sensor+' 유효 피복 지도" src="'+key+'/coverage.png"><p><a href="'+key+'/coverage.tif">공간 GeoTIFF</a></p></article>';
}}).join('');}}year.addEventListener('change',render);render();</script></html>"""
    (output / "index.html").write_text(html, encoding="utf-8")
    store_json(
        output / "summary.json", {"schema_version": "westjava-optical-coverage/1", "rows": rows}
    )


def native_sources(root, sensor, year):
    batch_path = root / ROOT / sensor / str(year) / "batch-complete.json"
    batch = load_json(batch_path)
    if (batch["schema_version"], batch["region"], batch["sensor"], batch["year"]) != (
        "westjava-native-batch/1",
        "west_java",
        sensor,
        year,
    ):
        raise ValueError("WEST_JAVA_BATCH_SCOPE_MISMATCH")
    names = ASSETS[sensor]
    images = []
    scenes = set()
    for entry in batch["scenes"]:
        scene = load_json(Pin.model_validate(entry).local(root))
        if (scene["sensor"], scene["year"], set(scene["assets"])) != (sensor, year, set(names)):
            raise ValueError("WEST_JAVA_SCENE_ASSET_MISMATCH")
        if scene["scene_id"].lower() in scenes:
            raise ValueError("WEST_JAVA_DUPLICATE_SCENE")
        scenes.add(scene["scene_id"].lower())
        paths = []
        for name in names:
            asset = scene["assets"][name]
            fields = {key: asset[key] for key in ("path", "bytes", "sha256")}
            pin = Pin.model_validate(fields)
            path = pin.source_path(root)
            if path.stat().st_size != pin.bytes:
                raise ValueError("WEST_JAVA_SOURCE_SIZE_MISMATCH")
            paths.append(path)
        images.append((paths[:7], paths[7] if sensor == "landsat" else None))
    return images, scenes, digest(batch_path)


def band_on_grid(path, grid, nodata):
    # Stored QA overviews can aggregate values. Read only native source pixels for each grid centre.
    with rasterio.open(path, OVERVIEW_LEVEL="NONE") as dataset:
        if dataset.count != 1 or not dataset.crs or dataset.overviews(1):
            raise ValueError(f"NATIVE_RASTER_CONTRACT_MISMATCH:{path.name}")
        with WarpedVRT(
            dataset, **grid, src_nodata=nodata, nodata=nodata, resampling=Resampling.nearest
        ) as vrt:
            return vrt.read(1)


def masks(sensor, grid, inside, sources):
    physical, eligible = np.zeros_like(inside), np.zeros_like(inside)
    for paths, saturation in sources:
        qa = band_on_grid(paths[-1], grid, 0 if sensor == "sentinel-2" else 1)
        if sensor == "sentinel-2":
            present = inside & (qa != 0)
            clear = np.isin(qa, CLEAR_SCL)
        else:
            present = inside & ((qa & 1) == 0)
            clear = ((qa & CLOUD_MASK) == 0) if saturation else np.zeros_like(inside)
            if saturation:
                # The QA_PIXEL fill bit and six-band support govern the footprint.
                clear &= (band_on_grid(saturation, grid, 0) & LANDSAT_RADSAT_MASK) == 0
        if not present.any():
            continue
        for path in paths[:6]:
            present &= band_on_grid(path, grid, 0) > 0
        physical |= present
        eligible |= present & clear
    out = np.zeros(inside.shape, dtype="uint8")
    out[inside], out[physical], out[eligible] = 1, 2, 3
    return out


def render(path, values):
    palette = [item for triplet in COLORS for item in triplet]
    scene = Image.fromarray(values, mode="P")
    scene.putpalette(palette + [0] * (768 - len(palette)))
    scene.thumbnail((1050, 800), Image.Resampling.NEAREST)
    scene.save(path, optimize=True)


def run(root, legacy, output, sensor, years, resolution):
    regions, _ = geographic_inputs(root)
    aoi = regions["west_java"]
    grid = equal_area_grid(aoi, resolution)
    inside = geometry_mask(
        [mapping(aoi)], (grid["height"], grid["width"]), grid["transform"], invert=True
    )
    held, _, _, _ = collection_sources(root, legacy, aoi)
    rows = []
    for year in years:
        fresh, scene_ids, batch_sha = native_sources(root, sensor, year)
        supplemental = held[sensor, year]
        data = masks(sensor, grid, inside, fresh + supplemental)
        out = output / f"{year}-{sensor}"
        out.mkdir(parents=True, exist_ok=True)
        with rasterio.open(
            out / "coverage.tif", "w", **raster_profile(grid, 1, "uint8", 0)
        ) as raster:
            raster.write(data, 1)
            raster.write_colormap(
                1, {code: (*color, 0 if code == 0 else 255) for code, color in enumerate(COLORS)}
            )
        render(out / "coverage.png", data)
        outside, gap, qa, valid = map(int, np.bincount(data.ravel(), minlength=4))
        total = data.size - outside
        area = resolution**2 / 1e6
        row = {
            "year": year,
            "sensor": sensor,
            "analysis_grid_m": resolution,
            "approved_scenes": len(scene_ids),
            "additional_archived_sources": len(supplemental),
            "batch_sha256": batch_sha,
            "boundary_sha256": SNAPSHOT_SHA256,
            "geometric_aoi_km2": aoi.area / 1e6,
            "grid_aoi_km2": total * area,
            "physical_km2": (valid + qa) * area,
            "physical_pct": (valid + qa) / total * 100,
            "eligible_km2": valid * area,
            "eligible_pct": valid / total * 100,
            "gap_after_qa_km2": (gap + qa) * area,
            "physical_gap_km2": gap * area,
            "qa_only_gap_km2": qa * area,
            "grid_counts": {
                "outside": outside,
                "physical_gap": gap,
                "qa_gap": qa,
                "eligible": valid,
            },
            "coverage_tif_sha256": digest(out / "coverage.tif"),
            "checked_at": utc(),
        }
        store_json(out / "row.json", row)
        rows.append(row)
        print(
            f"{sensor} {year} physical={row['physical_pct']:.4f}% eligible={row['eligible_pct']:.4f}%",
            flush=True,
        )
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy", type=Path)
    parser.add_argument("--sensor", choices=tuple(ASSETS))
    parser.add_argument("--year", type=int, choices=YEARS, action="append")
    parser.add_argument("--resolution", type=int, choices=(50, 100), default=100)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args()
    if args.report_only:
        write_report(args.output.resolve())
        return
    if not args.legacy or not args.sensor:
        parser.error("--legacy and --sensor are required for the raster audit")
    with rasterio.Env(GDAL_CACHEMAX=192 * 1024 * 1024):
        run(
            Path.cwd().resolve(),
            args.legacy.resolve(),
            args.output.resolve(),
            args.sensor,
            args.year or YEARS,
            args.resolution,
        )


if __name__ == "__main__":
    main()
