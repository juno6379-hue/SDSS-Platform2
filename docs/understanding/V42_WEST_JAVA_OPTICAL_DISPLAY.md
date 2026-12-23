# 반텐 기준 공통 Sentinel-2·Landsat 연차 영상 표시

- updated_at: 2026-12-22 KST
- source_commit: `UNCOMMITTED_WORKTREE`
- display_status: `VERIFIED_REAL`
- common_contract_test: `TESTED_SYNTHETIC`
- independent_accuracy: `BLOCKED`
- relation_to_esri_statistics: 별도 자료·산식
- evidence_paths: `evidence/lcluc/westjava-optical-api-20261218.json`, `evidence/lcluc/westjava-optical-browser-20261218.json`, `evidence/lcluc/province-optical-standard-20261222.json`

## 1. 쉬운 설명

서자바 2020~2025의 승인된 원본 배치를 기존 LCLUC 지도에서 Sentinel-2 또는 Landsat으로 선택해 비교하는 기능이다. Sentinel-2 64장면과 Landsat 18장면을 연도별로 묶고, QA를 통과한 첫 관측을 이용해 빠른 화면용 영상을 만들었다.

- Sentinel-2: 자연색, CIR, NDVI, NDWI, NBR, 품질지도 6종 × 6년 = 36 PNG
- Landsat: 자연색, 농업, 도시, SWIR, NDVI, NDMI, MNDWI, 품질지도 8종 × 6년 = 48 PNG
- 합계: 84개 PNG와 API 파일의 SHA-256 검증

이 영상은 216m Web Mercator 화면 피라미드다. Sentinel-2 원본 10m·20m와 Landsat 원본 30m의 과학 분석 격자를 대체하지 않는다. 기존 100m 연차 피복 감사와 Esri 10m 연차 변화 분석도 각각 별도의 산식과 결과로 유지한다.

2026-12-22 변경은 반텐 화면의 레이어 이름·순서·중첩 색상을 공통 계약으로 만들고 서자바에 같은 구조를 적용했다. 두 지역 모두 Sentinel-2 영상 5개와 중첩 4개, Landsat 영상 7개와 중첩 1개를 같은 순서로 보여 준다. 동자바처럼 광학자료가 발행되지 않은 지역은 연차 토지피복 화면을 그대로 유지한다.

## 2. 이론적 배경

### 2.1 반사도와 QA의 역할 분리

화면 반사도는 원본에 저장된 피라미드 중 216m 표시 격자보다 세밀한 단계를 읽고 범주 보존형 `nearest`로 Web Mercator에 맞춘다. QA는 표시 피라미드가 아니라 원본 SCL 또는 `QA_PIXEL`·`QA_RADSAT` 픽셀에서 판정한다. 따라서 영상의 색과 구름 판정이 같은 처리라고 해석하지 않는다.

### 2.2 청명 첫 픽셀 합성

한 연도의 장면을 순서대로 읽고, 아직 채워지지 않은 위치에서 QA와 여섯 밴드를 만족하는 첫 픽셀만 채운다. 같은 위치의 후속 장면은 기존 청명 픽셀을 덮어쓰지 않는다. 이 방식은 재현 가능한 표시 합성을 만들지만 계절 대표값이나 중앙값 합성은 아니다.

### 2.3 두 유효율의 차이

- `display_clear_pct`: 216m 표시 격자에서 첫 청명 픽셀로 채워진 비율
- `coverage_audit_valid_pct`: 기존 `EPSG:6933` 100m 감사에서 동년 유효 장면의 합집합 비율

2020 Sentinel-2는 각각 81.32%와 88.46%, Landsat은 85.56%와 91.11%다. 격자·합성 규칙이 달라 두 값을 직접 같은 지표로 비교하지 않는다. 두 비율 모두 입력자료 품질이며 분류 독립 정확도는 별도 Gate다.

차이가 큰 예로 2022 Landsat 승인 장면 2개의 216m 표시 청명률은 29.58%이고, 기존 자료를 포함한 100m 연차 피복 감사 유효률은 80.20%다. 앞의 값은 현재 승인 배치의 화면 합성, 뒤의 값은 연차 감사 입력 전체의 공간 합집합을 나타낸다.

### 2.4 공통 레이어 계약

공통 트리는 영상 조합과 지도 중첩을 분리한다.

- Sentinel-2 영상 5개: 자연색, 컬러 적외선, NDVI, NDWI, NBR
- Sentinel-2 중첩 4개: Esri 10m 토지피복 `#24844f`, 변화탐지 `#f22080`, QA `#9a79bb`, 행정경계 `#4e7ea1`
- Landsat 영상 7개: Natural Color, Agriculture, Urban, SWIR, NDVI, NDMI, MNDWI
- Landsat 중첩 1개: NDVI 변화 `#db5d37`

