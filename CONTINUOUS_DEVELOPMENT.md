# SDSS-Platform2 지속 개발 원장

## 데이터 카탈로그 세부 검색

- VERIFIED_REAL. 기존 카탈로그에 출처·규격·검수·활용 상태 12개 세부 조건을 추가했다. 5280에서 기관 자료 63건을 기준으로 필터와 건수를 대조하고 반텐·QA 조합, 영수증 ID 검색, CSV와 상세, 1440px·390px 화면을 확인했다. [검색 계약](docs/data/CATALOG_DATASET_REGISTRY.md) · [5280 검증](evidence/datahub/catalog-advanced-search-5280.json)

## 대시보드 기관 모델·Job·주제도 연동

- VERIFIED_REAL. 모델 이력 API를 복구하고 PostgreSQL의 후보 5건과 기관 비공개 반텐 RF 실험 9건을 구분했다. 후보별 학습 Dataset·검증 참조·분할 근거와 기관 카탈로그 상세를 연결했다.
- VERIFIED_REAL. DataHub와 서자바 영수증의 수집 14건, 입고·GEE 전처리 20건, Lifecycle 학습 5건을 단계별로 조회한다. Data Lake의 주제도 14건을 기존 5280 대시보드에서 결과 ID별로 열어 지도·지표·출처·버전을 확인했다. [5280 클릭 검증](evidence/ui/dashboard-overview/dashboard-portfolio-5280.json) · [조회 계약과 범위](docs/data/DASHBOARD_PORTFOLIO.md)
- BLOCKED. 독립 정확도와 사람 승인 근거가 필요한 후보는 운영 미활성이다. 기관 실행 큐는 상태와 권한을 별도로 조회한다.

## 반텐 6대 주제도와 특화모델 검토

- VERIFIED_REAL. 승인된 보유 자료로 반텐 기관 비공개 지도 14개를 계산·등록했다. Esri 연차 변화·수목, CHIRPS 강수·ERA5 기온, MODIS NDVI, BIG 해안선, JRC 수체, Sentinel-1 VV 변화, MODIS 소실일, Landsat 지표온도와 MapBiomas 클래스 참조를 포함한다.
- VERIFIED_REAL. 기존 6개 모델 ID와 특화 카드 10개를 유지해 9개에 등록 지도를 연결했다. WebGIS·GeoLLM·Reports·RDTR은 동일한 Result ID를 사용한다. 5280 브라우저에서 6대 지도·특화 카드·보고서와 WebGIS 중첩을 확인했다. Kubernetes Pod 교체 뒤 14개 지도 자산 해시를 재검증했다. [5280 검증 기록](evidence/gee/banten/banten-thematic-browser-5280.json)
- BLOCKED. 공식 공간계획 및 승인 분석 결과가 필요한 정책 시나리오와 각 운영 모델은 독립 검증과 기관 승인 대기다. [주제도 기능과 범위](docs/data/BANTEN_THEMATIC_TOOLBOX.md)

## GEE Kubernetes One Map 원천과 B4 권한 재확인

- VERIFIED_REAL. Kubernetes의 GEE 검색과 지도에서 사용하던 고정 One Map GeoJSON을 런타임 이미지에 포함했다. 격리 Pod 교체 전후 동일 경계 SHA-256, 6개 주·129개 군·시, 기존 B4 Result ID를 조회했다. 배포용 프로젝트 설정을 제공한 뒤 검색은 경계 검사를 통과했으며 클러스터의 Earth Engine ADC가 필요한 상태다.
- BLOCKED. 10:37 KST의 작업자 ADC 검사에서 GCS 객체 권한 0개, 승인 경로 목록 403을 다시 확인했다. 10:39 KST 버킷 정책에는 객체 역할 바인딩 두 항목이 있었고 그 주체에 작업 계정이 없었다. 승인 배치 원격 제출·신규 전송·QC·등록은 0건이다. [통합 검수](docs/data/GEE_WORKSPACE_INTEGRATION.md) · [권한 검사](docs/data/BANTEN_GEE_B4_2022_EXPORT_PREFLIGHT.md)

## GEE 수집·처리 작업공간과 메뉴 통합

- B2/B6 기존 승인 원천 8종·10장면을 재검사했다. B3는 Landsat 동일 장면에서 6밴드·QA 픽셀 일치를 확인했다. B5의 동년 제품 차이는 약한 참조 일치도로 기록한다.
- 기존 카탈로그에 GEE 7개 탭을 연결했다. 화면에서 실장면 검색 1건, 검수된 입력의 Processor 계획 조회, 수집 승인 패널, WebGIS 지도 중첩, GeoLLM 3개 언어, Reports·RDTR 링크와 Dashboard·Toolbox·MLOps 기관 Dataset 인계 경로를 확인했다. 격리 Kubernetes Pod 교체 뒤 같은 Result ID와 GeoTIFF 해시를 다시 읽었다.
- 반텐 B4는 09:23 KST 재확인에서도 GCS 객체 목록 403이다. 새 원격 제출·전송·QC·등록은 0건이다. 지역 확대, 독립 검증, 운영 승인·D1–D21은 해당 근거가 필요한 상태다. [명령서 검수 및 통합 상태](docs/data/GEE_WORKSPACE_INTEGRATION.md)

## 반텐 2022년 B4 작업자 ADC 복구와 GCS 재검증

