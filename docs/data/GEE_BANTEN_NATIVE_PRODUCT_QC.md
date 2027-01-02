# 반텐 Earth Engine 원천 표본 품질 재검사

## 검사 범위

기존 승인으로 내려받아 보유한 8개 제품의 원천 표본 10개를 재검사했다. 로컬 수집 영수증의 One Map 경계 SHA-256과 계획 ID를 고정하고, 제품별 표본 경계·원천 장면 ID·업데이트 시각·메타데이터 SHA-256을 기록했다. 검사 대상은 제품별 소형 표본 창이다. 원천 GeoTIFF와 공급자 유효 마스크를 다시 읽고, 정규화 GeoTIFF의 격자·마스크·유효값과 대조했다. 외부 조회와 Data Lake 쓰기는 발생하지 않았다. [기계 판독 검사 증거](../../evidence/gee/banten/native-product-qc.json)

## 실자료 결과

| 명령서 | 표본 날짜·제품 | 확인 결과 |
| --- | --- | --- |
| B2 / GEE-14 | Landsat 8 L2SP, 2024-08-14 | 공통 유효 22,201픽셀 중 22,201픽셀 채택. 지표온도 31.10~47.12°C, 공급자 ST_QA 불확실성 2.77~6.10K |
| B2 / GEE-14 | Landsat 8 L2SP, 2024-08-30 | 공통 유효 22,201픽셀 중 QA 표시 1,638픽셀 제외. 20,563픽셀에서 지표온도 20.21~40.97°C, 공급자 ST_QA 3.37~7.19K |
| B2 / GEE-15 | Sentinel-1 GRD, 2024-07-03 및 2024-07-15 | 둘 다 IW·VV/VH·상승궤도·상대궤도 98. 각 장면 10m 후방산란 12,544픽셀. dB를 선형 σ⁰로 바꾼 후 VV 평균 0.2761·0.2329, VH 평균 0.0586·0.0517. 별도 각도 격자 셀 34.028°·34.027° |
| B2 / GEE-16 | SRTM GL1 v3 | 1초각 21,025픽셀, EGM96 기준 표면고도 22~120m |
| B2 / GEE-16 | Copernicus GLO-30 2024_1 | 1초각 21,025픽셀, EGM2008 기준 DSM 22.74~125.37m. HEM 유효 21,017픽셀 0.14~4.62m, 편집·채움·수면 분류 코드 검사 |
| B6 / GEE-22 | CHIRPS v2, 2024-07-01 UTC | 0.05° 유효 4픽셀 평균 강수 0.00mm/day |
| B6 / GEE-22 | ERA5-Land Daily Aggregated, 2024-07-01 UTC | 0.10° 유효 4픽셀 평균 강수 5.10mm/day, 2m 기온 25.80°C |
| B6 / GEE-22 | NEX-GDDP-CMIP6 MIROC6 v1.1, SSP2-4.5, 2030-07-01 UTC | 0.25° 유효 1픽셀 일강수 13.86mm/day, 일평균 기온 27.09°C |
| B6 참고 | JRC Global Surface Water v1.4 | 1984~2021 집계. 물 발생 빈도 유효 3,568픽셀 2~99%, 계절성 유효 585픽셀 1~12개월. 전이 코드와 최대 수역은 클래스별 픽셀 개수로 보관 |

