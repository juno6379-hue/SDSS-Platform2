"""Banten Earth Engine product profiles and proposed update policies."""

import json
import os
import re
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

BASE = "https://developers.google.com/earth-engine/datasets/catalog/"
PROVIDER = "https://earthengine.googleapis.com/v1/"
PUBLIC = "projects/earthengine-public/assets/"
CUSTOM = "gee-custom-asset"


@dataclass(frozen=True)
class Profile:
    label: str
    group: str
    collection: str
    kind: str
    cadence: str
    bands: tuple[str, ...]
    use: str
    units: str
    start: str
    end: str
    license: str
    filters: tuple[str, ...] = ()
    reference_year: int | None = None
    handoff: str | None = None

    @property
    def asset(self):
        return self.collection if self.collection.startswith("projects/") else PUBLIC + self.collection

    @property
    def docs(self):
        if self.collection.startswith("projects/"):
            return self.license if self.license.startswith("https://") else "https://developers.google.com/earth-engine/guides/manage_assets"
        return BASE + self.collection.replace("/", "_")

    def summary(self):
        return {
            "group": self.group, "cadence": self.cadence, "usage": self.use,
            "asset": self.asset, "asset_kind": self.kind, "bands": list(self.bands),
            "units": self.units, "suggested_start": self.start, "suggested_end": self.end,
            "reference_year": self.reference_year, "access": "PRIVATE",
            "dispatch": "OPERATOR_APPROVAL", "handoff": self.handoff,
            "license": self.license,
        }


COP = "Copernicus Sentinel Data Terms and Conditions"
MODIS = "NASA Earthdata unrestricted use with appropriate attribution"
USGS = "USGS Landsat public domain"
GEDI = "NASA GEDI public domain"
CC4 = "CC BY 4.0"
TERRAIN = "https://spacedata.copernicus.eu/collections/copernicus-digital-elevation-model"
DATE = ("2024-07-01", "2024-07-31")
HISTORY = ("2020-07-01", "2020-07-31")
STATIC = ("2024-01-01", "2024-12-31")
OPT = "광학영상"
LAND = "토지피복"
TEMP = "열적외선"
VEG = "식생"
RISK = "산불·재해"
WATER = "수자원"
AIR = "대기환경"
SOIL = "토양·산림"
CLIMATE = "기후·기상"