- VERIFIED_REAL. 기존 ADC로 작업 계정 토큰 발급이 성공했다. Earth Engine 작업 목록과 승인 장면 메타데이터를 읽었으며, 현재 버전에서 기존 두 창·4작업·4,897,064바이트 범위와 One Map 경계가 일치했다.
- BLOCKED. 실제 작업자에게 GCS 객체 생성·읽기·목록 권한이 반환되지 않았고, 지정 prefix 목록에 403이 발생했다. 기존 5280 지도와 100m 유효 568,457셀·공백 367,134셀, GeoTIFF 해시와 계보를 재확인했다. 신규 Export·QC·등록은 대기 상태다. [단계별 판정](docs/data/BANTEN_GEE_B4_2022_EXPORT_PREFLIGHT.md#작업자-토큰-복구-후-gcs-재검증)

## 반텐 2022년 B4 ADC·권한 재검증

- VERIFIED_REAL. 사용자 ADC 원계정 토큰, 작업 계정 활성 상태·Earth Engine 프로젝트 역할, GCS 공개 차단·Uniform access를 확인했다. 두 창의 공급자 버전·격자를 확인해 비활성 계획을 만들었고 각 2,448,532바이트가 승인 총량과 일치했다.
- BLOCKED. 서비스 계정 대행 권한이 403이고 버킷 정책에 작업 계정의 객체 생성·조회 역할 직접 부여가 없다. 5280의 기존 유효 568,457셀·공백 367,134셀과 지도·GeoTIFF 해시를 재확인했다. 이번 Export·신규 QC·등록은 대기 상태다. [단계별 판정](docs/data/BANTEN_GEE_B4_2022_EXPORT_PREFLIGHT.md#adc-설정-후-재점검)

## 반텐 2022년 B4 Export 승인과 사전검증

- VERIFIED_REAL. 사용자 승인 2창·4작업·4,897,064바이트를 고정했다. 공급자 장면·원천 격자와 5280의 기존 One Map 100m 검토 결과를 다시 확인했다. 2022년 유효 568,457셀, 잔여 공백 367,134셀이다.
- BLOCKED. 공급자 수정 시각 변경, 작업자 ADC와 승인 GCS 버킷·prefix 미설정, 클라우드 권한 확인 403으로 제출 전 멈췄다. 동일 범위로 갱신한 검토안을 로컬 작업공간에 보존했다. Export·수신·QC·등록은 0건이며 신규 개선량은 미측정이다. [B4 단계와 해제 조건](docs/data/BANTEN_GEE_B4_2022_EXPORT_PREFLIGHT.md)

## 반텐 B3 동일 장면과 B4 100m 전역 공백

- VERIFIED_REAL. B3/GEE-12의 Sentinel‑2 2022년 동일 생산본은 공통 유효 15셀에서 6밴드 편향·RMSE 0, SCL 16/16이다. Landsat GEE-13은 동일 개정본 확인 뒤 원본 HTTP 403으로 픽셀 비교가 차단됐다.
- VERIFIED_REAL. B4/GEE-17의 같은 One Map 100m 전역 감사에서 2021/2022/2025 유효 셀이 0/8,752/3개 증가했다. 세 연도 모두 유효 피복률 목표 80% 미달이며 기존 연차 반사도 합성 발행본은 교체하지 않았다.
- VERIFIED_REAL. 기관 비공개 Result 4건의 자산 21개를 해시로 다시 확인했다. 5280의 카탈로그·LCLUC에서 세 연도 전후 지도·수치·GeoTIFF, B3 비교 및 기관 세션 격리를 클릭 재검증했다. [5280 검증 기록](evidence/gee/banten/b3-b4-browser-5280.json)
- PLANNED. §4.2·§6.1의 2022년 첫 2창·4작업 1회 전송 상한은 4,897,064바이트다. GEE Export·GCS 실전 이관은 승인 대기다. [단계별 판정·API·UI 검증](docs/data/BANTEN_GEE_B3_B4_ACCEPTANCE.md)

## 반텐 GEE Processor와 모델 입력 검토

- VERIFIED_REAL. 2022년 반텐 Sentinel‑2·Landsat의 기존 원천 표본으로 센서별 30m/100m 전처리 4건을 수행했다. 100m 공백 적격 8,752·349셀을 재현했고, Staging Data Lake 비공개 Result 4건의 산출물 152개를 해시로 확인했다. 5364의 기존 UI가 같은 Dataset·Job·Result를 읽으며 6대 모델 입력 Gate를 검증했다. [검수와 근거](docs/data/GEE_COLLECTOR_PROCESSOR_ACCEPTANCE.md)
- TESTED_SYNTHETIC. GEE Batch Export의 제출·취소·재개, generation·CRC32C·SHA 검증과 단일 센서 별도 승인 및 paired 품질 Gate를 시험했다. BLOCKED. 실제 원격 Export 승인·GCS 정책, 일부 동일 장면 STAC 원본, 전역 연차 합성 확장, 독립 검증자료·사람 승인, 공식 D1~D21 정의 대기. [원격 전송 경계](docs/data/GEE_BATCH_EXPORT_QUARANTINE.md)

## 반텐 수집 데이터 연계

- VERIFIED_REAL. 반텐 공통 수집기의 비공개 등록 데이터를 대시보드·카탈로그·GeoAI Toolbox·Model & MLOps에서 같은 Dataset ID로 조회한다. 기존 WebGIS·GeoLLM·Reports / RDTR에서 입력자료 근거로 참조한다. 5280에서 실제 승인 세션, 계보·QC 및 비공개 상태 분리를 확인했다. [운영 계약](docs/data/BANTEN_GEE_WORKSPACE_HANDOFF.md) · [검증](evidence/datahub/banten-gee/cross-workspace-5280.json)

## 반텐 WebGIS 공간분석 실증

- VERIFIED_REAL. 기존 5280 WebGIS에 기관 레이어·지도·도구·결과를 연동하고 PostGIS·GDAL/Rasterio 연산 12개를 Docker에서 시험했다. PostgreSQL과 SeaweedFS의 동일 결과 ID를 Reports·GeoLLM·RDTR 검토에서 읽는다. Esri 2020→2025 변경 면적 78,998.91ha와 기준 행렬 64셀 일치를 확인했다.
- VERIFIED_REAL. Kubernetes Staging에서 동일 결과의 GeoJSON과 결과 해시가 Pod 교체 후 보존됐고, 브라우저 지도·수치·출처·버전·보고서의 Docker 5280 일치를 확인했다. [검증 근거](evidence/webgis/staging/kubernetes.json)
- BLOCKED. 공식 산림·보호구역, 위험·노출 및 RDTR 자료 미확보와 독립 검증·기관 승인 대기를 기록했다. [실증·운영 인계](docs/webgis/BANTEN_PILOT_TESTS_AND_RUNBOOK.md)

## 카탈로그 기관 등록부·활용 화면 연결

- `VERIFIED_REAL` 5280 인증 기관 등록부 22건을 대시보드와 카탈로그에서 조회했다. 반텐 Landsat ST 검색·CSV·상세·수집 영수증과 인증 계보를 열고, 같은 Dataset 선택으로 모델 Workspace와 WebGIS에 이동했다. 데이터 접근 권한과 작업 승인은 기존 API에서 검증한다. [사용 및 검증 기록](docs/data/CATALOG_DATASET_REGISTRY.md)

## First Group 통합 현황판과 LCLUC Workspace 복구

- `VERIFIED_REAL` 5280에서 6개 주 지도, One Map 군·시 129개, 기관 등록부 22건, 반텐·서자바 7개 분석 탭과 반텐 보고서·CSV를 확인했다. [통합 화면 증거](docs/ui/WORKSPACES_5280.md)

## 2026-12-30 인증 카탈로그 5280 반영

- `VERIFIED_REAL` 5292에서 검증한 카탈로그 API·웹을 기존 5280 작업 원장 및 역할에 연결했다. 실제 6개 KPI·검색·CSV·상세·계보·수집 영수증을 클릭 대조했고 데스크톱·모바일 9개 화면 조건 및 기존 메뉴를 확인했다. [운영·검증 문서](docs/data/CATALOG_DATASET_REGISTRY.md) · [재검증 기록](evidence/datahub/catalog-kpi-5280-release.json)

## 2026-12-30 반텐 6개 연도 광학 수집·QA·학습

- Sentinel-2 승인 원본 224개와 Landsat 장면 24개를 재사용했다. 동일 Landsat 장면의 미보유 포화 QA 8개 1,785,182바이트를 확인해 확보했다.
- 반텐 2020~2025 광학 합성 12개를 One Map 100m 등면적 격자에서 분석했다. Sentinel-2 2021·2022·2025 유효 피복이 80% 미만이라 학습을 차단했다.
- VERIFIED_REAL · Staging 비공개 데이터셋 12건, 2025 원본 67개, 약한 참조 RF 후보 9개를 등록했다. PostGIS 데이터셋·모델과 5280의 조회를 확인했다.
- 기존 5280 Data Catalog 및 반텐 LCLUC 스와이프와 광학 미리보기를 확인했다. 약한 참조 RF 결과의 운영 배포는 독립 검증과 사람 승인 대기다. [운영·검증 기록](docs/data/BANTEN_OPTICAL_INTAKE_VERIFICATION.md).

## 2026-12-30 반텐 DataHub 수집 v2

- 원본 프롬프트를 기준으로 STAC·ArcGIS REST·WFS·OGC API 검색, 승인 워커, 공유 Data Lake 등록, 기존 Data Catalog 상태 조회를 연결했다.
- VERIFIED_REAL · 반텐 BIG 군·시 8건 원본·표준화·QC와 Staging PostGIS 및 SeaweedFS 읽기·해시 대조를 완료했다. Sentinel-1·2 및 Landsat SR·ST는 검색 응답을 실증했다.
- 남은 조건 · Kemendagri 코드, DEMNAS 수직 기준, SAR·Sentinel-3의 원본·품질, 새 광학 원본의 합성과 학습, 기관 운영 승인. [구현·운영·검수 기록](docs/data/BANTEN_DATAHUB_COLLECTION_V2.md).


## 2026-12-22 반텐 기준 레이어 선택 창·범례 공통화

- `VERIFIED_REAL` 스테이징 5280에서 반텐과 서자바가 같은 센서 선택 창을 사용한다. 브라우저에서 Sentinel-2 영상 5개와 중첩 4개, Landsat 영상 7개와 중첩 1개의 순서·이름·중첩 색상, Esri 참조 8개 이름·색상을 대조했다. 두 주의 Sentinel-2 2021→2024 컬러 적외선과 토지피복·변화·품질 중첩, Landsat 2022→2025 NDMI와 NDVI 변화 중첩을 조작했다. 서자바 관측 품질 카드에 기존 100m 감사 값도 표시된다.
- `VERIFIED_REAL` 서자바 연차 PNG 84개, 변화 PNG 30개의 SHA-256을 5280에서 대조했다. 주별 위성영상 API와 기존 서자바 API를 함께 제공한다. 위성영상 미발행 동자바의 연차 Esri 화면 표시를 확인했다. `TESTED_SYNTHETIC` 동자바 가상 발행본으로 공통 레이어 조회·썸네일·경계 불일치 차단을 시험했다. 프런트 빌드와 API 회귀시험 5건이 통과했다. [검증 기록](evidence/lcluc/province-optical-standard-20261222.json) · [API와 발행 절차](docs/lcluc/INDONESIA_EXPLORER.md#주별-위성영상-레이어와-반텐-공통-범례)

## 2026-12-22 LCLUC 스테이징 재가동

- `VERIFIED_REAL` Docker 엔진 기동 후 기존 5280 API·웹 컨테이너와 스테이징 PostgreSQL을 재시작했다. 스테이징 볼륨에 빠진 기존 반텐 지도·분석 산출물과 고정 One Map 경계 파일을 작업 디렉터리에서 복사했다. API 상태, 경계·반텐 통계·서자바 위성영상 인덱스와 두 주의 2020·2025 Esri PNG 요청이 모두 HTTP 200이었다. 브라우저에서 두 주의 2020→2025 스와이프 지도와 행정경계 표시를 확인했다.

## 2026-12-18 서자바 Sentinel-2·Landsat 연차 지도

- `VERIFIED_REAL` 서자바 승인 원본 Sentinel-2 64장면 및 Landsat 18장면에서 2020~2025년 색상 조합·분광지수·QA 마스크 PNG 84개를 발행했다. 스테이징 5280에서 파일 크기·해시 및 이미지 응답을 확인했다. 표시 격자 216m와 기존 100m 유효 피복 감사 값을 구분한다. [API 검증](evidence/lcluc/westjava-optical-api-20261218.json)
- `VERIFIED_REAL` 기존 서자바 지도 범례에서 센서, 영상 조합과 연도를 바꾸고, 장면 날짜·QA·PNG 링크 및 Esri 카드 복귀를 확인했다. 선택 영상 PNG 14경로의 브라우저 응답은 모두 HTTP 200이었다. [화면 검증](evidence/lcluc/westjava-optical-browser-20261218.json) · [운영·사용법](docs/lcluc/INDONESIA_EXPLORER.md#주별-위성영상-레이어와-반텐-공통-범례)

## 2026-12-18 서자바주 연차 토지피복 통계와 보고서

- `VERIFIED_REAL` Esri 원본 12개와 One Map 경계를 고정해 EPSG:6933 10m 격자의 370,530,354픽셀을 집계했다. 6개년 클래스별 면적, 연도쌍 15개의 전환행렬·변화지도·핫스팟을 발행했다. 2020→2025 공통 유효 3,673,842.06ha와 변화 405,157.56ha(11.03%)를 대조했다. 2020 기존 집계와 클래스별 최대 차이는 3.82ha였다. 독립 정확도는 미측정이고 사업통계용 경계 승인은 대기 중이다. [API·무결성 검증](evidence/lcluc/westjava-esri-statistics-api-20261218.json)
- `VERIFIED_REAL` Docker 스테이징 5280에서 서자바주와 반텐주의 연차 범례 9개 이름·색상을 대조했다. 서자바주의 연도 전환, 지표·주요 전이·출처, 6년 면적 차트·표, 전환행렬, 변화 탐지, 20개 핫스팟, HTML·JSON·CSV 보고서 링크를 확인했다. [브라우저 검증](evidence/lcluc/westjava-esri-statistics-browser-20261218.json) · [운영·사용법](docs/lcluc/INDONESIA_EXPLORER.md#서자바주-전체-토지피복-통계)

## 2026-12-18 LCLUC 6개 주 연차 지도

- `VERIFIED_REAL` 기존 스와이프 화면에서 등록 분석 결과와 연차 지도 조회를 분리했다. 로컬 Esri / Impact Observatory v003 원본 COG 42개와 고정 One Map 경계의 해시를 대조하고 6개 주의 2020~2025년 지도 36장을 생성했다. [생성·API·운영 인계](docs/lcluc/INDONESIA_EXPLORER.md#6개-주-연차-스와이프)
- `VERIFIED_REAL` Docker 스테이징 5280에 API와 UI를 적용하고 각 주의 2020→2025, 2021→2022, 2023→2024 선택을 실제 화면에서 확인했다. 비교 18건에서 양쪽 지도 표시를 확인했고 브라우저의 연차 PNG 36개 요청과 API의 원본 기반 PNG 해시를 대조했다. [브라우저 검증](evidence/lcluc/province-esri-display-browser-20261218.json) · [API 무결성 검증](evidence/lcluc/province-esri-display-api-20261218.json)

## 2026-11-28 2025 서자바 Landsat 재수신과 스테이징 확인

- `VERIFIED_REAL` 20:31 KST에 2025 기존 3장면 1,507,487,085바이트 재수신을 검증했다. `QA_RADSAT` 3개를 포함한 원본 해시 24쌍과 기존 공유 원장 해시가 일치했다. 30m 모자이크와 RF 재학습 및 시험·검증의 분류도·신뢰도 해시가 재현됐다. 동년 Esri 약한 참조 일치도는 50.34%와 27.83%다. [재수신·평가 기록](docs/data/WESTJAVA_NATIVE_COLLECTION_RUN.md#2026-11-28-2025-landsat-재수신-검증)
- `VERIFIED_REAL` Staging 5280과 입고 워커가 구동 중이며 기존 브라우저에서 등록 후보와 이력 4건을 확인했다. 재수신 결과는 격리 보관한다. `BLOCKED` 독립 검증과 사람 승인 전까지 운영 배포를 차단한다.

## 2026-11-27 LCLUC 정확도 검증 실행 명세 보완

- 마스터 프롬프트에 현행 반텐 증거, 결과 ID 연결, 등면적 층화 확률표본, 독립 판독과 가중 면적·CI 검산, 승인 분리 및 저장소 장애 시험을 반영했다. 실제 독립 평가의 완료 상태는 종전 증거를 따른다. [개정 명세](SDSS_Platform2_CODEX_Accuracy_Validation_Master_Prompt.md)

## 2026-11-27 STEP 04 GeoLLM 저장소 어댑터

- `VERIFIED_REAL` 명시적 `lake`와 `local` 모드를 적용했다. 최종 Compose·kind API 13건과 지도 해시가 일치했다. Compose에서 동일 로컬 원본을 연결한 채 PostgreSQL·SeaweedFS를 각각 끊었을 때 세 언어의 GIS·RAG가 차단됐다. 초기화 실패 후 백그라운드 재시도 회귀를 포함한 단위·계약 시험 18건을 통과했다. [저장소 모드와 증거](docs/lcluc/GEOLLM_QUERY.md#step-04-geollm-저장소-모드)

## 2026-11-27 STEP 03 반텐 GeoLLM Staging 전환

- `VERIFIED_REAL` 릴리스 `banten-geollm-20261127-v1`의 데이터셋 4개·SeaweedFS 파일 바인딩 47개를 등록했다. 반텐 고정 통계는 PostgreSQL, 경계는 PostGIS, Esri 지도는 SeaweedFS 원본과 파생 자료에서 읽는다.
- `VERIFIED_REAL` LANDY 14건의 본문 286개를 실제 다국어 E5-base 임베딩으로 등록했다. Compose·kind의 기존 Edge 화면에서 세 언어 RAG 및 GIS의 수치·지도·출처·제품 버전을 확인했다. 양 환경 API 응답 13건과 해당 지도 해시가 같고, kind는 로컬 원본·정제·증거 볼륨 없이 검증했다. [Staging 릴리스 계약과 근거](docs/lcluc/GEOLLM_QUERY.md#step-03-반텐-geollm-staging-릴리스)

## 2026-11-27 STEP 02 Staging 저장소 접속 설정

- `VERIFIED_REAL` Compose 5280의 로컬 환경 파일과 kind 5281의 Secret·Service로 같은 Staging DB와 비공개 버킷을 조회했다. 반텐 경계 원본의 SHA-256이 일치했고 무인증 API와 무서명 객체는 403이었다. [Staging 접속 설정](docs/architecture/PRODUCTION_STORAGE.md#2026-11-27-step-02-staging-접속-설정)

## 2026-11-27 GeoLLM 반텐 질의응답

- `VERIFIED_REAL` 기존 GeoLLM Assistant에 문서 RAG와 반텐 정량 GIS를 연결했다. MapBiomas 면적·산림 총전환·순변화·전이 및 Esri 면적·전이 응답에 단위와 제품·버전·출처를 표시한다. 정량 단독 질의는 RAG를 호출하지 않는다. [질의 계약](docs/lcluc/GEOLLM_QUERY.md)
- `BLOCKED` MapBiomas 4.1 분류·전이 위치 지도, 산림부 기준 지도와 공간 중첩은 해당 원본 접수가 필요하다. MapBiomas 발행 통계에는 One Map/BIG의 위치 참고 경계를 표시하고 Esri에는 질의한 전이 지도도 표시한다. [검증 기록](artifacts/lcluc/geollm-edge.log)
- `VERIFIED_REAL` 기본 Dockerfile에 `libexpat1`을 포함해 Compose 5180과 로컬 kind 5181에서 다시 구동했다. 두 환경에서 실자료 Data Lake와 세 언어 Edge 시험, API 응답 10건 및 지도 해시 대조를 통과했다. [기본 이미지 재검증](docs/lcluc/GEOLLM_QUERY.md#기본-이미지-재검증)
- `VERIFIED_REAL` `b471bb3`의 GeoLLM 소스를 Compose 5180과 로컬 kind 5181에서 실제 구동했다. 원본·증거는 읽기 전용, 정제 자료는 검증용 복사본을 연결했다. 두 환경의 Edge 3개 언어 시험과 JSON 10건·지도 자산 대조를 통과했다. `b471bb3` 기본 API 이미지는 두 환경에서 `libexpat.so.1` 누락으로 실패했고, 검증에는 `libexpat1`만 추가한 이미지를 사용했다. [배포 계약](docs/lcluc/GEOLLM_QUERY.md#docker와-kubernetes) · [교차 검증](artifacts/deploy/geollm-b471bb3/cross-environment.log)

## 2026-11-26 반텐 집계 재검토와 LANDY 자료 현황

- `VERIFIED_REAL` 반텐 제품 면적 화면은 Esri 원본 9클래스와 MapBiomas 발행 11클래스를 각각 표시한다. 이전 클래스 대응 차이 열은 제거했다. 2024년 Esri TIFF를 재집계해 경계 격자 935,602.88ha, 분류 유효 935,224.83ha·구름 378.05ha·NoData 0ha를 확인했다. [집계 계약](docs/lcluc/BANTEN_MAPBIOMAS_AREA_COMPARISON.md) · [Edge 실행](artifacts/lcluc/banten-native-area-edge.log)
- `BLOCKED` 인도네시아 산림부의 동년 23클래스 Penutupan Lahan을 공식 비교 기준으로 채택한다. 반텐 전역 원본·권한·버전 확인 이후 공통 경계·격자·분류표에서 다른 지도를 비교한다. 지도 일치도와 독립 정확도는 별도 증거로 기록한다.
- LANDY 문서 14건과 Collection 4.1 연차 면적·전이 시트가 포함된 XLSX를 보유한다. 반텐 35개년 11개 클래스 면적을 발행했다. 4.1 전이 시트는 연결 전이고 반텐 4.1 픽셀 자료는 미입고다. [문서·통계·공간 현황](docs/lcluc/MAPBIOMAS_GEOLLM_KNOWLEDGE.md#landy-자료-수집-현황)

## 2026-11-26 반텐 DeepLabv3+ 비교와 제품별 면적 대조

- `VERIFIED_REAL` 2020 반텐 Landsat과 Sentinel-2의 RF·Tiny U-Net·경량 DeepLabv3+를 센서별 동일 평가 표본으로 비교했다. DeepLabv3+의 Esri 약한 참조 일치도는 Landsat 67.76%, Sentinel-2 63.74%다. 기존 LCLUC 카드, GeoTIFF 6개와 Toolbox 전·후 시험을 검증했다. `BLOCKED` 독립 표본 평가와 전 연도 모델 운영 승인은 별도다. [모델 근거](docs/lcluc/BANTEN_MODEL_TRIALS.md)
- `VERIFIED_REAL` 기존 연차 레이어에 2020~2024 Esri·MapBiomas 발행 면적 조회를 연결했다. 최초 근사 대응 표는 같은 날짜의 반텐 집계 재검토에서 원본별 두 표로 교체했다. [현행 면적 계약](docs/lcluc/BANTEN_MAPBIOMAS_AREA_COMPARISON.md)

## 2026-11-26 반텐 실자료 모델·GeoLLM MapBiomas 지식

- `VERIFIED_REAL` 2020 반텐 Landsat과 동년 Esri에서 RF·Tiny U-Net을 동일 학습 표본과 72,391픽셀 공간 홀드아웃으로 비교했다. 약한 참조 일치도는 각각 71.42%, 66.34%다. [반텐 모델과 특화 분류 접수](docs/lcluc/BANTEN_MODEL_TRIALS.md)
- `VERIFIED_REAL` 같은 공간 필터에서 RF 71.42→75.09%, Tiny U-Net 66.34→66.49%를 확인했다. 2020→2025 Sentinel-2 Siamese 후보의 동일 64,658픽셀 변화 클래스 F1은 0.288265→0.288352다. Edge에서 비교표, Tiny U-Net 실행·Swipe, 변화 결과, 계층 통합 입력 차단을 확인했다. [클릭 시험](artifacts/lcluc/banten-models-knowledge-edge.log)
- `VERIFIED_REAL` MapBiomas 공식 원문 R01~R14를 취득했고 자료명·버전·페이지·SHA-256을 저장했다. P0 핵심 9건과 용어집·출처 지도·범례 구조화는 [GeoLLM 지식자료](docs/lcluc/MAPBIOMAS_GEOLLM_KNOWLEDGE.md)를 참조한다.
- `BLOCKED` 인도네시아 특화 모델은 승인된 동년 픽셀 라벨과 출력 레이어 접수가 필요하다. 기본 모델과 동년·동일 격자에 대한 계층 통합 계약과 우선순위 적용을 구현했다.

## 2026-11-26 반텐 LCLUC 후처리 및 품질관리

- `VERIFIED_REAL` GeoAI Toolbox의 독립 메뉴와 LCLUC 바로가기에서 2020년 반텐 Landsat RF 후보에 Spatial Filter를 적용했다. Edge로 전·후 Swipe, 보정 위치, 클래스 면적 증감, 약한 참조 비교, 파라미터·이력과 원본·후처리·보정 GeoTIFF 해시를 확인했다.
- `VERIFIED_REAL` 4픽셀·4방향 시험은 61,274픽셀을 보정했다. 같은 공간 홀드아웃 72,391픽셀에서 Esri 약한 참조 일치도는 71.42→75.36%다. `TESTED_SYNTHETIC` NoData·보호 클래스·연결 방향을 검사했다. `BLOCKED` 독립 정확도는 독립 표본이 필요하다. `PLANNED` 시간·결측·빈도·반복·계층 통합 도구를 구분해 표기했다. [공식 방법론과 구현·시험](docs/lcluc/POSTPROCESS_QUALITY.md)

## 2026-11-26 반텐 Landsat 장기 분석

- `VERIFIED_REAL` 반텐 Landsat C2 L2 보존 원본 2020~2025년 24장면에서 영상 조합 7종, 연차 선명 관측 수와 GeoTIFF를 발행했다. 2020~2022년과 2023~2025년 합성의 맑은 관측 1회 이상은 각각 97.86%, 99.82%다. 실제 Edge에서 지도 폭 886.95px와 레이어·ΔNDVI·품질·통계·모델 카드 연결을 확인했다.
- `VERIFIED_REAL` 1988·1990·2000·2010년 Landsat 5 TM 단일 장면과 원본 32파일을 확보했다. 반텐 안의 선명 관측 1회 이상은 각각 47.88%, 50.83%, 40.30%, 32.14%다. 각 연차의 발행과 API 노출, 실브라우저 1990↔2020 스와이프와 1990→2000→2010→2020 재생 프레임을 확인했다.
- `VERIFIED_REAL` MapBiomas Collection 4.1 1990~2024년 반텐주 발행 통계에서 11개 클래스의 누적·연평균 변화와 변화율, 세 분석 그룹의 증가·감소 연도 구간을 계산한다. 2020년 Landsat Random Forest 실험은 분리된 공간 검증 블록에서 같은 해 Esri 약한 참조와 71.42% 일치했다.
- `TESTED_SYNTHETIC` TM·ETM+·OLI 밴드 대응, 스케일·구름·포화, 유효 관측 수·NoData 시험을 통과했다. `BLOCKED` 장기 픽셀별 변화 시점과 독립 정확도는 장기간 유효 관측 및 독립 참조 확보가 필요하다. [데이터·API·UI 시험](docs/lcluc/LANDSAT_EXPLORER.md)

## 2026-11-26 Sentinel-2 지도 폭·카드 메뉴·스와이프 연도 선택

- `VERIFIED_REAL` 연차 토지피복도와 Sentinel-2의 지도 너비를 Edge 1650px에서 각각 886.95px로 확인했다. Sentinel-2에서 우측 2개·하단 4개 결과 카드와 상단 7개 이동 항목을 검증했다. 920px에서 하단 카드는 세로로 배치됐다. 연차 레이어로 돌아가 기존 메뉴와 카드를 확인했다.
- `VERIFIED_REAL` 지도 하단 T1·T2로 2022→2024를 선택해 상단 필터, 양쪽 지도, AOI API·면적표·전이행렬이 갱신되는 것을 확인했다. 50:50 중앙 복귀, 결과 다운로드 링크, 간소화된 Sentinel 범례와 지도 아래 점 조회 버튼도 확인했다. [Edge 클릭 시험](artifacts/lcluc/sentinel-workspace-final-edge.log)

## 2026-11-26 반텐 지도 자료별 상세 카드 배치

- `VERIFIED_REAL` Sentinel-2 선택 시 연차 지표·전이 요약·수집현황 및 연차 하단 카드를 숨긴다. 지도와 상세를 전체 폭으로 표시하고 기본 결과에서 클래스 면적·비율과 전이행렬을 좌우에 정렬한다. Edge 1650px의 카드·표 상단 정렬과 920px의 세로 배치를 확인했다. 연차 토지피복도의 카드 복원, Sentinel-2 재선택 시 63,176.20ha AOI 유지, 2024→2025 결과 갱신도 확인했다. [클릭 시험](artifacts/lcluc/sentinel-layer-card-layout-edge.log) · [두 카드 화면](artifacts/lcluc/sentinel-aligned-results.png)

## 2026-11-26 반텐 토지피복 지표 출처 표기

- `VERIFIED_REAL` 지도 오른쪽 두 카드에 Esri v003 연차 토지피복, 반텐주 전체, 비교 연도쌍을 표시했다. 지도 아래 Sentinel-2 AOI 상세에는 영상·지수·품질의 Sentinel-2 L2A 출처와 선택 AOI의 Esri 면적·전이 출처를 표시했다. Edge에서 연차 토지피복도에서 Sentinel-2로 전환해 두 카드의 실제 집계값을 대조했다. [클릭 시험](artifacts/lcluc/sentinel-esri-source-edge.log)

## 2026-11-26 Sentinel-2 지도와 하단 상세 결과 연결

- `VERIFIED_REAL` Edge 5175의 기존 반텐 LCLUC에서 지도 자료를 Sentinel-2로 고르면 상세 결과 6개가 지도 바로 아래 자동으로 열린다. Landsat과 연차 토지피복도에서 패널이 닫히고 Sentinel-2 재선택 시 같은 AOI가 돌아왔다. 52,128.16ha 선택 AOI를 유지한 채 비교를 2024→2025로 바꿔 API와 면적표 갱신을 확인했다. [Edge 클릭 기록](artifacts/lcluc/sentinel-layer-bound-details-edge.log)

## 2026-11-26 반텐 Sentinel-2 레이어 목록과 결과 화면

- `VERIFIED_REAL` 기존 LCLUC Edge 5175에서 접이식 영상 5종·중첩 4종, 클래스 면적·비율, 방향별 전이 레이어, 전이 순위·필터, AI 실자료 상태, 장기 추세·다운로드, 제품 행렬을 클릭했다. 결과 화면에서 지도에 지정한 52,128.16ha AOI가 같은 결과표로 돌아옴을 확인했다. Esri 전이의 AOI 마스크와 면적 합계는 실제 API 응답과 대조했다.
- `VERIFIED_REAL` MapBiomas Indonesia Collection 4.1 반텐 발행 통계 1990~2024년 35개년·11개 클래스를 원본 XLSX와 해시로 보존했다. Esri↔WorldCover 비교는 2021년의 926,628.52ha에서 80.95% 지도 일치도다. 제품별 6개 대분류의 행렬과 센서별 2020~2025 동년 관측 지원 범위를 제공한다.
- `BLOCKED` 신규 실자료 연차 분류는 접수 0건이다. 실제 독립 정확도는 독립 참조가 등록되기 전까지 미측정이다. [사용·데이터·API·시험 근거](docs/lcluc/SENTINEL_EXPLORER.md)

## 2026-11-26 반텐 Sentinel-2 Explore

- `VERIFIED_REAL` 보존 원본 32장면에서 2020~2025 Sentinel‑2 30m 밴드·지수·QA GeoTIFF 6개와 지도 PNG 36개를 발행했다. 같은 반텐 경계의 Esri 10m 참조 분류 6개년과 15개 변화쌍은 기존 면적·공통 유효 픽셀·변화 픽셀 검산을 통과했다.
- `VERIFIED_REAL` Edge 5175에서 자연색·적외선·NDVI·NDWI·NBR, 지도 중첩, 클래스 범례, 경계, Swipe, 두 시점 Explore, 지도 사각형 AOI와 연차 변화·CSV 다운로드를 확인했다. API에서는 30m 반사도·지수와 10m 참조 변화 GeoTIFF, 선택 AOI의 분류·면적·비율을 검증했다.
- `TESTED_SYNTHETIC` 흐린 픽셀의 다른 장면 대체 시 동일 관측의 6밴드를 유지하는지와 공통 유효 전이에서 구름·NoData가 빠지는지 확인했다. 2건 통과. [처리 모듈·사용 방법·검증 증거](docs/lcluc/SENTINEL_EXPLORER.md)

## 2026-11-26 스와이프 자동 재생·Sentinel-2 원본 해상도

- `VERIFIED_REAL` 기존 Swipe Auto Play가 5초 한 차례 재생 후 50:50에서 종료한다. 반텐 Edge 5175에서 5→1초와 완료, 실제 5.10초, 일시 정지·재개, 수동·모드 변경 취소, Time-Series 재생을 확인했다. 증거는 `artifacts/lcluc/swipe-autoplay-final-edge.log`다.
- `VERIFIED_REAL` 반텐 2020~2025의 Sentinel-2 원본 GeoTIFF 224개에서 B02·B03·B04·B08은 10m, B11·B12·SCL은 20m로 확인했다. 현재 두 센서 비교·연차 워커의 정합 격자는 30m다. [조작·해상도·품질 마스크](docs/lcluc/INDONESIA_EXPLORER.md)

## 2026-11-26 반텐 연도별 면적 차트 검산

- `VERIFIED_REAL` Esri v003 반텐 Snow/ice 값은 2020~2025년 0.04, 0, 0.03, 0.05, 0, 0.12ha다. 0ha 기준축, ha 눈금과 소수 값 툴팁을 기존 차트에 적용했다. Edge 5175에서 6개 실제 값, 출처 설명과 전체 유효 면적 전환을 확인했다.
- `TESTED_SYNTHETIC` 여섯 연도 값이 전부 0ha일 때 모든 점이 수평 기준선에 놓이는 것을 확인했다. 근거는 `artifacts/lcluc/banten-snow-chart-edge.log`다. [차트 표시와 출처](docs/lcluc/INDONESIA_EXPLORER.md#연도별-면적-차트와-snowice)

## 2026-11-26 연차 LCLUC 자동 처리

- `VERIFIED_REAL` 실자료 전용 Docker 연차 워커가 60초 간격으로 `data/raw/annual-lcluc`를 검사한다. 12:39 KST 운영 접수 번들은 0건이다. 기존 개발 UI의 5175에서 같은 출처 연차 API와 기존 GeoAI 프록시를 확인했다.
- `TESTED_SYNTHETIC` Docker Compose 5180과 로컬 kind Kubernetes 5181에서 2026 반텐 시험 번들을 격리 입고했다. 밴드 대기, 승인 대기, 동년 분류·비교, 독립 검증자료 대기, 합성 홀드아웃 검증까지 각각 진행했다. 두 센서의 맑은 픽셀 1,023/1,024, 합성 독립 표본 256개씩, 분류·확률 GeoTIFF 4개 SHA 대조를 확인했다.
- `TESTED_SYNTHETIC` 양쪽 Edge에서 기존 2020 Sentinel-2 레이어와 새 연차 상태, 처리 증거 링크를 확인했다. 약한 참조 일치도와 합성 홀드아웃을 별도 표시했고, 실제 독립 정확도 값은 비워 뒀다. 회귀시험 45건 통과, 1건 건너뜀. [입고·운영·시험 절차](docs/lcluc/ANNUAL_INTAKE.md)
- `BLOCKED` 운영 접수 경로의 실제 2026 원본·동년 학습 라벨·독립 참조·승인 증거는 입고 대기다. 이번 워커는 내부 후보 모델을 생성한다. 운영 모델 활성화는 기존 승인 절차에 따른다.

## 2026-11-26 Docker·Kubernetes 이식

- `VERIFIED_REAL` 기존 React를 빌드한 Docker Compose가 loopback 5180에서 실행된다. 기존 GeoAI 8002를 동일 출처로 연결하고, 반텐 수집 현황(224·168개), Sentinel-2·Landsat 12개 표시층, 공통 결과와 작업 API를 실제로 읽었다. 반텐 원본과 증거는 읽기 전용이고 정제 자료는 별도 사본을 사용했다.
- `VERIFIED_REAL` 최종 Docker 이미지에서 Edge로 Esri·광학 스와이프, 10m 원본 재분석, 시계열·전환행렬·변화지도·핫스팟 20개, 출처·KPI, HTML·CSV 보고서를 확인했다. 동일 원본의 Windows 검산 78,998.91ha를 유지하고 Linux 재계산 78,998.94ha를 별도 표시한다. 기존 보고서 ID도 일치한다. 증거는 `artifacts/deploy/compose-portable-browser.log`다.
- `VERIFIED_REAL` Docker PostgreSQL/PostGIS·pgvector와 S3 호환 버킷을 연결해 기존 CCKP 보고서 1건을 등록하고 서명 읽기의 3,295바이트 SHA-256을 대조했다. 인증 없는 링크 발급 요청은 HTTP 403이다.
- `TESTED_SYNTHETIC` 실제 PostgreSQL 큐에서 모의 기관 응답을 사용해 작업 중복 방지·재개·취소를 시험했다. 기존 SQLite 경로도 같은 회귀 시험을 통과했다. 큐는 선택한 DB에 지속되며 기존 작업의 전환은 운영 절차에서 별도 수행한다.
- `VERIFIED_REAL` 로컬 Kubernetes 시험에서 매니페스트 서버 검증, API·React Deployment 1/1 롤아웃, 증거·원본·정제 자료 PVC 결속을 확인했다. 포트포워드에서 기존 GeoAI와 플랫폼 API, 반텐 분석 조회, 행정경계, 12개 광학 레이어의 SHA-256을 확인했다. Edge에서 기존 화면과 두 센서의 스와이프를 검증했다. 증거는 `artifacts/deploy/kube-http.log`와 `artifacts/deploy/kube-browser.log`다. 기관 운영 승인, 반텐 과학 인수와 독립 정확도는 별도다. [실행 절차](docs/architecture/PLATFORM2_OPERATION_PATH.md)

## 2026-11-26 10:47 KST 반텐 원본 수집 완료와 전역 검증

- `VERIFIED_REAL` Landsat 2020~2025 승인 장면 24/24개, 원본 168/168개, 11,700,363,947바이트를 확보했다. Sentinel-2는 장면 32/32개, 원본 224/224개다. 두 센서의 계획 수집기와 연차 처리 작업은 종료됐다.
- `VERIFIED_REAL` 연차 장면 영수증 감시가 Landsat 2024년과 2025년 수신 완료를 감지해 30m 피복·맑은 픽셀·동년 Esri 공통 유효 영역을 검산하고 RGB 표시층을 갱신했다. Sentinel-2도 2025년을 포함한 6개년 검산을 마쳤다.
- `VERIFIED_REAL` 기존 Edge 화면에서 Landsat과 Sentinel-2 2025년 레이어의 실제 응답, 2020·2025 스와이프 슬라이더와 50:50 복귀를 확인했다. 화면 시험 근거는 `artifacts/lcluc/banten-optical-ui-20261126.log`다.
- `BLOCKED` 광학 전역 인수 결과는 `COVERAGE_GAPS`다. Landsat의 연도별 6밴드 미피복은 10.35~274.32ha이며 Sentinel-2는 2021~2025년 0.09~2.88ha다. 원본 수집 완료와 전역 피복 인수를 별도로 기록한다. Docker·Kubernetes 이식 대기 상태를 유지한다.
- `PLANNED` 고정한 2020~2025 계획의 연차 QA와 표시층 등록까지 자동화했다. 계획 밖 연도 탐색과 데이터 연차 등록을 학습 후보 생성·추론·분류 비교·독립 검증으로 연결하는 운영 트리거는 후속이다. [수집·검산 기준](docs/lcluc/INDONESIA_EXPLORER.md) · [학습 및 모델 배포 기준](docs/mlops/TRAINING_ACCURACY_DEPLOYMENT_GATES.md)

## 2026-11-26 반텐 광학 수집 상태

- `VERIFIED_REAL` Sentinel-2 2020~2025 원본 224/224개, 장면 32/32개, 21,626,452,905바이트를 영수증으로 검증했다. 6개년 표시층을 게시했다. 기존 수집 프로세스는 종료됐다. 진행 JSON 기록에서 발생한 Windows 파일 교체 오류와 원본 전송 완료는 영수증으로 구분했다. 2025년까지의 30m 경계 피복 종합 검산은 다시 실행 중이다.
- `VERIFIED_REAL` Landsat 2020~2023 원본 112/168개와 장면 16/24개를 확보했다. 2024년 첫 응답의 본문 길이 불일치로 이전 실행이 종료됐다. 비교용 원본과 영수증을 유지하고, 동일 수집기로 2024~2025년 누락 원본을 재시도하도록 복구했다. 429 응답은 중단 대상이다. 연차 QA·표시층·최종 인수 점검도 이어진다. [범위·시험 문서](docs/lcluc/INDONESIA_EXPLORER.md)

## 2026-11-25 반텐 6개년 Esri와 Sentinel-2 전역 전송

- `VERIFIED_REAL` 반텐 2020~2025 Esri 원본 6/6, 781,705,561B를 검증했다. One Map 경계 안의 10m 격자는 935,602.88ha로 6개년도 원본 픽셀 존재율이 모두 100%이며 유효율은 99.9567~99.9953%다. 15개 연도쌍의 전이를 계산했다.
- `VERIFIED_REAL` 첫 2020–2021 전역쌍의 실제 UI 실행·비교·HTML/JSON/CSV 리포트를 검증했다. 공통 유효 935,223.27ha, 변화 51,913.67ha다. 2020–2025 전역 감사의 공통 유효 935,231.32ha, 변화 78,998.91ha, 8.44699%는 Esri 지도 간 변화다. 독립 정확도 미측정 상태다.
- `VERIFIED_REAL` 2020–2025 전역 비교를 기존 React 화면에 기본 연결했다. Edge에서 시계열 6개년, 변화 격자 8,663개, 상위 20개 핫스팟, 주요 지표, 수집 현황·원본, 전환행렬, 보고서 생성과 조회를 실제로 확인했다. 원본을 다시 읽어 분석을 실행했으며 HTML·JSON·CSV 보고서 ID는 `0c62e0f1c6d06ca4aba4726b6e9f4ab7c0ba01a6c44b08fb976d0ca1d7e2dab6`이다.
- `VERIFIED_REAL` 종료한 PID 37644와 19832의 고아 실행 잠금을 보존했다. 각 부분 RAW와 공유 원장의 미정산 전액을 유지했다. 반텐 후속 제한 배치에서 유효 창 추가와 일시적인 시간 초과를 기록했다.
- `VERIFIED_REAL` 승인된 반텐 Sentinel-2 전역 원본 224건, 21,626,452,905B의 전용 수집기가 PID 149980으로 실행 중이다. 기존 잠금 프로토콜로 중복 실행을 방지한다. 원본은 `data/raw/explorer/province/banten-optical/sentinel-native/` 아래에 받는다.
- `VERIFIED_REAL` Sentinel-2 2020년 5개 장면·35개 원본을 검산했다. 반텐 30m 등적 경계 안에서 6밴드 물리 피복 100%, SCL 적용 맑은 픽셀 87.53%, 동년 Esri와 공통 유효 영역 818,838ha다. 기존 Edge 화면에서 2020년 전역 RGB 조회, 2025년 대기 표시와 자료 현황의 피복률을 확인했다.
- `VERIFIED_REAL` 6개 주 Esri 수집에서 49M 2021 응답 본문이 중간에 끊겼다. 해시 검증을 마친 원본 13개를 유지하고 429에서는 중단하는 제한 재시도로 미완료 타일을 복구 중이다. 반텐 48M 6개 원본과 Sentinel-2·Landsat 수집 프로세스는 그대로 유지했다.
- `IMPLEMENTED_UNVERIFIED` 반텐 연차 Landsat·Sentinel-2 전부 수신 후 연차 QA, 공간 범위, 두 연도 전역 영상을 검증하는 자동 인수시험을 준비했다. 전체 광학 자료 수신·반텐 경계 검증 후 API·Worker 컨테이너 이식을 시작한다. Docker 엔진과 Kubernetes 컨텍스트 연결은 대기한다. [범위·시험 문서](docs/lcluc/INDONESIA_EXPLORER.md)


## 2026-11-25 LCLUC 행정경계와 반텐 전역 자료 확대

- `VERIFIED_REAL` One Map/BIG 2026-10-27 스냅샷의 6개 주·군시 129개를 검증했다. Edge에서 좌우 지도에 6개 주 이름과 Tangerang·Kota Tangerang, Sentinel-2·Landsat 레이어 전환, 변화·핫스팟 지도, WebGIS, 대시보드를 확인했다. Esri 9색과 행 간격 15px, 시가지·Clouds 필터를 확인했다.
- `VERIFIED_REAL` Esri v003 7타일×6연도(2020~2025) 전체 42개 원본을 HEAD로 확인했다. 예상 본문은 3,537,430,071B이며 반텐 48M 6개는 781,705,561B다. 반텐 파일을 먼저 받고 있다. 2020년 48M 원본의 139,102,310B와 SHA를 확인했고 1/6년을 확보했다.
- `VERIFIED_REAL` 반텐 경계 기준 후보 장면 계획은 각 연도에 Sentinel-2 5~7장, Landsat 8/9 4장을 찾았다. 연도별 100%는 STAC 장면 기하의 피복률이다. 6밴드와 품질 파일의 실제 유효 픽셀 피복률은 받는 중이며 QA 통과율은 미산출이다.
- `BLOCKED` Sentinel-2 공유 원장 잔여 1,594,369,596B, 활성 수집기 0, 이전 배치 실행 잠금 유지. 기존 서자바 2024의 실제 전송량과 정산 상태 확인이 필요하다. 새 Sentinel-2 원본 전송은 차단되어 있다.
- `VERIFIED_REAL` 반텐 2020년 One Map 경계 안의 10m 분석 격자는 935,602.88ha다. NoData 0ha, 구름 329.35ha, 토지피복 유효 99.9648%다. 연도 쌍 확보 후 전환 결과를 계산한다. [범위·원본·검증](docs/lcluc/INDONESIA_EXPLORER.md)


## 2026-11-25 LCLUC 분류 사전과 연차 변화 연결

- `VERIFIED_REAL` 기존 LCLUC Workspace의 지역·연도 필터, 7개 탭과 지도 조작부, 지표 카드에 Esri·Sentinel-2·Landsat·팔루 자료와 파일 다운로드를 연결했다. Edge에서 실제 5175 경로, 50:50, 원본 ZIP, 전환 행렬·결과 내보내기, 2023년 미등록을 확인했다. [사용·검증](docs/lcluc/INDONESIA_EXPLORER.md)
- `VERIFIED_REAL` 반텐 공통 구역의 Esri v003 2020·2025 연차 참조 1건을 공통 결과에 등록했다. 공통 유효 712.30ha 중 32.65ha, 4.58%의 지도상 변화를 계산했다. 해당 구역 Landsat 8·Sentinel-2 두 시점의 6밴드와 품질 원본 창, 팔루 재난 전후 NASA JPEG 2장까지 로컬 원본과 ZIP에 보존했다. NLCD는 인도네시아 범위가 없다. [비교 화면·출처·검증](docs/lcluc/INDONESIA_EXPLORER.md)
- `VERIFIED_REAL` 실행 화면의 비교 지도를 한 뷰포트와 중앙 구분선으로 변경했다. Edge에서 5175 반텐의 공개 참조 경계와 두 연도 미등록 배지, 동자바 전환을 확인했다. `TESTED_SYNTHETIC` 두 연도 레이어를 같은 위치에서 각각 절반씩 표시하고 390px에서 구분선을 드래그했다. [사용·검증 방법](docs/lcluc/WORKSPACE.md)
- `TESTED_SYNTHETIC` 이전 두 지도 비교 화면은 Edge 1440px와 390px에서 지도 정렬, 스와이프 전환, 공통 유효 면적·변화율, 미등록 연도 차단을 검증했다. 5175 실행 화면에 등록된 실제 사례는 0건이다. [사용·검증 방법](docs/lcluc/WORKSPACE.md)
- `VERIFIED_REAL` 정부 자료 두 경로에서 KLHK 코드·명칭 23개를 대조하고 버전·SHA로 고정했다. 품질 코드 2500(구름)은 분석 유효 면적에서 제외한다. 보존된 2024·2025 서비스 메타데이터의 원본 코드 도메인과 이용 권한은 대기한다.
- `TESTED_SYNTHETIC` 고정된 두 GeoTIFF, 동일 등적 격자·유효 마스크에서 전이행렬·집중지역·구역 통계를 계산한다. 합성 결과 공통 4ha, 변화 1ha, 25%를 검증했다. 회귀시험 37건과 Edge A~D, 전이 CSV, 동일 결과 ID 카탈로그 조회를 확인했다. 실행 중인 5175는 연도 정확 일치 자료만 표시하며 등록 사례는 0건이다.
- `TESTED_SYNTHETIC` Sentinel-2 6밴드와 SCL 품질 마스크를 사용하는 Random Forest와 Tiny U-Net을 동일한 합성 시험 252픽셀에서 학습·비교했다. 두 모델의 mIoU ≥ 0.50과 SHA 고정 모델 저장·복원 등 분류기 시험 12건을 통과했다. 실제 모델은 동년 독립 라벨·권리·승인·검증을 거쳐야 한다. [실행 계약](docs/lcluc/WORKSPACE.md)

## 2026-11-25 기관 실행·MLOps·저장소 연결

- `VERIFIED_REAL` Git 체크아웃 재현에서 CCKP 원본의 바이트 보존을 검사했다. `146fb5e` 이후 새 작업본에서도 기존 결과 ID와 패키지 SHA가 일치한다.
- `TESTED_SYNTHETIC` 기관 승인 작업의 제출·진행·취소, 재개 워커와 결과 ID 등록을 8건으로 검증했다. 신규 API와 React 프록시는 HTTP 200이며 Edge에서 운영 메뉴 세 곳과 결과 ID 직접 조회를 확인했다. 운영 공급자와 승인 문서가 없어 실제 제출은 대기한다.
- `VERIFIED_REAL` 기관 자료 6종 증거를 재검사했고, 1,779행에서 분할을 넘은 원본 장면 1개의 28행을 격리해 후보 1,751행과 적격 1,382행을 확보했다. 지리적 겹침과 독립 라벨 검사, 실제 학습은 별도다.
- `TESTED_SYNTHETIC` 실제 ONNX CPU 실행에서 모델 활성 버전을 바꾸고 롤백한 결과 11→12→11을 확인했다. 과학 검증 철회가 이후 실행을 차단한다.
- `VERIFIED_REAL` 격리 S3에 CCKP 검산 파일 3,295바이트를 저장하고 별도 버킷으로 복원해 SHA를 재검증했다. 익명·만료 접근을 차단했다.
- `BLOCKED` PostgreSQL/PostGIS·pgvector 통합 접속과 DB 복원 시험은 로컬 Docker에서 접속하지 못했다. 운영 클러스터·기관 권한·인수시험은 대기한다. [운영 연결과 인수 기준](docs/architecture/PLATFORM2_OPERATION_PATH.md)

## 2026-11-25 단일 ID 결과 카탈로그

- `VERIFIED_REAL` 기존 결과 ID에 CCKP CDD(40.91221481742199일, 12,765개 격자)와 반텐의 과거 RTRW 표본 1건을 연결했다. 출처·레이어·보고서·불확실성·검토 상태를 같은 ID로 조회한다.
- `TESTED_SYNTHETIC` 좌표계·기간·단위·NoData·원본 해시 및 과학 검증과 기관 공개 승인 저장·선후를 검증했다. 두 실자료의 과학 검증·공개 승인은 대기 상태다. [계약과 실행](docs/architecture/COMMON_RESULT_PATH.md)

## 2026-11-25 결과 검토 화면의 기존 SDSS 체계 반영

- `VERIFIED_REAL` 8014 작업화면에 기존 GeoAI–MLOps–SDSS의 청색 헤더·브랜드·업무 메뉴 7개·현재 위치·세부 탭을 반영했다. **리포트 & RDTR → 결과 검토**에서 기존 결과 10건과 RTRW 근거를 실제 Edge로 열었다.
- 1440px와 390px에서 메뉴 이동과 목록·상세 표시를 확인했다. 결과 등록과 검토 저장은 분리된 시험 원장에서 검증한다. [화면 구조와 시험 근거](docs/ui/API_UI_E2E.md)

## 2026-11-25 공통 결과 등록·검토·조회

- `VERIFIED_REAL` 증거 검증 → 공통 SQLite 결과 등록 → ID 재조회 30단계를 실행했다. 10건을 로컬 원장에 등록했으며 `/api/results`와 `/api/workflow`에서 범위를 조회할 수 있다. 실제 Edge에서 임시 DB로 결과 등록·수정 요청·검토 완료·필터·새로고침 후 재조회를 확인했다.
- `BLOCKED` 6개 주의 현행 RTRW 원본은 0/6이며 BIG 레이어 집계 93,340건과 반텐 과거 버전 벡터 표본을 고정했다. KLHK 공식 연차자료·23종과 권한, 실제 승인 embedding·공개 RAG, 운영 Data Lake 전환은 대기한다. 원본 장면 1개가 validation/test에 동시에 있어 모델 분할 재구성이 필요하다. 독립 정확도와 사람·배포 승인은 대기한다.
- `BLOCKED` 후속 Sentinel-2는 36개 중 8개 수신·5개 SCL 통과 후 프로세스가 사라졌다. 서자바 2024 아홉 번째 창은 전송 시작 상태이며 정산 영수증을 찾지 못했다. 기존 진행 파일에는 `RUNNING`이 남아 있고 실제 프로세스는 종료돼 있다. 원장 예약은 보존했다.
- 병렬 작업 1~8의 담당·완료 기준과 실행 방법은 [공통 결과 경로](docs/architecture/COMMON_RESULT_PATH.md)에 기록했다.

## 2026-11-25 Sentinel-2 경계 내 후속 수집

- `VERIFIED_REAL` One Map/BIG 개발용 경계와 정확한 동시 관측 미수집 도형 안에서 6개 주 × 2020~2025년 36개 조합에 256×256 창을 하나씩 고정했다. 첫 순회는 동자바 2023, 남술라웨시 2024, 서자바 2023, 남동술라웨시 2025, 고론탈로 2023, 반텐 2023 순이다.
- `VERIFIED_REAL` 동자바 2023의 동일 장면 B02/B03/B04/B08/B11/B12와 SCL 자산 7개를 받았다. 29요청, 7,471,504B, 429 0, SCL 유효 비율 49.47%다. 동시 관측은 6.553964km², 유효 관측은 3.242726km² 늘었다. 첫 창을 품질 미달로 기록했고 11:42 KST에 단일 백그라운드 수집기(PID 37644)가 남술라웨시 2024를 수집 중임을 확인했다. 첫 창 재수집은 없었다. 첫 정산 잔여 1,671,049,526B이며 36개 창의 예약 상한 합계는 1,207,959,552B다. 진행 기록은 `evidence/onemap_sentinel/coverage-batches/20261125-pass01/progress.json`에 남긴다.
- `VERIFIED_REAL` 11:45 KST에는 36개 중 4개를 받았다. 남술라웨시 2024의 SCL 유효 비율은 100%, 서자바 2023은 99.98%로 통과했다. 남동술라웨시 2025는 52.61%로 품질 공백이며 고론탈로 2023을 수집 중이다. 429는 0건이며 직전 정산 잔여는 1,653,877,886B다.
- `TESTED_SYNTHETIC` 계획 순서, 공유 원장, 창 고정, 수집기 시험 20건을 UTF-8 모드에서 통과했다. 7개 자산을 모두 받은 창은 SCL 유효 비율 80% 미달 시 품질 공백으로 기록하고 다음 창을 수집한다. 전송 실패 또는 429 발생 시 중단한다.
- `PLANNED` 배치 완료 뒤 관측 면적을 재감사한다. 기존 UI는 이전에 검증한 36셀 스냅샷을 표시하며, 배치 기록에서 실시간 진행을 확인할 수 있다. 새 관측 창은 독립 라벨과 학습 적격 심사를 별도로 거친다. 공식 BIG 경계 승인과 전체 공간 피복은 계속 대기한다.

## 2026-11-25 수집 현황과 Data Lake 로컬 이전

- `VERIFIED_REAL` 8012의 수집 현황에서 6개 자료군을 목표·확보·미확보·진행률로 확인했다. 기존 메뉴 순서와 Sentinel-2 화면을 유지했다. Edge에서 상세 펼치기와 390px 너비를 확인했다.
- `VERIFIED_REAL` 기존 SHA 객체 6,125개를 재검증했다. 레거시 참조 파일 26개와 프로젝트의 고정 원본을 합쳐 새 내용 주소 객체 35개(377,564,224B)를 썼다. 새 카탈로그에 객체 6,175개와 출처 참조 6,721건을 등록했다.
- `VERIFIED_REAL` 레거시 SQLite를 29개 레코드의 보존본으로 복사하고 기존 검토용 VectorDB의 122개 청크를 등록했다. 이전 영수증은 `evidence/data_lake/local-handoff-20261125.json`이다.
- `BLOCKED` 운영 DB·버킷의 프로젝트 소유 원본·대상이 확인되지 않아 실제 PostGIS/pgvector 및 S3 호환 서비스 전환은 대기한다. CCKP 전체 변수·기간·시나리오와 보고서 전체 목록은 미확정이다.

## 2026-11-25 Sentinel-2 시험 반영 재감사

- `VERIFIED_REAL` 보유한 36셀 관측 도형과 동자바 2023 시험 원본을 재검증했다. 동자바 2023의 동시·유효 피복에 각각 6.556514km²를 추가했다. 36셀 동시 피복률은 0.977325%, 유효 피복률은 0.890387%이며 미수집 면적의 주·연도 합계는 1,112,571.999km²다. 72개 미수집·품질 공백 도형은 EPSG:6933 정확 차집합으로 저장했다.
- `PLANNED` 주별 최대 미수집 면적 기준 다음 검토 순서는 동자바 2023, 남술라웨시 2024, 서자바 2023, 남동술라웨시 2025, 고론탈로 2023, 반텐 2023이다. 256×256 창을 후보별 하나씩 받는 시나리오의 응답 본문 예상 합계는 44,829,036B다. 전체 공백 전송량은 미산정이며 원격 창 고정과 BIG 경계·목표·예산 승인이 남았다.
- `VERIFIED_REAL` 로컬 API 8011과 실제 Edge 158에서 재감사 지표, 36셀 상세 펼치기, 후보 6개와 42.75MiB를 확인했다. 페이지 JavaScript 오류는 0건이다. 재감사에서 원격 전송 0, 원장 쓰기 0, 신규 수집기 0이다. 품질 적격 패치는 1,407개이며 학습 준비·독립 정확도·배포 승인은 미충족이다.
- `BLOCKED` 지속 워크플로 상태 파일은 현재 누락되어 API가 `EVIDENCE_SOURCE_MISSING:workflow`를 반환한다. 모델 계약과 합성 시험 결과는 보존돼 있다. KLHK 공식 23개 클래스와 라이선스 검증, 기후 보고서 인덱스의 승인된 embedding·접근 권한 검증이 남았다.

## 2026-11-24 시험 직후 상태

상태 라벨은 `VERIFIED_REAL`, `TESTED_SYNTHETIC`, `IMPLEMENTED_UNVERIFIED`, `BLOCKED`, `PLANNED`만 사용한다.

- `VERIFIED_REAL` One Map 6개 주 x 2020~2025년 36셀 감사 완료. 1,779개 패치, 1,407개 품질 적격 패치, 119개 parent frame을 검증했다.
- `VERIFIED_REAL` 6밴드와 같은 장면 SCL 동시 공간피복은 0.976741%, clear 피복은 0.889803%다. 전체 공간수집 완료는 `false`다.
- `VERIFIED_REAL` 검증 자료 6,125개 객체, 3,904,601,927바이트를 `data/raw/migrated/{sha256}`에 독립 복사했다. 원본 CAS와 기존 manifest는 불변이다.
- `VERIFIED_REAL` 공유 전역원장 adapter, 고정 scene/asset/window planner, 제한 Range 전송기를 구현하고 East Java 2023 한 창의 동일 장면 6밴드+SCL pilot을 수행했다. QA clear 65,536/65,536, 본문 7,471,506바이트, 28요청, 오류·관측된 429는 0건이다.
- `VERIFIED_REAL` pilot 정산 뒤 전역원장 SHA는 `b257db2925e5c4eac99081c5539216314c972d49dd6741f38f5780da7dd25de1`, 잔여 예산은 1,678,521,030바이트다. 후속 pilot·collector·lock은 모두 0이다.
- `BLOCKED` exact 누락 큐는 72개 feature이며 pilot 뒤 36셀 공간피복 aggregate는 아직 재감사하지 않았다. 기존 0.976741%는 pilot 전 snapshot이고, 한 창 성공은 전체 수집 완료가 아니다.
- `VERIFIED_REAL` CCKP CDD 표본의 Indonesia 개발 bbox 면적가중 평균은 40.9122148174 days다. 행정경계 평균·전망·독립 정답이 아니다.
- `IMPLEMENTED_UNVERIFIED` 기후 보고서 로컬 검토 VectorDB는 7문서/122청크다. hash embedding 품질, 라이선스 공개 범위, steward 인증이 미완료다.
- `BLOCKED` KLHK native 23개 클래스 domain·라이선스, 독립 지상 정답, 실제 모델 학습·독립 정확도·사람 승인·운영 배포가 미완료다.
- `VERIFIED_REAL` 로컬 API/UI를 Edge에서 기능별로 클릭 검증했다. 읽기 전용 화면이며 collector·학습·배포를 시작하지 않는다.

## 시험 수집 직후 대기열 (2026-11-24 기록)

1. 완료된 단일 pilot의 evidence를 API/UI evidence lock과 `docs/understanding/`에 인계한다.
2. pilot 관측을 포함해 36셀 공간피복 aggregate를 재감사하는 별도 Gate를 준비한다.
3. 전체 누락 큐 317,455,915바이트는 계획 메타데이터 기준이고 실제 원격 COG 전송량과 다르므로, 잔여 1,678,521,030바이트로 전체 수집 가능하다고 가정하지 않는다.
4. 추가 원격 수집은 BIG 권한·공간피복 목표·예산 승인을 받은 뒤 공유 원장 예약을 통해서만 수행한다.

## 다음 Gate

1. BIG 경계의 권한·시점·통계 사용 승인.
2. 6개 주 x 6개 연도의 6밴드+SCL 공간피복 목표와 현실적인 예산 승인.
3. KLHK 연차 원본의 23개 클래스 domain, 라이선스, 버전·취득시각 고정.
4. immutable dataset/split, leakage 0, 독립 정답을 이용한 실제 학습·평가.
5. 약한 참조 일치도와 독립 정확도를 분리한 사람 승인·rollback·배포.
6. 승인된 embedding과 ACL을 적용한 운영 VectorDB 및 공개/비공개 검색 경계.

## 보고 원칙

- 실제 프로세스, 에이전트, 예약 상태를 구분한다.
- 패치 개수만으로 공간수집 완료를 주장하지 않는다.
- WorldCover 2021을 다른 연도의 정답으로 사용하지 않는다.
- 실제 독립 정확도와 약한 참조 일치도를 분리한다.
- UI·문서·단일 Gate 완료를 전체 프로젝트 완료로 보고하지 않는다.