Landsat 표본은 지표온도와 불확실성의 스케일을 각각 적용했다. QA_PIXEL의 채움·구름 확장·권운·구름·그림자·눈 및 QA_RADSAT의 지형 차폐를 제외했다. 광학 포화 비트와 열 밴드 불확실성은 각기 독립적으로 해석한다. 30m는 제품 배포 격자다. [Landsat 8 Collection 2 Level 2](https://developers.google.com/earth-engine/datasets/catalog/LANDSAT_LC08_C02_T1_L2) · [USGS Landsat QA 비트](https://www.usgs.gov/landsat-missions/landsat-collection-2-quality-assessment-bands)

Sentinel-1 표본은 GEE가 방사 보정과 기하정사를 적용한 GRD의 후방산란이다. 지형기복에 따른 밝기를 정규화하는 radiometric terrain flattening은 별도 처리다. 두 장면의 격자 원점이 약 4.33m 동서·0.43m 남북으로 달라, 장면 간 픽셀 변화량 산출은 공통 격자 정합 후에 가능하다. 장면 단위 검사는 GRD 통계까지만 수행했고, 침수 해석에는 동시점 홍수 참조와 검증 표본이 필요하다. 간섭 위상은 GRD에 들어 있지 않다. [Earth Engine Sentinel-1 처리 설명](https://developers.google.com/earth-engine/guides/sentinel1) · [Sentinel-1 SAR GRD](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S1_GRD)

DEM의 수직 기준은 각 제품 명세로 확인했다. 표의 높이 범위는 해당 명세 기준 단위의 원천값이다. 제품 간 높이차 검증에는 공통 수직 기준 변환과 독립 기준점이 필요하다. Copernicus DSM은 수관·건물 등의 높이를 포함하고 HEM은 공급자 오차 추정치다. DEMNAS 대체 또는 확보를 판정하지 않았다. [Copernicus GLO-30 명세](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_DEM_GLO30_2024_1) · [SRTM 명세](https://lpdaac.usgs.gov/documents/179/SRTM_User_Guide_V3.pdf)

CHIRPS의 일강수는 원천 mm/day를 사용했다. ERA5-Land의 일 누적 강수는 m에서 mm로, 기온은 K에서 °C로 변환했다. CMIP6의 일평균 강수 플럭스는 86,400을 곱해 mm/day로 변환했다. 일평균 기온이 최저·최고 사이인지 함께 검사했다. 표는 각 원천 격자의 단순 픽셀 평균이며, 월·연차 집계나 전역 면적 가중 평균에는 별도 입고와 계산이 필요하다. 획득에서 기존 로컬 영수증까지 걸린 시간은 증거에 남겼으며 공급자 공개 지연은 미측정이다. CMIP6는 단일 미래 모형·시나리오 표본이다. JRC 집계는 동년 침수의 독립 라벨로 사용할 수 없다. [CHIRPS v2](https://developers.google.com/earth-engine/datasets/catalog/UCSB-CHG_CHIRPS_DAILY) · [ERA5-Land Daily Aggregated](https://developers.google.com/earth-engine/datasets/catalog/ECMWF_ERA5_LAND_DAILY_AGGR) · [NEX-GDDP-CMIP6](https://developers.google.com/earth-engine/datasets/catalog/NASA_GDDP-CMIP6) · [JRC Global Surface Water](https://developers.google.com/earth-engine/datasets/catalog/JRC_GSW1_4_GlobalSurfaceWater)

## 재실행

기존 승인 수집 원장이 있는 폴더가 필요하다. 증거의 계획 ID를 입력하며 명령은 원장과 원천 표본을 읽어 보고서 파일만 생성한다.

```powershell
$root = 'E:/SDSS-Platform2'
$workspace = "$root/data/staging/datahub-collection"
$report = Get-Content evidence/gee/banten/native-product-qc.json -Raw | ConvertFrom-Json
$planIds = $report.products.plan_id
python -m services.datahub.gee_native_product_qc --root $root --workspace $workspace --output "$env:TEMP/sdss-banten-native-product-qc.json" $planIds
python -m pytest tests/lcluc/test_gee_native_product_qc.py
```

- **VERIFIED_REAL** 기존 승인 수집 표본에서 8개 제품의 원본·유효 마스크·격자·단위 검사. 결과의 로컬 입고 상태와 기존 별도 Data Lake 등록 상태는 각 영수증으로 구분한다.
- **TESTED_SYNTHETIC** L2SR 차단, 열 QA 픽셀 제외, SAR 선형 단위·격자 조건, GLO-30 클래스 범위 및 JRC 유효 마스크 회귀시험.
- **BLOCKED** 열 현장 검증, 실제 동년 침수 검증, DEMNAS 및 지상 기준점 검증, 반텐 전역 유효성, 기후 월·연차 집계와 앙상블. 표본 증거의 독립 검증 필드는 비어 있다.