PROFILES = {
    "gee-sentinel-2-l2a": Profile(
        "Sentinel-2 L2A Harmonized", OPT, "COPERNICUS/S2_SR_HARMONIZED", "IMAGE_COLLECTION",
        "신규 장면 · 월별", ("B2", "B3", "B4", "B8", "B11", "B12", "SCL"),
        "표면반사도·식생·토지피복 분류 입력", "반사도 DN × 0.0001 · SCL 코드 · 원천 10/20m",
        *DATE, COP, handoff="earth-engine-sentinel-2-gaps",
    ),
    "gee-sentinel-2-cloud-score": Profile(
        "Cloud Score+ Sentinel-2", OPT, "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED", "IMAGE_COLLECTION",
        "신규 장면 · 월별", ("cs", "cs_cdf"), "구름 QA 보조 · 장면 ID로만 연결",
        "단위 없는 0~1 품질 점수", *DATE, CC4,
    ),
    "gee-sentinel-1-grd": Profile(
        "Sentinel-1 GRD IW VV/VH", "레이더", "COPERNICUS/S1_GRD", "IMAGE_COLLECTION", "신규 장면",
        ("VV", "VH", "angle"), "침수·습지·농경지 분석", "보정 후방산란 dB · 입사각 degree, 별도 원천 격자",
        *DATE, COP, ('properties.instrumentMode = "IW"',), handoff="earth-engine-sentinel-1-flood",
    ),
    "gee-modis-lst": Profile(
        "Terra MODIS 일별 LST", TEMP, "MODIS/061/MOD11A1", "IMAGE_COLLECTION", "일별 · 월별",
        ("LST_Day_1km", "QC_Day", "LST_Night_1km", "QC_Night"),
        "열환경 및 일교차", "LST DN × 0.02 K · 주야간 QC 비트", *DATE, MODIS,
    ),
    "gee-modis-vegetation": Profile(
        "MODIS NDVI/EVI", VEG, "MODIS/061/MOD13Q1", "IMAGE_COLLECTION", "16일 제품",
        ("NDVI", "EVI", "DetailedQA", "SummaryQA"), "식생 활력",
        "지수 DN × 0.0001 · QA 비트", *DATE, MODIS,
    ),
    "gee-modis-lai-fpar": Profile(
        "MODIS LAI/FPAR", VEG, "MODIS/061/MCD15A3H", "IMAGE_COLLECTION", "4일 제품",
        ("Lai", "Fpar", "FparLai_QC", "FparExtra_QC"), "식생 면적·생산성",
        "LAI DN × 0.1 · FPAR DN × 0.01 · QA 비트", *DATE, MODIS,
    ),
    "gee-dynamic-world": Profile(
        "Dynamic World 10m", LAND, "GOOGLE/DYNAMICWORLD/V1", "IMAGE_COLLECTION", "장면 · 월별 · 연차",
        ("label", "water", "trees", "grass", "flooded_vegetation", "crops", "shrub_and_scrub",
         "built", "bare", "snow_and_ice"), "동년 제품 비교와 변화 후보",
        "9개 분류 코드와 클래스 확률 · Sentinel-2 기반 약한 참조", *DATE, CC4,
    ),
    "gee-worldcover-2020": Profile(
        "ESA WorldCover 2020 v100", LAND, "ESA/WorldCover/v100", "IMAGE_COLLECTION", "2020 버전 고정",
        ("Map",), "2020년 제품 간 비교", "ESA 분류 코드 · 2020년 약한 참조",
        "2020-01-01", "2020-12-31", CC4, reference_year=2020,
    ),
    "gee-worldcover-2021": Profile(
        "ESA WorldCover 2021 v200", LAND, "ESA/WorldCover/v200", "IMAGE_COLLECTION", "2021 버전 고정",
        ("Map",), "2021년 제품 간 비교", "ESA 분류 코드 · 2021년 약한 참조",
        "2021-01-01", "2021-12-31", CC4, reference_year=2021,
    ),
    "gee-mapbiomas-4-1": Profile(
        "MapBiomas Indonesia 4.1", LAND,
        "projects/mapbiomas-public/assets/indonesia/lulc/collection4_1/mapbiomas_indonesia_collection41_coverage_v1",
        "IMAGE", "컬렉션 · 연차", ("classification_2024",),
        "2024년 반텐 전역 교차 비교 · 장기변화", "MapBiomas 4.1 코드 · 27 미관측",
        *STATIC, "https://landy.mapbiomas.id/en/termsofuse",
        handoff="earth-engine-mapbiomas-4-1",
    ),
    "gee-srtm": Profile(
        "NASA SRTM GL1 v3", "지형", "USGS/SRTMGL1_003", "IMAGE", "버전별", ("elevation",),
        "표고와 경사 · 홍수 지형 보조", "표고 m · SRTM 고정 버전", *STATIC, "NASA/JPL open data",
    ),
    "gee-glo30": Profile(
        "Copernicus GLO-30 2024_1", "지형", "COPERNICUS/DEM/GLO30_2024_1", "IMAGE_COLLECTION",
        "버전별", ("DEM", "EDM", "FLM", "HEM", "WBM"), "표면고도·지형 품질",
        "DSM m · 편집·채움·오차·수면 마스크", *STATIC, TERRAIN,
    ),
    "gee-chirps": Profile(
        "CHIRPS Daily v2", CLIMATE, "UCSB-CHG/CHIRPS/DAILY", "IMAGE_COLLECTION", "일별 · 월별",
        ("precipitation",), "반텐 강수·가뭄·홍수 입력",
        "mm/day · 0.05° 원천 격자", *DATE, "CHIRPS public domain",
    ),
    "gee-era5-hourly": Profile(
        "ERA5-Land Hourly", CLIMATE, "ECMWF/ERA5_LAND/HOURLY", "IMAGE_COLLECTION", "시간별",
        ("temperature_2m", "u_component_of_wind_10m", "v_component_of_wind_10m",
         "volumetric_soil_water_layer_1", "total_precipitation_hourly"),
        "재분석 기온·바람·토양수분·강수",
        "K · m/s · m³/m³ · 시간 증분 m", "2024-07-01", "2024-07-01", "Copernicus Climate Change Service",
    ),
    "gee-era5-daily": Profile(
        "ERA5-Land Daily Aggregated", CLIMATE, "ECMWF/ERA5_LAND/DAILY_AGGR", "IMAGE_COLLECTION", "일별",
        ("temperature_2m", "u_component_of_wind_10m", "v_component_of_wind_10m",
         "volumetric_soil_water_layer_1", "total_precipitation_sum"),
        "일 기온·바람·토양수분·강수",
        "K · m/s · m³/m³ · 일 누적 m", *DATE, "Copernicus Climate Change Service",
    ),
    "gee-firms": Profile(
        "NASA FIRMS 활성 화재 탐지", RISK, "FIRMS", "IMAGE_COLLECTION", "일별",
        ("T21", "confidence", "line_number"), "활성 화재 후보 및 판독 우선순위",
        "밝기온도 K · 신뢰도 % · 탐지점 표본", *HISTORY, "NASA LANCE FIRMS terms",
    ),
    "gee-modis-burned-area": Profile(
        "MODIS Burned Area v061", RISK, "MODIS/061/MCD64A1", "IMAGE_COLLECTION", "월별",
        ("BurnDate", "Uncertainty", "QA", "FirstDay", "LastDay"), "화재 소실면적 및 관측 품질",
        "연중 일 번호 · 날짜 오차 일수 · QA 비트", *DATE, MODIS,
    ),
    "gee-jrc-surface-water": Profile(
        "JRC Global Surface Water v1.4", WATER, "JRC/GSW1_4/GlobalSurfaceWater", "IMAGE", "버전별",
        ("occurrence", "seasonality", "recurrence", "transition", "max_extent"), "상시·계절수역과 장기 변화",
        "발생·반복 % · 계절 개월 · 전이 코드 · 1984~2021", *STATIC, "Copernicus Programme",
    ),
    "gee-jrc-monthly-water": Profile(
        "JRC Monthly Water History v1.4", WATER, "JRC/GSW1_4/MonthlyHistory", "IMAGE_COLLECTION", "월별 기록",
        ("water",), "동년 수체 변화와 침수 해석",
        "0 NoData · 1 비수역 · 2 수역 · 1984~2021", *HISTORY, "Copernicus Programme",
    ),
    "gee-soil-ph": Profile(
        "OpenLandMap 토양 pH v02", SOIL, "OpenLandMap/SOL/SOL_PH-H2O_USDA-4C1A2A_M/v02", "IMAGE",
        "버전별 · 토심", ("b0", "b10", "b30", "b60", "b100", "b200"), "토지적성·토심별 토성 분석",
        "pH DN ÷ 10 · 토심 cm", *STATIC, "CC BY-SA 4.0",
    ),
    "gee-soil-carbon": Profile(
        "OpenLandMap 토양 유기탄소 v02", SOIL, "OpenLandMap/SOL/SOL_ORGANIC-CARBON_USDA-6A1C_M/v02", "IMAGE",
        "버전별 · 토심", ("b0", "b10", "b30", "b60", "b100", "b200"), "토양 유기탄소와 토지적성",
        "유기탄소 DN × 5 g/kg · 토심 cm", *STATIC, "CC BY-SA 4.0",
    ),
    "gee-gedi-canopy": Profile(
        "GEDI L2A 수관고 v2", SOIL, "LARSE/GEDI/GEDI02_A_002_MONTHLY", "IMAGE_COLLECTION", "월별 표본",
        ("rh98", "quality_flag", "degrade_flag"), "수관고와 수직 구조",
        "RH98 m · 관측 발자국과 QA 플래그", *DATE, GEDI,
    ),
    "gee-gedi-biomass": Profile(
        "GEDI L4A 지상부 바이오매스 v2.1", SOIL, "LARSE/GEDI/GEDI04_A_002_MONTHLY", "IMAGE_COLLECTION", "월별 표본",
        ("agbd", "agbd_se", "l4_quality_flag", "degrade_flag"), "탄소량 표본·불확실성",
        "Mg/ha와 표준오차 · 관측 발자국에 한정", *DATE, GEDI,
    ),
}

