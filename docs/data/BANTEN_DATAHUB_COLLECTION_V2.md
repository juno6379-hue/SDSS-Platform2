# 반텐 DataHub 수집 v2

2026-12-30 UTC 기준. 실행 기준은 기존 GeoAI 워크스페이스의 SDSS_Banten_Data_Collection_Codex_Prompt_v2_UI.md다. 구현 브랜치는 codex/banten-datahub-collection-v2이며 GitHub 기준 b935d78db92f4f795ca1fe7091dcaec5108604f5 위에서 기존 작업 사본을 유지했다.

## 반텐 실증

| 단계 | 확인 결과 |
| --- | --- |
| 검색 | BIG 행정경계 MapServer 13번 레이어에서 주 속성과 One Map 반텐 경계 bbox를 이용해 군·시 8건을 지정했다. |
| 원천 수집 | 원본 GeoJSON 22,396,624 B. 원본의 Z 좌표까지 보존했다. |
| 표준화 | 표준 GeoJSON 13,259,938 B. 경도·위도 순서의 CRS84 2차원 좌표로 변환하고 One Map 폴리곤으로 잘랐다. |
| 검수 | 객체 ID 8건 일치, CRS·기하 검사 통과, 기하 수리 0건. EPSG:6933에서 확인한 중첩 면적은 고정 반텐 경계의 99.984178%다. |
| 등록 | 격리 Staging PostgreSQL/PostGIS에서 MultiPolygon과 기관 비공개 카탈로그 레코드를 조회했다. SeaweedFS에서 원본과 표준본을 다시 읽어 바이트 수와 SHA-256을 확인했다. |
| 분석 입력 | LCLUC 경계 참조자료로 연결했다. 운영 AOI 교체와 기관 공개는 별도 승인 대상이다. |

데이터셋 ID는 datahub-1543f34e6d4ea8cdac7253fdd2ffd6fb259781731483da6de1f7136eb7e19de8이다. 원본 SHA-256은 667253880b94fbe655764621e3541dc1e3c2ae26f4285d33d9df3d53d7207654, 표준본 SHA-256은 6963f284426c2ac979671a99a8bbdd87db74e788977297d2c0fc897b15d9e49d다. 행정코드의 시점별 교차표와 법정 경계 승인 상태는 미확인이다.

추가 표본으로 서부 반텐 해안선 2개와 RBI 지명 4개를 입고해 공간 검사를 통과했다. 해안선은 4개 후보 중 2개가 One Map 폴리곤 안에 있었다. DEMNAS는 256×256 F32 GeoTIFF 원본 262,992 B를 보존했으나 정상 범위의 픽셀이 0개여서 수치검사에 실패했다. DEMNAS 표준본 발행 및 등록은 차단 상태다.

기존 서자바 2025 원본으로 새 DataHub 합성 입력을 기존 합성 모듈에 전달했다. 실제 소형 검증창에서 Landsat은 유효 566/679픽셀(83.36%), Sentinel-2는 5,953/6,131픽셀(97.10%)로 두 경우 모두 광학 QA를 통과했다. 센서별 원본 해상도는 각각 30m와 10m/20m였고, 대상 창의 결과이며 각 주의 연간 유효 피복률은 별도 계산 대상이다. 광학 입력 파일이 개별 작업 폴더에 있으면 기존 합성 CLI에 작업 폴더를 --platform, One Map 근거가 있는 저장소를 --boundary-root로 전달한다.
## 제품별 검증 범위