반텐과 서자바의 DOM 이름·순서·색상을 같게 유지해 지역을 바꿔도 같은 조작법을 쓴다. Sentinel-2에서 함께 보이는 Esri 주제 클래스 범례 8개도 두 지역이 동일하다.

## 3. 코드와 데이터 동작

```mermaid
flowchart LR
    A[승인 배치\nS2 64장면·Landsat 18장면] --> B[원본 byte·SHA·scene ID 검증]
    B --> C[원본 SCL 또는\nQA_PIXEL·QA_RADSAT 판정]
    B --> D[반사도 overview 읽기]
    C --> E[연차 청명 첫 픽셀 합성]
    D --> E
    E --> F[216m Web Mercator\nPNG 84개·SHA pin]
    F --> G[/api/lcluc/province-optical/region]
    G --> H[기존 LCLUC 지도\nSwipe·지수·품질·다운로드]
```

| 구성요소 | 역할 |
|---|---|
| `services/lcluc/westjava_optical_display.py` | 배치·장면·자산 pin을 검증하고 원본 QA와 반사도를 분리해 연차 첫 청명 픽셀 합성 및 84개 PNG를 발행한다. |
| `services/lcluc/province_optical_contract.py` | 주별 index 경로, 공통 스키마, Sentinel-2 6개 발행 layer와 Landsat 8개 발행 layer를 고정한다. |
| `services/api/lcluc_province_optical.py` | `/api/lcluc/province-optical/{region}` 목록·영상·변화 API를 제공하고 경계·bounds·pin을 검사한다. 서자바 구 API도 호환 유지한다. |
| `frontend/src/LclucOpticalLayerTree.tsx` | 영상 radio와 중첩 switch의 공통 DOM 구조·순서를 제공한다. |
| `frontend/src/LclucSentinelExplorer.tsx` | Sentinel-2 영상 5개·중첩 4개와 Esri 범례를 공통 트리에 연결한다. |
| `frontend/src/LclucLandsatExplorer.tsx` | Landsat 영상 7개·NDVI 변화 중첩 1개를 같은 트리에 연결한다. |
| `frontend/src/ModelAnalysisWorkspace.tsx` | 지역·센서·연도 선택, 두 pane, 원본 날짜·ID, 다운로드, Esri 복귀와 미발행 fallback을 연결한다. |

## 4. 시험 증거

| 상태 | 확인 내용 | 근거 |
|---|---|---|
| `VERIFIED_REAL` | Sentinel-2 64장면·6년·PNG 36개와 Landsat 18장면·6년·PNG 48개, 총 84개 파일 SHA 확인 | `evidence/lcluc/westjava-optical-api-20261218.json` |
| `VERIFIED_REAL` | 216m 표시 격자, 연도별 batch SHA, 장면 수, 표시 청명률, 100m 감사 유효률을 API에서 대조 | 같은 API 증거 |
| `VERIFIED_REAL` | 5280에서 S2 2020→2025 자연색·CIR·NDVI·QA와 Landsat 2021→2024 Natural·SWIR·MNDWI 전환 확인 | `evidence/lcluc/westjava-optical-browser-20261218.json` |
| `VERIFIED_REAL` | 2020 장면 날짜·ID·표시 유효율, 다운로드 링크와 Esri 연차 지도 복귀 확인 | 같은 브라우저 증거 |
| `VERIFIED_REAL` | 선택한 14개 영상 경로 HTTP 200, 좌우 지도 canvas 2개, 2022 Landsat 표시 29.58%와 100m 감사 80.20%의 의미 분리 | 두 최종 증거 |
| `VERIFIED_REAL` | 기존 100m 피복 감사값을 화면 표시 합성과 분리해 노출 | API·브라우저 증거 |
| `VERIFIED_REAL` | 반텐·서자바의 Sentinel-2 5영상·4중첩, Landsat 7영상·1중첩의 DOM 이름·순서·색상 및 Sentinel Esri 범례 8개 일치 | `evidence/lcluc/province-optical-standard-20261222.json` |
| `VERIFIED_REAL` | 두 지역 S2 2021→2024 컬러 적외선+토지피복·변화·QA, Landsat 2022→2025 NDMI+NDVI 변화 실제 클릭 | 같은 공통 증거 |
| `VERIFIED_REAL` | 연차 PNG 84개와 변화 PNG 30개의 API bytes·SHA-256 일치, 동자바 미발행 시 연차 토지피복 유지 | 같은 공통 증거 |
| `TESTED_SYNTHETIC` | 새 주 동자바의 공통 manifest·경계 일치·infrared alias·thumbnail·변화·404/409 계약과 프런트 build, pytest 5건 통과 | 공통 계약 시험 |
| `BLOCKED` | 실제 동자바 Sentinel-2·Landsat 연차 영상 발행 | 동자바 광학 index·원본 발행 없음 |
| `BLOCKED` | 영상 표시를 이용한 독립 과학 정확도와 운영 판독 승인 | 승인 동년 독립 라벨 미등록 |