for mission, tag, historic, optical_bands, thermal in (
    (5, "LT05", ("2010-07-01", "2010-07-31"), ("SR_B1", "SR_B2", "SR_B3", "SR_B4", "SR_B5", "SR_B7"), "ST_B6"),
    (7, "LE07", ("2010-07-01", "2010-07-31"), ("SR_B1", "SR_B2", "SR_B3", "SR_B4", "SR_B5", "SR_B7"), "ST_B6"),
    (8, "LC08", DATE, ("SR_B2", "SR_B3", "SR_B4", "SR_B5", "SR_B6", "SR_B7"), "ST_B10"),
    (9, "LC09", DATE, ("SR_B2", "SR_B3", "SR_B4", "SR_B5", "SR_B6", "SR_B7"), "ST_B10"),
):
    parent = f"LANDSAT/{tag}/C02/T1_L2"
    PROFILES[f"gee-landsat-{mission}-sr"] = Profile(
        f"Landsat {mission} Collection 2 Level-2 SR", OPT, parent, "IMAGE_COLLECTION",
        "신규 장면 · 연차", (*optical_bands, "QA_PIXEL", "QA_RADSAT"), "장기 토지피복과 식생 시계열",
        "SR DN × 0.0000275 − 0.2 · 구름·포화 QA", *historic, USGS,
    )
    PROFILES[f"gee-landsat-{mission}-st"] = Profile(
        f"Landsat {mission} Collection 2 Level-2 ST", TEMP, parent, "IMAGE_COLLECTION",
        "관측일 · 월별", (thermal, "ST_QA", "QA_PIXEL", "QA_RADSAT"), "지표온도 및 불확실성",
        "온도 DN × 0.00341802 + 149 K · ST_QA DN × 0.01 K", *historic,
        USGS, ('properties.PROCESSING_LEVEL = "L2SP"',),
    )

