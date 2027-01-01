# 반텐 GEE 광학 보완 Processor

기관 DataHub에 이미 들어온 Banten 우선 타일의 원천 추출 밴드를 로컬에서 다시 처리한다. 대상은 Harmonized Sentinel‑2 L2A와 Landsat 8·9 Collection 2 Level-2 SR이다. 이 절차는 Earth Engine·STAC 요청, Batch Export, Data Lake 등록, 연차 합성 발행 및 모델 학습을 시작하지 않는다.

## 실행과 산출물

```text
python -m services.datahub.gee_processor --root <workspace-root> --workspace <collection-workspace> --output <review-output> --resolution 30 <plan-id>
```

- `--resolution`은 30m 또는 기존 QA 지원 격자와 비교할 100m이다. 계획 SHA-256, 수집 영수증, 반텐 One Map 경계, 100m 기준 지원 래스터, 원래 원천 밴드의 그리드·SHA를 확인한다. 기관 등록 전 로컬 QC 영수증도 분석 근거로 읽을 수 있으며 출력의 공개·훈련 승인 상태는 별도다.
- Sentinel‑2는 DN×0.0001 및 기존 SCL 4·5·6을 적용한다. SWIR과 SCL은 20m 원천이다. Landsat은 DN×0.0000275−0.2와 QA_PIXEL·QA_RADSAT을 적용한다. 반사도 음수는 보존한다. 유효 0 QA는 별도 마스크와 비트 규칙으로 판정한다. [Sentinel‑2 원천 규격](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED), [Landsat 원천 규격](https://developers.google.com/earth-engine/datasets/catalog/LANDSAT_LC08_C02_T1_L2)
- 원천 반사도 격자마다 QA를 최근접으로 맞추고 공급자 마스크·QA를 적용한 다음 유효 픽셀만 보간한다. EPSG:6933의 픽셀 중심과 타일 내부 Banten 경계를 적용한다. 외부·관측 없음·QA 불량·유효를 구분하고 타일 면적 중복을 차단한다. 기존 원천 격자 6개 반사도 COG와 분석 격자의 6밴드 반사도, QA 지원 및 NDVI·EVI·NDWI·MNDWI·NDMI·NDBI·NBR COG를 생성한다. [GDAL COG 규격](https://gdal.org/en/stable/drivers/raster/cog.html)
- 각 센서 한 장면을 여러 창으로 읽었다. `physical_observations`, `valid_observations`은 픽셀당 0 또는 1이다. 창 4개를 다중 관측 또는 연차 합성으로 해석하지 않는다. 기존 연차 값과는 같은 100m 격자의 QA 공백 셀만 직접 비교한다.
- 결과는 콘텐츠 주소의 출력 폴더에 원자적으로 생성한다. 표준 산출물의 타입·레이아웃을 재조회하고 `sdss-gee-processing-receipt/1` 영수증과 `lcluc-processed-input/1` 계약에 파일 SHA-256, 센서, 촬영 시각, 분석 격자, 원천 격자 및 적용한 QA를 남긴다. 같은 계획·영수증·레시피·해상도로 실행하면 기존 산출물의 SHA를 재검사해 반환한다.

## 실자료 검증

| 센서·실제 촬영일 | 30m 창 내부 물리·유효 셀 | 100m 창 내부 유효 셀 · 이전 QA 공백 적격 셀 |
|---|---:|---:|
| Sentinel‑2 · 2022-07-03 | 물리 102,330 / 102,400, 유효 97,604 / 102,400 | 8,787 / 9,216 · 8,752 |
| Landsat 8 · 2022-09-03 | 물리 70,189 / 70,189, 유효 7,504 / 70,189 | 675 / 6,318 · 349 |

30m와 100m의 각 분모는 **같은 우선 창**의 분석 격자다. 100m에서 과거 QA 공백 적격 셀 수가 수집기 실증의 8,752/349셀과 일치했다. 보유한 2022 STAC 후보 응답 목록에서는 두 신규 GEE 장면과 동일한 관측의 원천 기록을 확인하지 못했다. 이 검증은 동일 장면의 제공 경로 간 방사값 비교나 반텐 전역 유효 피복률을 확정하지 않는다. Landsat 창의 유효율은 10.69%이며 품질 개선 합성 후보 검토가 필요하다.

`PASS_TILE_SCOPE`는 해당 4개 부분 창의 유효한 기술 산출물 검수다. `PROCESSED_PRIVATE_REVIEW` 상태는 Data Lake 추가 등록, 동일 연차 학습 라벨, 독립 검증 또는 운영 승인을 부여하지 않는다.

[실물 검증 요약](../../evidence/datahub/banten-gee/optical-processing.json) · [공통 수집기 계약](BANTEN_GEE_UNIFIED_COLLECTOR.md)
