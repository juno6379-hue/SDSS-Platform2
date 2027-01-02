# GEE B3 Landsat 동일 장면과 B5 동년 참조자료 검증

## B3 Landsat SR · GEE-13

반텐의 Landsat 8 2022-09-03 장면 `LC81220652022246LGN00`을 비교했다. GEE 영수증과 STAC의 6개 SR·2개 QA COG 경로가 동일 USGS Collection 2 Tier 1 생산 개정본 `LC08_L2SP_122065_20220903_20220913_02_T1`을 가리킨다. Earth Search의 원천 영상 HTTP 403 이후 Microsoft Planetary Computer의 공개 STAC 원천으로 검증했다. 공개 SAS는 읽기에만 사용했다. [STAC 원천 항목](https://planetarycomputer.microsoft.com/api/stac/v1/collections/landsat-c2-l2/items/LC08_L2SP_122065_20220903_02_T1) · [공개 SAS 사용 정책](https://planetarycomputer.microsoft.com/docs/concepts/sas/) · [USGS Landsat 이용정책](https://www.usgs.gov/faqs/are-there-any-restrictions-use-or-redistribution-landsat-data)

| 검증 항목 | 실자료 결과 |
| --- | --- |
| 생산 개정본 | 모든 COG 경로, 장면 ID, 0.227ms 관측 시각 차이, 보관 GEE 메타데이터와 영수증 확인 |
| 30m 원시 QA | QA_PIXEL·QA_RADSAT 각각 1,296/1,296 DN 일치 |
| SR_B2~SR_B7 | 공통 유효 픽셀 829개에서 6개 밴드별 829/829 DN 일치. QA 유효 마스크 불일치 0개 |
| 100m 공통 격자 | 6개 밴드별 공통 유효 셀 65개, 표면반사도 최대 절댓값 차이 0 |
| 원본 전송 | 메타데이터 사전 점검 포함 1,838,347바이트. 상한 8MiB. HTTP 429, 전체 TIFF 수집, 신규 GEE Export, Data Lake 등록 0건 |
| 별도 MTL 원본 | Microsoft STAC의 MTL JSON 주소는 HTTP 404. 동일 개정본은 보관 GEE 메타데이터와 실제 검증한 COG 경로로 고정 |

보관 GEE 영상은 UTM 48S, STAC COG는 UTM 48N을 사용했다. 가산 북거리를 변환한 뒤 30m 픽셀 경계가 일치하는지 확인하고 36×36 픽셀을 재표본화 없이 대조했다. QA_PIXEL의 fill·dilated cloud·cirrus·cloud·shadow·snow와 QA_RADSAT의 사용 밴드 포화·지형 가림·미수신 표식을 마스크하고, Nodata 0을 배제했다. `DN × 0.0000275 − 0.2`를 한 번 적용한 뒤 EPSG:6933 100m 격자에 최근접 변환했다. [USGS QA 비트 정의](https://www.usgs.gov/landsat-missions/landsat-collection-2-quality-assessment-bands) · [Landsat 반사도 변환 계수](https://www.usgs.gov/faqs/how-do-i-use-a-scale-factor-landsat-level-2-science-products)

2022년 실자료 표본은 `VERIFIED_NATIVE_SAME_SCENE`이다. 2021·2025년 GEE/STAC 별도 동일 장면 표본 확보와 비교는 대기한다. [검증 JSON](../../evidence/gee/banten/b3-landsat-same-scene.json)

## B5 Esri · WorldCover · MapBiomas · KLHK

반텐의 One Map 경계 SHA-256을 고정했다. Esri 2020~2025년 원천 TIFF 6개는 각 연도별 영수증의 크기·SHA-256과 대조했다. 2021년 WorldCover v200 두 타일의 SHA-256을 확인하고 Esri 2021년과 EPSG:6933 30m 격자에서 다시 교차 집계했다. 클래스 값은 최근접 변환하고, 경계 안 픽셀 중심만 집계했다. [ESA WorldCover 2021 v200](https://developers.google.com/earth-engine/datasets/catalog/ESA_WorldCover_v200) · [Esri 연차 토지피복도](https://livingatlas.arcgis.com/landcover/)

| 비교 항목 | 30m 재검증 결과 |
| --- | ---: |
| One Map 반텐 경계 | 935,601.66ha |
| 두 제품 공통 유효 분류 | 935,542.98ha |
| 공통 6개 분류로 매핑한 면적 | 926,630.82ha |
| 분류 정의 차이로 공통 유효 면적에서 제외 | 8,912.16ha |
| 공통 분류의 제품 간 약한 일치도 | 80.95% |
| Esri 구름 | 58.68ha |
| Esri·WorldCover NoData | 제품별 0ha |

수역·수목·농경지·시가지·나지·초지/관목지를 비교했다. Esri 침수 식생과 WorldCover 습지·맹그로브처럼 대응이 불명확한 값은 원래 코드를 보존하고 제외 면적에 포함했다. B5 증거의 일치도는 지도 제품끼리의 일치율이다. 독립 정확도에는 학습에 사용하지 않은 동년의 현장·판독 표본과 승인 기록이 필요하다.

MapBiomas 4.1은 2024년 반텐 원생 격자 10타일과 비공개 Data Lake로 등록되어 내려받은 TIFF의 해시를 다시 확인했다. 원생 격자 유효 분류 픽셀은 10,530,813개다. 기존 2024년 Esri와의 30m 원래 코드 교차 집계에 사용된 공통 유효 면적은 935,223.48ha다. 공식 XLSX 통계와 공간 원본의 등록 상태를 각각 확인했다. [MapBiomas 공식 자료](https://landy.mapbiomas.id/en/gee) · [검증 JSON](../../evidence/gee/banten/b5-reference-audit.json)

| 자료 | 상태 | 다음 검증 조건 |
| --- | --- | --- |
| WorldCover 2020 v100 | 보관된 반텐 원천 미확인 | 2020 v100 원본 확보 후 Esri 2020과 비교 |
| WorldCover 2021 v200 | `VERIFIED_REAL` | 2021년 비교에만 사용 |
| Dynamic World 2020~2025 | 검수된 보관 연차 픽셀 미확인 | 동년 확률 및 품질 지원을 갖춘 합성 후 비교 |
| MapBiomas 4.1 2020~2023 | 통계 확보, 동년 공간 원본 미확인 | 연도별 원본과 출처·권리·QC 검증 |
| MapBiomas 4.1 2024 | `VERIFIED_REAL_PRIVATE` | 검토한 계층 매핑과 독립 표본을 각각 연결 |
| MapBiomas 4.1 2025 | 해당 컬렉션 미제공 | 2025년 별도 권위 제품의 정확한 버전 승인 |
| KLHK 반텐 연차 공간 원본 | `BLOCKED` | 정확한 버전·허용 범위·동년 원본 수급과 비교 권한 |

## 재현과 회귀시험

```powershell
python -m services.datahub.banten_gee_landsat_b3 'E:/SDSS-Platform2/data/staging' --output 'C:/Temp/b3-landsat.json'
python -m services.datahub.banten_gee_b5 'E:/SDSS-Platform2' --output 'C:/Temp/b5-reference-audit.json'
python -m pytest tests/data_lake/test_banten_gee_b3_landsat_b5.py -q
```

첫 번째 명령은 실제 공개 원천에 접근한다. 사전 점검이나 재시도가 있다면 `--prior-response-body-bytes`에 누계 바이트를 지정한다. 샘플 비교는 원본을 게시하거나 등록하지 않으며, B5 감사는 보유 자료만 읽는다. 회귀시험은 좌표 정합, QA 선적용, 전송 한도, HTTP 429에서의 중단, 연도 불일치, 공통 분류 제외를 확인한다.