for scenario, interval in (
    ("historical", ("2010-07-01", "2010-07-31")),
    ("ssp245", ("2030-07-01", "2030-07-31")),
    ("ssp585", ("2030-07-01", "2030-07-31")),
):
    PROFILES[f"gee-cmip6-{scenario}"] = Profile(
        f"NASA NEX-GDDP-CMIP6 · {scenario}", CLIMATE, "NASA/GDDP-CMIP6", "IMAGE_COLLECTION",
        "모델 · 시나리오 · 버전별", ("tas", "tasmax", "tasmin", "pr"), "미래 기후 영향평가 · 고정 모델 표본",
        "기온 K · 강수 kg/m²/s · MIROC6 · 약 0.25°",
        *interval, CC4, (f'properties.scenario = "{scenario}"', 'properties.model = "MIROC6"'),
    )

for product, band, unit in (
    ("NO2", "tropospheric_NO2_column_number_density", "mol/m²"),
    ("SO2", "SO2_column_number_density", "mol/m²"),
    ("CO", "CO_column_number_density", "mol/m²"),
    ("O3", "O3_column_number_density", "mol/m²"),
    ("AER_AI", "absorbing_aerosol_index", "무차원"),
):
    PROFILES[f"gee-s5p-{product.lower().replace('_', '-')}"] = Profile(
        f"Sentinel-5P OFFL {product}", AIR, f"COPERNICUS/S5P/OFFL/L3_{product}", "IMAGE_COLLECTION",
        "일별 · 월별", (band,), "대기 성분·환경 모니터링", f"{unit} · 대기 기둥량 또는 지수",
        *DATE, COP,
    )


def refresh_window(key, today):
    """Preview a collection review window. The caller does not dispatch jobs."""
    profile = custom_profile() if key == CUSTOM else PROFILES[key]
    if profile is None:
        return None
    # Fixed releases and retired missions are reviewed by version, not by polling a recent date.
    fixed = (profile.kind == "IMAGE" or profile.reference_year is not None or key == "gee-glo30"
             or key.startswith(("gee-cmip6-", "gee-jrc-", "gee-landsat-5-", "gee-landsat-7-")))
    if fixed:
        return {"start": profile.start, "end": profile.end, "style": "SOURCE_VERSION",
                "cadence": profile.cadence, "dispatch": "OPERATOR_APPROVAL"}
    days = 30
    if "시간별" in profile.cadence:
        days = 1
    elif profile.group in {AIR, CLIMATE, TEMP, RISK}:
        days = 7
    # Exclude the still-incomplete UTC calendar day. Provider availability is checked during planning.
    end = today - timedelta(days=1)
    start = end - timedelta(days=days-1)
    return {"start": start.isoformat(), "end": end.isoformat(), "style": "RECENT_ACQUISITIONS",
            "cadence": profile.cadence, "dispatch": "OPERATOR_APPROVAL"}


def custom_profile():
    """Read only a locally approved fixed asset; client input never supplies provider URLs."""
    filename = os.getenv("SDSS_EE_CUSTOM_PROFILE")
    if not filename:
        return None
    try:
        with Path(filename).open("rb") as handle:
            raw = handle.read(8193)
        if len(raw) > 8192:
            raise ValueError("oversize")
        row = json.loads(raw)
        asset, bands = row["asset"], row["bands"]
        if (not re.fullmatch(r"projects/[a-z0-9][a-z0-9-]*/assets/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", asset)
                or not 1 <= len(bands) <= 16
                or not all(re.fullmatch(r"[A-Za-z0-9_]{1,80}", band) for band in bands)
                or len(set(bands)) != len(bands) or not row["approval_ref"]):
            raise ValueError("invalid asset or approval")
        return Profile(
            row["label"], "기관 자산", asset, "IMAGE", "승인된 자산 버전별", tuple(bands),
            "기관 승인 제한 표본", row["units"], *STATIC, row["license"],
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        from services.datahub.collection_sources import CollectionBlocked

        raise CollectionBlocked("EARTH_ENGINE_CUSTOM_PROFILE_INVALID") from error
