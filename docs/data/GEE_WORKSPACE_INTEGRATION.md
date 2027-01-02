# GEE 수집·처리·GeoAI 통합 검수

대상은 명령서 SDSS_GEE_Collector_Processor_GeoAI_Codex_Prompt.md의 반텐 실증과 기존 SDSS 메뉴 연계다. 반텐 실증은 등록된 자료와 승인된 표본 범위에서 판정한다. 6개 주 확장, 새 전송, 독립 과학 검증 및 운영 배포에는 각각 해당 범위의 증거가 필요하다.

## 화면과 API

| 기존 메뉴 | 연결 기능 | 근거 |
|---|---|---|
| Dashboard | 기관 등록 현황에서 GEE 작업공간으로 이동 | 조회 세션 안에서 동일 카탈로그 사용 |
| Data Catalog | 기존 KPI·목록·검색·CSV·상세 유지. GEE 7개 탭과 B0–B8·GEE-01–30 검수표 | 기관 Dataset·버전·QC·영수증. One Map AOI와 GEE 실제 메타데이터 검색 |
| GeoAI Toolbox / Model & MLOps | 기존 등록 Dataset·Processor 결과와 6개 모델 입력 준비도 확인 | QC 및 입력 규격, 독립 근거·사람 승인 Gate |
| WebGIS Analysis | 반텐 2021·2022·2025 공백 전·후 증거를 지도에 중첩 | 등록 100m 지도 SHA와 그 영역을 Web Mercator로 투영한 검토 레이어 |
| GeoLLM Assistant | 한국어·인도네시아어·영어 반텐 피복 질문 | 등록된 GIS 결과의 수치, 원천 Dataset 및 처리 버전, One Map 경계, 지도와 제한 |
| Reports / RDTR | 반텐의 같은 검토 결과 ID와 전후 지도 증거 조회 | 비공개 검토 상태, 기존 공식 계획자료 승인 흐름 |

기관 카탈로그 인증 후 Data Catalog의 GEE 수집·처리를 연다. 검색은 승인된 반텐 native 표본의 메타데이터 미리보기이며 작업권한·전송 승인·원격 제출을 변경하지 않는다. 처리 규격에서 검수된 입력의 기존 Processor 계획과 결과를 조회한다. 승인·전송 한도에서 고정된 실행 범위를 확인하고 기존 수집 승인·작업 관리 패널을 연다. 품질·영수증에서 유효 피복률·공백·100m GeoTIFF·동일 장면 시험을 열고, 등록·활용에서 기존 카탈로그 상세와 분석 메뉴로 이동한다. 조회 세션은 메모리에만 보존한다. [API 계약](GEE_WORKSPACE_API.md)

## 명령서 진행 상태

| 단계 | 판정 | 확인한 범위 및 남은 기준 |
|---|---|---|
| B0 | VERIFIED_REAL | 기존 React 메뉴·기관 저장소 분리. 이전 운영 백업과 독립 검증용 배포는 별도 유지 |
| B1 | PARTIAL | 등록 소스와 읽기 가능한 제품을 조회. 사용자 지정 자산에는 데이터 권리를 확인해야 함 |
| B2 | PARTIAL | 기존 승인 표본 8개 제품·10개 장면의 원천·마스크·단위 재검사. 권역을 늘리려면 해당 원천과 품질 근거 필요 |
| B3 | VERIFIED_REAL | Sentinel-2와 Landsat 각각 동일 생산본 표본 대조. Landsat 6밴드·QA 2종 일치. 제품·지역 일반화와 독립 정확도는 미측정 |
| B4 | PARTIAL / BLOCKED | 보유 동년 입력으로 2022년 8,752셀 증가. 2021·2022·2025년 80% 미달. 새 2022 Export의 GCS 객체 목록 403으로 제출·수신·신규 QC·신규 등록 0건 |
| B5 | PARTIAL | Esri 2020~2025 원천과 MapBiomas 4.1 2024 Staging을 확인. 2021 WorldCover 대 Esri 30m 약한 일치도 80.95%. WorldCover 2020·Dynamic World 연차·MapBiomas 2020~2023·KLHK 연차 원본과 독립 표본 미확보 |
| B6 | PARTIAL | CHIRPS·ERA5-Land·CMIP6 단위·시간·시나리오, 지형과 JRC 표본 검수. 장기 통계, 모형 앙상블 및 지역 관측 자료 필요 |
| B7 | PARTIAL / BLOCKED | 기존 6개 모델과 10개 특화 기능에서 반텐의 등록 주제도 14개를 조회한다. 운영 모델의 독립표본·사람 승인과 공식 기관 원천이 필요한 기능은 대기한다. [주제·특화 모델 검수](BANTEN_THEMATIC_TOOLBOX.md) |
| B8 | PARTIAL | 기존 UI와 등록 결과 읽기를 연계. 실제 원격 Export 장애 복구·기관 운영 수용과 D1–D21 계약 정의 대기 |

[제품별 원천 QC](GEE_BANTEN_NATIVE_PRODUCT_QC.md) · [B3 Landsat·B5 참조 대조](BANTEN_GEE_B3_LANDSAT_B5.md) · [B4 실제 권한 검증](BANTEN_GEE_B4_2022_EXPORT_PREFLIGHT.md)

## 반텐 One Map 100m 실측

| 연도 | 보완 전 유효 피복률 | 보완 후 유효 피복률 | 신규 유효 셀 | 보완 후 공백 |
|---|---:|---:|---:|---:|
| 2021 | 74.94% | 74.94% | 0 | 234,418 ha |
| 2022 | 59.82% | 60.76% | 8,752 | 367,134 ha |
| 2025 | 79.28% | 79.28% | 3 | 193,873 ha |