| 제품 | 구현·검증 범위 | 남은 조건 |
| --- | --- | --- |
| BIG 행정경계·해안선·RBI 지명 | ArcGIS REST 객체 ID 고정, 원본 해시, One Map 폴리곤 절단. 반텐 군·시 실증 | 전체 기본도 주제와 지역별 등록 검증 |
| BIG DEMNAS | 공식 ImageServer에서 256×256 F32 TIFF 원본 확보, 값 범위 검사에서 실패 | 정상 수치 응답과 수직 기준면 확인, 기관 등록 |
| Kemendagri | 공식 Permendagri 58/2021 PDF 304,467 B 원본과 SHA-256을 보존했다. 코드 포털 연결은 실패했다. | 공식 연차 코드 파일, BIG 경계 교차표 |
| WFS·OGC API Features | 각각 GetCapabilities/GetFeature와 Collection/Items 구현. 운영자 HTTPS 호스트·레이어 설정 | 승인된 기관 공급원과 실제 원본 실증 |
| Landsat SR | 반텐 2025 STAC 후보, 반사도 및 QA_PIXEL·QA_RADSAT 확인. Landsat 8·9 파일 검사 및 MosaicInput 계약 | 새 원본·전역 유효피복·연차 합성 실증, TM·ETM+ |
| Landsat ST | 반텐 2025 L2SP 후보, 온도·불확실성 및 QA 에셋 검색, 30m 검사와 Kelvin 계수 메타데이터 | 온도 및 불확실성 수치 검수 |
| Sentinel-2 L2A | 반텐 2025 STAC 후보, 12개 반사도 밴드·SCL·보정 XML 확인. 10m/20m/60m 격자 검사 및 MosaicInput 계약 | 새 원본 수집·유효피복·연차 합성 |
| Sentinel-1 GRD | 반텐 2025 IW VV/VH 후보 확인 | 원본 접근·SAR 보정 및 QC |
| Sentinel-3 LST·SST·OLCI·FRP | Copernicus 공식 NTC 컬렉션 ID를 고정하고 반텐 2025 제품별 STAC 후보 1건씩 확인했다. 초기 일부 조회에서는 429가 발생했다. | 제품별 변수·QA 및 원본 실증 |
| WMS·WMTS | 미리보기 분류 | 분석용 원본은 별도 프로토콜로 입고 |

STAC 후보는 장면 존재의 증거다. 전역 유효 피복률은 원본 QA를 적용한 픽셀로 계산하고, 독립 검증은 별도 표본으로 실시한다.

## API와 운영

- GET /api/v1/datahub/collection/sources 및 GET /api/v1/datahub/collection/sources/{source}는 제품·공급원·응답 범위·차단 사유를 반환한다.
- POST /api/v1/datahub/collection/plans는 source, region, start, end, limit를 받는다. One Map 경계와 후보를 계획 SHA-256에 고정한다.
- GET /api/v1/datahub/collection/plans/{plan_id}/status는 품질검사, 등록 ID, 분석 입력 상태를 제공한다. Data Catalog에서 기존 수집계획 ID를 조회할 수 있다.
- 원본 다운로드와 비공개 등록은 운영자 실행 경로다. 명령 예시는 아래와 같다.

    python -m services.datahub.collection_pipeline plan big-admin-district banten 2025-01-01 2025-12-31 --limit 8

    python -m services.datahub.collection_pipeline run <plan-id> --approval <승인-참조> --max-bytes 67108864 --register

- 등록 접속은 SDSS_STORAGE_DSN, SDSS_STORAGE_INSTITUTION, SDSS_STORAGE_BUCKET과 기존 S3 환경변수를 따른다. 설정형 벡터는 SDSS_DATAHUB_VECTOR_HOSTS와 SDSS_DATAHUB_WFS_URL, SDSS_DATAHUB_WFS_LAYER, SDSS_DATAHUB_OGC_URL, SDSS_DATAHUB_OGC_LAYER를 이용한다.
- Compose에는 datahub-collection 볼륨을, Kubernetes 로컬 검증 정의에는 별도 PVC를 추가했다. 본 작업의 실제 화면 검증은 기존 운영 5280과 분리된 5292에서 했다. 예약 실행, 중앙 운영 클러스터 배포와 모델 학습은 시작하지 않았다.
- 5292 실제 브라우저에서 군·시 후보 8건 검색, 기존 계획 ID 조회, 품질검사 통과·원본 크기·비공개 등록 ID 표시를 확인했다. API·합성 회귀시험 9개 및 프론트엔드 빌드 통과. [실증 영수증](../../evidence/datahub/banten-20261230-collection.json).
