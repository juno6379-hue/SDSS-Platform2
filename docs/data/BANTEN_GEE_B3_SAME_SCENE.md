# 반텐 B3 동일 장면 비교

## 비교 범위

`SDSS_GEE_Collector_Processor_GeoAI_Codex_Prompt.md` §10.1의 B3와 §10.2의 GEE-12·13을 추적한다. Sentinel-2 공개 COG에서 단일 소형 창을 조건부 HTTP Range로 읽고, Data Lake에 이미 등록된 GEE 승인 원천의 동일 창과 비교한다. GEE 장면 재취득, Batch Export, 예약, 독립 정확도 평가, 전역 연차 합성은 별도 경로다.

| 대상 | 동일성 근거 | 검증 범위 |
|---|---|---|
| Sentinel‑2B L2A, 2022‑07‑03 | ESA `S2B_MSIL2A_20220703T025529_N0400_R032_T48MXU_20220703T062516`, MGRS `48MXU`, 관측 `03:19:48.635Z`, 처리 기준 04.00을 GEE 보유 영수증과 Earth Search 항목에서 일치 확인 | 반텐 One Map 내부의 100m 4×4 창, 10m·20m 원천 격자, 공통 유효값과 SCL 비교 |
| Landsat 8 C2 L2, 2022‑09‑03 | USGS `LC08_L2SP_122065_20220903_20220913_02_T1`과 장면 `LC81220652022246LGN00`. Earth Search의 COG 경로 및 처리 식별자가 같은 개정본을 가리킴. STAC과 GEE 시각 차이는 0.227ms | 메타데이터 동일성 확인. USGS S3의 익명 MTL·밴드·QA HEAD/조회가 HTTP 403이므로 반사도·QA 비교는 차단 |

[Sentinel‑2 STAC 원본 항목](https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a/items/S2B_48MXU_20220703_0_L2A) · [Landsat STAC 원본 항목](https://earth-search.aws.element84.com/v1/collections/landsat-c2-l2/items/LC08_L2SP_122065_20220903_02_T1)

반텐 직접 보유 장면 영수증은 Sentinel‑2 32건과 Landsat 24건이다. 선택한 2022년 GEE 표본과 정확히 같은 직접 원본은 이 영수증들에 없다. 2021·2025년 GEE 후보는 계획 파일에 있지만 같은 장면의 양측 원천 영상은 확보되지 않았다. 관측일만 같은 다른 처리 기준·위성·타일이나 연차 합성 결과를 동일 장면으로 계산하지 않는다.

## 보정과 품질 검사

- 원천 GEE 영수증의 SHA-256, 처리 기준, 등록 원천 개정본과 100m 지원 격자 SHA를 고정한다. 비교 창의 픽셀 중심은 기존 반텐 One Map·EPSG:6933 100m 격자와 일치한다. Sentinel-2 원본 지리좌표를 검증할 때는 10m B02·B03·B04·B08과 20m B11·B12·SCL을 구분한다.
- 소스의 NoData와 SCL을 반사도 보간 전에 적용한다. 100m에서 양쪽 모두 6밴드 유효로 판정된 셀만 반사도 편향(GEE−STAC), MAE·RMSE·최소/최대 차이에 쓴다. 수집 상한에서 종료될 경우 비교한 밴드 집합과 차단 이유를 기록한다. 원천 해상도의 통계와 100m 통계를 구분하며 표본을 반텐 전체로 외삽하지 않는다.
- Sentinel‑2 L2A 장면은 GEE Harmonized에서 −1000 DN 이동이 반영돼 있다. 동일 Earth Search 구형 COG 항목은 `raster:bands.offset=-0.1`과 `earthsearch:boa_offset_applied=true`를 함께 표시한다. 고정된 비교에서는 두 경로 모두 DN에 0.0001만 곱하고, STAC에 −0.1을 한 번 더 더했을 경우도 같은 픽셀에서 별도로 산출한다. 이 판단의 적용 범위는 이 항목과 고정 ETag다. [Earth Engine 정규화 규칙](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED) · [Earth Search 제공자 확인](https://github.com/Element84/earth-search/issues/9)
- 자료 활용에는 Copernicus Sentinel 출처를 표기한다. 비교 산출물의 `science_independent_accuracy`는 null이다. 양 경로의 영상이 같아도 토지피복 분류나 독립 정답의 정확도 증거가 되지 않는다. [Copernicus Sentinel‑2 이용 안내](https://dataspace.copernicus.eu/data-collections/copernicus-sentinel-missions/sentinel-2)

## 운영 기록

최초 48×48 진단 창은 공개 JSON·부분 본문 16,405,396바이트와 요청 26회 후 16MiB 상한에서 멈췄다. 이 시도는 완성 자료를 만들지 않았다. 후속 100m 4×4 창은 8,606,612바이트·27회로 6밴드와 SCL 모두 검증했다. 두 시도의 측정 전송량은 합계 25,012,008바이트다. HTTP 429·전체 COG·GEE Export는 0건이다. 전송기는 해당 공개 항목과 COG 주소만 허용하며, 정확한 206 응답·길이·Range·ETag를 본문을 읽기 전에 검사한다. [수용시험 증거](../../evidence/gee/banten/b3-same-scene-comparison.json)

100m 격자의 경계 내 16셀 중 양쪽 QA 적격 15셀에서 6밴드의 편향과 RMSE는 0이었다. SCL 등급은 16셀에서 일치했다. 원천 격자에서도 10m 각 밴드 1,588셀, 20m 각 밴드 386셀의 공통 유효값이 모두 일치했다. STAC에 −0.1을 중복 적용하면 100m B04 RMSE가 약 0.1로 증가했다.

다음 명령은 기존 승인 GEE 원천과 공개 STAC 메타데이터의 동일성만 확인한다. 같은 설치에서 `--execute-ranges --output <새 비공개 디렉터리>`를 명시하면 단일 4×4 창의 영상 Range 검증을 실행한다. 범위를 늘릴 때는 달라진 표본·시간·호출 수·전송량을 별도로 검토한다.

~~~powershell
python -m services.datahub.banten_gee_b3 --root E:/SDSS-Platform2 --report C:/Temp/banten-b3-metadata.json
~~~

검증 JSON의 `complete_six_bands_plus_scl`로 실제 통과한 표본의 범위를 판정한다. `remaining_band_blocker`는 상한 또는 원천 실패를 표시한다. 증거 JSON에 제공자 호스트와 공개 식별자를 남기고 RGB/SCL 소형 창은 기관 저장소에 비공개로 관리한다. 같은 Landsat 생산 개정본과 9개 파일 키를 보유한 Microsoft Planetary Computer 메타데이터도 확인했다. 후속 소형 창은 해당 경로의 사용 승인을 확인한 뒤 MTL·6개 SR 밴드·QA_PIXEL·QA_RADSAT을 대상으로 수행한다. [Planetary Computer 동일 장면](https://planetarycomputer.microsoft.com/api/stac/v1/collections/landsat-c2-l2/items/LC08_L2SP_122065_20220903_02_T1)