## 5. 발표 스크립트

### 1분

“반텐의 Sentinel-2·Landsat 레이어 구조를 공통 계약으로 만들고 서자바에 같은 이름·순서·중첩 색상을 적용했습니다. 두 지역에서 Sentinel-2 5영상·4중첩과 Landsat 7영상·1중첩을 실제 클릭했고, 서자바 승인 원본 82장면에서 만든 연차 PNG 84개와 변화 PNG 30개의 해시를 확인했습니다. 표시 영상은 216m, 피복 감사는 100m이며 Esri 변화 분석과 독립 정확도도 별도 결과입니다. 동자바 계약은 합성 시험을 통과했지만 실제 영상은 아직 발행되지 않아 연차 토지피복 화면을 유지합니다.”

### 5분 핵심 순서

1. 승인된 S2 64장면·Landsat 18장면의 batch와 자산 SHA를 고정한다.
2. S2 SCL, Landsat `QA_PIXEL`·`QA_RADSAT`를 원본 픽셀에서 판정한다.
3. 반사도 overview를 216m Web Mercator 화면 격자에 `nearest`로 연결한다.
4. 같은 연도의 아직 비어 있는 위치에 첫 청명 픽셀만 채운다.
5. S2 6종×6년과 Landsat 8종×6년, 총 84개 PNG의 SHA를 검증한다.
6. 반텐·서자바에서 S2 5영상·4중첩, Landsat 7영상·1중첩의 DOM 순서와 색상을 확인한다.
7. S2 2021→2024 컬러 적외선과 3중첩, Landsat 2022→2025 NDMI·NDVI 변화를 실제 클릭한다.
8. 실제 지도에서 장면 정보·다운로드·Esri 복귀와 동자바 미발행 fallback을 확인한다.
9. 표시 청명률과 100m 연차 피복 감사 유효률의 격자·산식 차이를 설명한다.
10. 광학 영상 표시, Esri 연차 변화 분석, 독립 정확도를 별도 Gate로 유지한다.

## 6. Q&A

### Q1. 216m PNG가 원본 Sentinel-2 10m 영상인가요?

PNG는 빠른 브라우저 표시용 Web Mercator 영상이다. 원본 S2 10m·20m와 Landsat 30m 자료와 그 SHA는 별도로 보존한다.

### Q2. 표시 청명률과 100m 유효피복률이 왜 다른가요?

표시 청명률은 216m 첫 청명 픽셀 합성이고, 유효피복률은 100m 등면적 격자에서 동년 유효 장면을 합집합한 감사값이다. 격자와 합성 규칙이 달라 각각의 목적에 맞춰 사용한다.

### Q3. `nearest`를 쓰면 QA도 피라미드에서 읽나요?

반사도 화면 피라미드는 `nearest`로 읽고 QA 판정은 원본 SCL·`QA_PIXEL`·`QA_RADSAT`에서 수행한다. QA와 반사도 표시 경로를 분리했다.

### Q4. 광학 Swipe로 토지피복 변화면적을 계산하나요?

광학 Swipe는 관측영상·지수·품질을 비교한다. 클래스 면적과 전환행렬은 별도 Esri v003 10m 연차 분석에서 계산한다.

### Q5. 이 영상으로 독립 정확도가 산출됐나요?

이번 Gate는 원본·QA·화면 연결과 재현성을 검증했다. 독립 정확도에는 승인 동년 참조, 표본 설계, 판독자와 검토자 확정이 추가로 필요하다.

### Q6. 반텐과 서자바의 레이어 순서가 같은가요?

같다. Sentinel-2는 5개 영상 뒤 4개 중첩, Landsat은 7개 영상 뒤 NDVI 변화 중첩을 같은 DOM 이름·순서·색상으로 제공한다. Sentinel-2의 Esri 클래스 범례 8개도 동일하다.

### Q7. 새 지역은 어느 API로 연결하나요?

공통 경로 `/api/lcluc/province-optical/{region}`을 사용한다. 기존 서자바 `/api/lcluc/west-java-province/optical` 경로도 호환 유지한다.

### Q8. 동자바에서도 광학 영상이 표시되나요?

공통 계약은 합성 manifest로 `TESTED_SYNTHETIC` 상태다. 실제 동자바 광학자료는 미발행이므로 화면은 기존 연차 토지피복을 유지한다.