동일 경계의 분모는 935,591셀이다. 반텐 2022 보완분은 기보유 자료로 계산했으며, 이번 GCS 재검사 뒤 신규 반입 객체는 없다.

## 실행과 회귀 검증

기본 Dockerfile 빌드에서 API 모듈, Earth Engine SDK, Rasterio와 5개 검토 JSON을 확인했다. 비공개 Staging의 5372 예행 브라우저에서 7개 탭, 카탈로그 6개 KPI, 40개 등록 소스의 메타데이터, 21개 등록 Dataset, 장면 검색 후보 1개, Processor 계획, 승인 패널, 연도별 검증 지도, 세 언어, 보고서·RDTR 연결을 확인했다. 가로 390·1366·1920px에서 화면을 검사했다. 검사 과정의 동작은 조회와 계획 미리보기이며 원격 Export 작업 수는 0건이다. Python 전체 회귀시험, Ruff, 프론트 빌드와 내비게이션 시험 13개를 통과했다.

5280에서 같은 7개 탭과 메뉴 이동을 다시 클릭했다. 2022-07-03 Sentinel-2 후보 1건의 실검색, Processor 계획, 수집 관리 패널, 등록 자료 상세, WebGIS 중첩과 지도 원본 해시, 세 언어의 동일 수치·버전·경계·지도, Reports와 RDTR 근거를 확인했다. 새로고침 시 기관 조회 세션이 지워지고 미인증 API는 403을 돌려줬다. [5280 브라우저 증거](../../evidence/gee/banten/gee-workspace-browser-5280.json)

초기 격리 Kubernetes 배포에서는 Pod 교체 전후 같은 Data Lake 결과 ID, 100m GeoTIFF 해시, 10개 원천 QC 표본, 3개 언어 질의 및 검토 레이어를 읽었다. 당시 신규 AOI 검색은 해당 이미지에서 원천 경계가 빠져 ONE_MAP_BOUNDARY_UNAVAILABLE로 종료했다. [초기 Kubernetes 재시작·브라우저 증거](../../evidence/gee/banten/gee-workspace-kubernetes.json)

후속 이미지에는 고정된 One Map 주 경계 스냅샷과 주별 군·시 원천 7개 GeoJSON을 기존 증거 경로에 포함한다. API가 기존 SHA-256 검사를 적용한다. 반텐 밖 5개 주의 경계는 지도 오버레이용이며 GEE 검색 대상의 지역 계약은 반텐이다. 동일한 이미지가 Docker와 Kubernetes에서 경계를 제공하며, 개발 환경에서 기존 증거 볼륨을 마운트하는 경우 해당 볼륨의 파일도 같은 해시를 유지해야 한다. [스테이징 배포 명세](../../deploy/kubernetes/gee-processor-staging.json)

스테이징 명세의 선택적 sdss-gee-metadata ConfigMap은 project 값을 API에 전달한다. Earth Engine SDK는 배포 환경의 ADC를 사용한다. 프로젝트 값이 있어도 작업에 부여된 조회 자격이 없으면 EARTH_ENGINE_LOCAL_AUTH_REQUIRED를 반환한다. 승인된 Workload Identity 또는 해당 클러스터의 ADC를 배포 시 연결한다. Export 실행은 스테이징 명세에서 0이고 Data Lake 읽기는 기존 기관 자격을 사용한다. 2027-01-02 10:45 KST 실증에서 One Map 6개 주·129개 군·시를 조회했고, Pod 교체 전후 경계 해시와 B4 등록 Result ID가 일치했다. 검색은 경계 검사를 통과해 EARTH_ENGINE_LOCAL_AUTH_REQUIRED까지 도달했다. 10:47 KST에 Kubernetes 브라우저에서도 지도·세 언어 조회·메뉴 이동을 확인했다. 5280은 기존 ADC로 같은 날 Sentinel‑2 후보 1건을 검색했고, 승인 탭은 10:37 KST GCS 403과 원격 제출 0건을 표시했다. [Kubernetes One Map 실증 증거](../../evidence/gee/banten/gee-kubernetes-onemap.json) · [5280 재검증](../../evidence/gee/banten/gee-onemap-browser-5280.json) · [Earth Engine ADC 설정](https://developers.google.com/earth-engine/guides/service_account)

데이터베이스의 기관 스코프와 Staging 객체 저장소의 등록 결과를 사용한다. 테이블과 GeoTIFF는 동일한 EPSG:6933 100m 셀에서 집계된다. WebGIS 오버레이는 등록된 검토용 PNG를 최근접으로 EPSG:3857에 투영하고 WGS84 모서리를 명시한다. 오버레이 픽셀로 면적을 재집계하지 않는다. GeoLLM은 지원 지역·연도·제품의 정량 질의를 결정적으로 처리한다. 질의가 범위를 벗어나면 명시적인 오류를 반환한다.

기존 수집·전처리·재시작 로직은 승인된 실행기에 남겨두었다. Default Dockerfile은 고정 검토 JSON 5개를 실행 이미지에 포함한다. 작업경로와 기관 비밀, 대용량 원본은 기존 Staging 연결을 사용한다. Kubernetes 검증은 읽기 전용으로 실행한다. 원격 Export 권한, 독립 검증 및 기관 공개 승인 부재 시 현재 시스템의 품질·운영 Gate가 유지된다.
