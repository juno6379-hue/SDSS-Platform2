# 공간분석 API와 품질 계약

OpenAPI는 FastAPI `/openapi.json`에서 확인한다. 실행 엔진은 등록된 입력만 받으며 SQL·파일 경로·URL은 입력 스키마에 없다.

| 메서드와 경로 | 역할 |
| --- | --- |
| GET `/api/v1/spatial/operations` | 연산 레지스트리 및 주제별 가용성 |
| GET `/api/v1/spatial/layers` | 현재 기관의 분석 레이어와 고정 ID·SHA-256 |
| GET `/api/v1/spatial/layers/{id}/geometry`, `/preview` | 경계 미리보기 또는 등록된 연차 PNG |
| POST `/api/v1/spatial/validate` | 구조·버전·입력 유형·기간 검사 |
| POST `/api/v1/spatial/geollm/plan` | 3개 언어의 제한된 자료·연산 해석과 확인용 계획 |
| POST / GET `/api/v1/spatial/jobs` | 비동기 등록 HTTP 202, 최근 작업 20건 조회 |
| GET `/api/v1/spatial/jobs/{id}` | 단계, 결과 ID, 오류, 타임스탬프 |
| POST `/api/v1/spatial/jobs/{id}/cancel`, `/resume` | 취소, 중단 후 같은 ID 재개 |
| GET `/api/v1/spatial/results/{id}` | 같은 ID로 계획·지표·속성·지도·검토·계보 확인 |
| GET `/api/v1/spatial/results/{id}/exports/{format}` | 실제 SHA-256 검사를 거친 결과 파일 |

`Authorization: Bearer …`는 등록부의 기관 조회 키다. 쓰기 엔드포인트는 `X-SDSS-WebGIS-Operator`와 `SDSS_WEBGIS_EXECUTION_ENV=staging`을 요구한다. 실행 키는 `SDSS_WEBGIS_OPERATOR_TOKEN`을 우선 사용한다. 기존 Staging의 `SDSS_DATAHUB_OPERATOR_TOKEN`도 지원한다. 브라우저는 키를 메모리에 유지한다. 기관 권한 로우 정책과 기존 loopback 권한을 재사용한다.

입력은 `operation`, `a`와 `aoi`의 `id`, `asset_sha256`을 받는다. 이항 연산에서는 같은 형식의 `b`가 추가된다. Buffer는 정수 `distance_m`을 1~5,000m로 제한한다. 권한 403, 존재하지 않는 작업·결과·파일 404, 종료 작업 재개 409, 자료·유형·연도·단위 문제 422, 기관 동시 상태 3건 초과 시 429, 저장소·기능 설정 문제 503을 반환한다.

## 연산과 검사

- PostGIS 교집합, Clip, Union, 차집합, Buffer, Dissolve, 공간조인, 면적·둘레를 사용한다. 반텐에 등록된 폴리곤을 입력으로 받아 AOI로 자른다. Buffer는 EPSG:32748에서 계산하고, 면적은 EPSG:6933에서 ha로 산정한다. 둘레는 WGS84 회전타원체 기준 m다. Union은 두 입력 영역을 병합한다. 공간 조인은 선택한 두 폴리곤이 접하는지 검사하고 ID와 불리언을 반환한다.
- BIG 표준 자료의 승인된 QC 영수증에 따라 수평 분석에서 Z를 제거한다. 형상을 임의 보정하지 않는다. 계산과 GeoJSON 내보내기에는 원래 정밀도를 사용한다. 지도 도형은 표시용 25m 단순화다.
- Esri 2020~2025년 유일 양식은 EPSG:6933의 10m 분류 격자다. 동일한 CRS·픽셀 격자·자료 유형이 확인된 쌍을 비교한다. 경계에 픽셀 중심이 포함되고 두 연도 모두 유효한 위치를 100m²씩 집계한다. NoData 0과 구름 10은 제외한다. 미지 코드는 실패로 처리하고, 눈·얼음은 유효 클래스 목록에 남겨 관측 0과 결측을 구분한다.
- 반텐 주 전체의 클래스 면적·전이행렬은 Data Lake에 고정된 기존 정량 감사 파일과 비교한다. 총량과 셀 최대 차이를 저장한다. 불일치 시 결과에 `REFERENCE_DISCREPANCY`를 표시한다. 동일 제품 감사 대조와 독립 정확도 검증은 별개다.
- Landsat 표준의 30m EPSG:32648, NoData -9999, 온도 °C, 불확실성 K를 고정한다. QA로 제거된 픽셀은 포함하지 않는다. 표본과 AOI가 교차하는 격자의 결과다. 예시 84,430개의 유효 픽셀을 반텐 전역 지표온도로 해석할 수 없다.
- PNG는 탐색용이다. 래스터의 지도 미리보기는 제한된 해상도에서 표현한다. 분석 결과의 면적은 native 격자에서 계산한다.

## 이력과 재개

`QUEUED → RUNNING → SUCCEEDED | FAILED | CANCELLED` 이벤트를 기관 계보에 기록한다. PostgreSQL advisory lock으로 같은 작업 ID의 동시 실행을 차단한다. 서버 중단 시 이력은 남고 명시적 재개는 같은 고정 입력으로 연산을 처음부터 다시 수행한다. 래스터에는 블록 단위 취소 확인이 있다. 진행 중 PostGIS 쿼리는 설정된 시간 제한까지 실행될 수 있으며 취소 작업은 결과를 등록하지 않는다. 재기동 후 자동 디스패치 및 픽셀 체크포인트는 후속 개발 항목이다.
