"""Fixed thematic recipes, labels and the existing six model IDs."""

from dataclasses import dataclass

from .gee_input_readiness import SPECIALTIES

SCHEMA = "sdss-thematic-result/1"
RECIPE_VERSION = "banten-thematic-native/1"
BANTEN = "banten-geollm-20261127-v1:banten-boundary"
ESRI = "banten-geollm-20261127-v1:esri"
MAPBIOMAS = "datahub-af9aa856f62f112f6ecf76d69308b8a72656e3741a034a83416149c1d15acdb5"
CHIRPS = "datahub-0b3efdd3f47178025b1d6a0c39f77ad5ebcfcac2e8f71d9379e98d48c14d9b87"
ERA5 = "datahub-6f93cdc0da9ec3e79fc8f16a36c03a5c8f5e817710d32771e6254b4ffdef478c"
NDVI = "datahub-eca0db2f47b804c9e386a7d7083cc33e2d18bf0085f2cddd61970176a81e3e83"
WATER = "datahub-7cf467f8fd10efab29f04828d819eaf0b7c509b56d3e15e69dfa1c0c6ee31acc"
SAR = "datahub-820d0b1f3d7561bcb3f28754b1ea301f89f2041f4db9c8215dd91b9dbfa7ab16"
BURN = "datahub-cea22e4c2d02ed4e7c08d47d84f2581da3b9402ec088603a4cb02cc6992f8331"
LST = "datahub-45809f178c7addb6e517c9d6364d56cfee9a5424a024e49f5694f5719e9bec9c"
COAST = "webgis-banten-big-coastline-sample-v1"
MODIS = "https://developers.google.com/earth-engine/datasets/catalog/"
LANDY = "https://landy.mapbiomas.id/en"
ARCGIS = "https://livingatlas.arcgis.com/landcover/"
STANDARD = "standard-scene-01-g01-"

ESRI_CLASSES = (
    (1, "수역", "#1a5bab"), (2, "수목", "#358221"), (4, "침수 식생", "#87d19e"),
    (5, "농경지", "#ffdb5c"), (7, "시가지", "#ed022a"), (8, "나지", "#ede9e4"),
    (9, "눈·얼음", "#f2faff"), (11, "초지·관목지", "#c8c89c"),
)


@dataclass(frozen=True)
class Recipe:
    title: str
    key: str
    roles: tuple[str, ...]
    kind: str
    unit: str
    period: str
    source_name: str
    source_url: str
    limitation: str
    thematic: tuple[tuple[int, str, str], ...] = ()
    scale: tuple[float, float] = (1, 0)
    bounds: tuple[float, float] = (0, 1)


RECIPES = {
    "land-cover-change": Recipe(
        "Esri 2020–2025 토지피복 변화", ESRI, ("raster-2020", "raster-2025"), "esri-change", "ha",
        "2020–2025", "Esri / Impact Observatory v003", ARCGIS,
        "두 연도의 공통 유효 분류 픽셀을 대조했다. 독립 정확도는 미산정이다.", ESRI_CLASSES,
    ),
    "land-cover": Recipe(
        "Esri 2025 토지피복 주제도", ESRI, ("raster-2025",), "esri", "class-code",
        "2025", "Esri / Impact Observatory v003", ARCGIS,
        "외부 제품의 연차 분류도이며 독립 검증 수치는 미산정이다.", ESRI_CLASSES,
    ),
    "tree-cover": Recipe(
        "Esri 2025 수목 피복", ESRI, ("raster-2025",), "esri", "class-code",
        "2025", "Esri / Impact Observatory v003", ARCGIS,
        "탄소량 산정의 피복 참조다. 생물량·탄소량·배출량은 산정하지 않았다.", (ESRI_CLASSES[1],),
    ),
    "daily-rainfall": Recipe(
        "CHIRPS 일강수량 표본", CHIRPS, (STANDARD + "precipitation",), "numeric", "mm/day",
        "일별 관측 기반 격자 표본", "CHIRPS Daily v2", MODIS + "UCSB-CHG_CHIRPS_DAILY",
        "표본의 유효한 0은 관측값이다. 반텐 전역 평균이나 가뭄 판정에 사용할 수 없다.",
        bounds=(0, 50),
    ),
    "air-temperature": Recipe(
        "ERA5-Land 2m 기온 표본", ERA5, (STANDARD + "temperature-2m",), "numeric", "°C",
        "일별 재분석 표본", "ERA5-Land Daily Aggregated", MODIS + "ECMWF_ERA5_LAND_DAILY_AGGR",
        "재분석 원천 격자 일평균이다. 다운스케일링·독립 기상검증은 미수행이다.",
        scale=(1, -273.15), bounds=(15, 38),
    ),
    "vegetation-ndvi": Recipe(
        "MODIS NDVI 양호 픽셀", NDVI, (STANDARD + "ndvi", STANDARD + "summaryqa"), "ndvi", "NDVI",
        "16일 합성 표본", "Terra MOD13Q1 v061", MODIS + "MODIS_061_MOD13Q1",
        "식생 활력 표본이다. 종 분포나 서식지 적합성 등급을 나타내지 않는다.",
        scale=(0.0001, 0), bounds=(0, 1),
    ),
    "big-coastline": Recipe(
        "BIG 해안선 · 서부 반텐 표본", COAST, ("standard-geojson",), "line", "m",
        "1:25,000 지형참조 스냅샷", "One Map / BIG", "",
        "등록된 단일 스냅샷 표본이다. 해안선 변화율, 조위, 침하량 또는 해수면 상승은 미산정이다.",
    ),
    "water-occurrence": Recipe(
        "JRC 장기 수체 관측 빈도", WATER, (STANDARD + "occurrence",), "numeric", "%",
        "1984–2021 제품 집계의 공간 표본", "JRC Global Surface Water v1.4", MODIS + "JRC_GSW1_4_GlobalSurfaceWater",
        "장기 수체 빈도 참조다. 특정 홍수 사건 발생 여부를 판정할 수 없다.",
        bounds=(0, 100),
    ),
    "sar-vv-change": Recipe(
        "Sentinel-1 동일 궤도 VV 변화 표본", SAR,
        (STANDARD + "vv", "standard-scene-02-g01-vv"), "sar", "dB",
        "같은 상대 궤도의 두 장면", "Copernicus Sentinel-1 GRD", MODIS + "COPERNICUS_S1_GRD",
        "공통 격자에서 두 장면의 VV 차이를 계산했다. 침수·가뭄 판정과 독립 검증은 미수행이다.",
        bounds=(-12, 12),
    ),
    "burn-date": Recipe(
        "MODIS 소실 관측일 표본", BURN, (STANDARD + "burndate", STANDARD + "qa"), "burn", "DOY",
        "2023-10 월 합성 표본", "MCD64A1 v061", MODIS + "MODIS_061_MCD64A1",
        "양호한 육지 픽셀의 제품 소실일이다. 확정 산불 피해면적과 예측 위험도는 미산정이다.",
        bounds=(274, 304),
    ),
    "surface-temperature": Recipe(
        "Landsat 지표온도 표본", LST,
        (STANDARD + "st-b10", STANDARD + "qa-pixel", STANDARD + "qa-radsat", STANDARD + "st-qa"),
        "lst", "°C", "관측 장면 1개", "USGS Landsat 8 Collection 2 Level-2 ST", MODIS + "LANDSAT_LC08_C02_T1_L2",
        "마스크를 통과한 순간 지표면 온도다. 기온·건강 위험·열섬의 시간 추세는 미산정이다.",
        scale=(0.00341802, 149 - 273.15), bounds=(18, 48),
    ),
    "rice-reference": Recipe(
        "MapBiomas 2024 논 참조", MAPBIOMAS, ("standard-mapbiomas-2024-province",), "mapbiomas",
        "class-code", "2024", "MapBiomas Indonesia 4.1", LANDY,
        "제품 범례의 코드 40을 반텐 경계로 잘랐다. 내부 AI 분류 및 독립 라벨 승인과 구분한다.",
        ((40, "논", "#3da86f"),),
    ),
    "mangrove-reference": Recipe(
        "MapBiomas 2024 맹그로브·양식장 참조", MAPBIOMAS, ("standard-mapbiomas-2024-province",), "mapbiomas",
        "class-code", "2024", "MapBiomas Indonesia 4.1", LANDY,
        "제품 범례의 코드 5·31이다. 자체 분류 검증과 조위 정합은 미수행이다.",
        ((5, "맹그로브", "#007b53"), (31, "양식장", "#39acdf")),
    ),
    "plantation-reference": Recipe(
        "MapBiomas 2024 팜유·목재조림 참조", MAPBIOMAS, ("standard-mapbiomas-2024-province",), "mapbiomas",
        "class-code", "2024", "MapBiomas Indonesia 4.1", LANDY,
        "제품 범례의 코드 35·9이다. 값이 0인 경우에도 독립 현장 부재를 입증하지 않는다.",
        ((35, "팜유", "#cf862d"), (9, "목재조림", "#644ca5")),
    ),
}

THEMES = (
    ("lcluc", "토지피복 변화", ("land-cover-change", "land-cover", "rice-reference", "mangrove-reference", "plantation-reference"),
     "동년 독립 판독과 사용 승인 학습 라벨"),
    ("climate", "기후·기상", ("daily-rainfall", "air-temperature", "surface-temperature"),
     "기간 전체 관측, BMKG 독립 검증 및 시나리오 앙상블"),
    ("carbon", "탄소 발자국", ("tree-cover", "burn-date", "plantation-reference"),
     "공식 배출계수, 생물량과 독립 현장 플롯"),
    ("biodiversity", "생물다양성", ("vegetation-ndvi", "mangrove-reference", "water-occurrence"),
     "공식 보호구역과 사용 승인된 독립 종 관측"),
    ("coastal", "연안·해수면", ("big-coastline", "water-occurrence", "mangrove-reference"),
     "기준면이 일치하는 조위·InSAR/GNSS와 독립 해안 측량"),
    ("flood", "홍수·가뭄", ("water-occurrence", "sar-vv-change", "daily-rainfall"),
     "독립 침수 사건 경계와 수위·기준기간"),
)

SPECIAL_LAYERS = {
    "wildfire-risk": ("daily-rainfall", "vegetation-ndvi", "burn-date"),
    "wildfire-burned-area": ("burn-date",),
    "land-suitability": ("land-cover", "vegetation-ndvi"),
    "crop-rice": ("rice-reference",),
    "mangrove-aquaculture": ("mangrove-reference",),
    "oil-palm-pulpwood": ("plantation-reference",),
    "urban-growth-urban-heat": ("surface-temperature", "land-cover-change", "land-cover"),
    "shoreline-change": ("big-coastline", "water-occurrence"),
    "extreme-climate-drought": ("daily-rainfall", "air-temperature"),
    "policy-scenario": (),
}


def browse_cards(results):
    def lookup(ids):
        return [results[key] for key in ids if key in results]

    return {
        "themes": [{
            "id": key, "title": title, "results": lookup(ids), "model_status": "BLOCKED",
            "missing": [missing],
        } for key, title, ids, missing in THEMES],
        "specialties": [{
            "id": key, "title": title, "parent_models": list(parents),
            "results": lookup(SPECIAL_LAYERS[key]), "model_status": "BLOCKED", "missing": list(missing),
        } for key, title, parents, missing in SPECIALTIES],
    }
