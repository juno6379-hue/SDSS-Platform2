# 반텐 Earth Engine 공통 수집기

Data Catalog → 신규 수집 → 수집 분야에서 Earth Engine 전체 또는 분야별 제품을 선택한다. 모든 Earth Engine 표본 계획은 현재 고정된 One Map 반텐 경계에서만 생성한다. 제품별 예정 갱신 주기와 원천 밴드·단위를 표시하며, **갱신 구간 적용**은 화면의 검색 기간만 바꾼다. 공급자 자산 확인 기록의 시각은 카탈로그 API에서 확인할 수 있다.

## 제품과 갱신 기준

| 분야 | 연결 제품 | 계획 기준 |
|---|---|---|
| 광학 | Sentinel-2 L2A와 Cloud Score+, Landsat 5·7·8·9 Collection 2 Level-2 SR | 신규 장면·월별·연차. 보관된 5·7은 과거 기간을 탐색한다. |
| 레이더 | Sentinel-1 GRD IW VV/VH와 입사각 | 신규 장면. 입사각은 별도 원천 격자에 남기고 침수 결과는 별도 사건 검증을 요구한다. |
| 열 | Landsat 5·7·8·9 ST, MODIS MOD11A1 | 관측일·월별. Landsat ST는 `L2SP`, 온도 QA 및 포화 QA를 포함한다. |
| 식생 | MOD13Q1 NDVI/EVI, MCD15A3H LAI/FPAR | 16일·4일 제품. 원천 계수와 품질 밴드를 기록한다. |
| 토지피복 | Dynamic World, WorldCover 2020 v100·2021 v200, MapBiomas 4.1 | 장면·연차·컬렉션. WorldCover는 해당 연도의 약한 참조다. 반텐 2024 전역 MapBiomas는 기존 전용 수집·비교를 연결한다. |
| 지형 | SRTM GL1, Copernicus GLO-30 2024_1 | 버전별. GLO-30은 지표면 모델이며 BIG DEMNAS와 별도 출처다. |
| 기후·기상 | CHIRPS 일 강수, ERA5-Land 시간·일, NASA NEX-GDDP-CMIP6 | 일·시간·월·버전. CMIP6 표본은 MIROC6의 historical·SSP245·SSP585를 분리한다. |
| 재해 | NASA FIRMS, MODIS MCD64A1 소실면적 | 탐지일·월 제품. 활성 화재 후보와 소실면적은 별도 결과다. |
| 수자원 | JRC Global Surface Water v1.4, 월별 수역 이력 | 버전·월별 기록. 새 침수의 독립 정답으로 쓰지 않는다. |
| 대기 | Sentinel-5P OFFL NO₂·SO₂·CO·O₃·에어로졸 지수 | 관측일·월별. 대기 기둥량과 지상 측정 농도를 구분한다. |
| 토양·산림 | OpenLandMap 토심별 pH·유기탄소, GEDI L2A 수관고·L4A 바이오매스 | 버전·월별 표본. GEDI 미관측 영역은 결측이다. |
| 기관 자산 | 승인된 고정 Earth Engine 이미지 | 운영자가 자산·밴드·사용승인·라이선스를 서버에 설정한 뒤 버전별로 조회한다. |

[공급자 인증 카탈로그 스냅샷](../../evidence/datahub/banten-gee/catalog.json)에는 자산 ID와 유형, 버전 관련 시각과 제품 링크가 있다. 기관 자산은 서버의 `SDSS_EE_CUSTOM_PROFILE`이 가리키는 운영자 설정 파일로 관리한다. 파일 필드는 `asset` (projects/.../assets/...), `label`, `bands`, `units`, `license`, `approval_ref`다. 사용자는 계획 API로 외부 자산 URL을 직접 입력할 수 없다. 프로젝트 인증 정보는 서버 환경의 SDK 인증 경로에서만 읽는다.

## 반텐 표본 실증

- **공급자 메타데이터.** Earth Engine 인증 연결로 공개 제품 프로필 39개의 자산 ID와 종류를 실조회했다. 동일 위성 컬렉션이라도 SR과 ST, 시나리오별 처리를 별도 프로필로 둔다. 기관 커스텀 자산은 승인 설정이 필요한 별도 항목이다.
- **수신과 기술 검수.** Sentinel-2 L2A, Landsat 7 SR, Sentinel-1 GRD, Landsat 8 ST, MODIS NDVI/EVI·LAI/FPAR, WorldCover 2021, SRTM, GLO-30, CHIRPS, ERA5-Land Daily, NEX-GDDP-CMIP6 SSP245, JRC 수역, OpenLandMap 토양 pH에서 제품 프로필 14개·표본 16개와 보관 페이로드 1,180,828 B를 검수했다. Sentinel-2는 10m 반사도와 20m SWIR·SCL, Sentinel-1은 10m VV/VH와 회전된 입사각 그리드를 따로 보존했다.
- **기관 등록.** 검수를 통과한 14개 제품 표본을 Staging PostgreSQL에 비공개 등록하고, SeaweedFS에서 원천 TIFF·공급자 마스크·메타데이터·정규화 TIFF·QC 영수증의 SHA-256을 확인했다. [등록 ID와 차단 사유](../../evidence/datahub/banten-gee/sample-registration.json)
- **5280 실증.** 기존 카탈로그에서 기후·기상 분야, 갱신 구간, CHIRPS 하루 검색과 승인 대기 계획, WorldCover 2021 연차 표시를 클릭했다. 기존 MapBiomas 반텐 전역 비교 API도 재조회했다. [화면](../../evidence/datahub/banten-gee/collector-5280.png) · [검증 기록](../../evidence/datahub/banten-gee/verification-5280.json)
- **수신 후 차단.** 선택한 MODIS LST 표본에는 유효 주야간 온도, Sentinel-5P NO₂에는 유효 대류권 기둥량, MODIS 소실면적에는 관측 소실일·불확실성 유효값이 없었다. 품질 영수증에 해당 밴드를 기록했고 등록에서 제외했다. 이 판단은 해당 날짜와 소형 표본에 한정된다.
- **회귀 근거.** 일별·합성 제품의 날짜는 관측 시작 시각으로 검색한다. 하루 구간에서도 CHIRPS와 ERA5-Land의 동일 날짜가 검색되는 것을 확인했다. JRC 등의 분수형 유효 마스크는 0보다 큰 값을 유효로 해석해 8비트 정수 변환으로 관측을 잃지 않게 한다. 원천 TIFF는 공급자 응답을 보존하고 정규화본에는 파일 내부 마스크를 둔다.

## 공통 실행 계약

- **검색과 계획**. `GET /api/v1/datahub/collection/earth-engine-catalog`로 제품 정책과 공급자 확인 상태를 조회한다. `GET /api/v1/datahub/collection/earth-engine-refresh?source=...`는 원천이 고정 버전이면 지정 기간, 신규 장면형이면 최근 점검 기간을 제안한다. 기존 `POST /plans`는 승인 담당자가 검토할 고정 자산·버전·기간·One Map 해시·원천 픽셀 창·상한을 만든다.
- **실행과 보존**. 기존 수집 작업의 승인·시작·중단·재개를 사용한다. 공급자 자산 개정 시각과 픽셀 창을 재확인한 뒤 `getPixels`로 원천 픽셀 응답을 받고 별도의 유효 마스크 응답을 보존한다. 해상도와 정수·실수 형식이 다른 밴드는 그룹별로 수신한다. 이 과정에서 Sentinel-2의 10m 및 20m 밴드와 Sentinel-1 입사각 그리드를 임의로 정합하지 않는다. 39개 항목은 원천 공급자 카탈로그 범위다. 기관 자산 설정이 없으면 화면에 차단 조건을 표시한다.
- **품질검사·등록**. 크기·좌표계·정렬·코드 형식·유효 마스크·밴드별 픽셀 범위와 SHA-256을 검사한다. 공급자 마스크가 유효로 표시한 숫자 0을 보존한다. MODIS `SR-ORG:6974`의 원천 TIFF는 그대로 보존하고 분석 사본에는 문서화된 반지름 6,371,007.181m의 Sinusoidal CRS를 사용한다. 적격 표본만 기존 QC 검토 후 기관 비공개 등록 경로를 사용한다. [MODIS 좌표계 기준](https://modis-land.gsfc.nasa.gov/pdf/MODIS_C6_BA_User_Guide_1.0.pdf#page=25)
- **후속 분석**. 표본 마스크 확인은 반텐 전역 커버리지, 월별 합성, 온도 불확실성 기준 충족, 새 연도 학습, 독립 과학 검증 또는 운영 공개와 별도다. 제품별 상세 QA 및 보정은 기존 전용 분석을 통과해야 한다. 갱신 기간 검토와 작업 실행은 별도 단계이며 이번 연결은 자동 수집 예약을 생성하지 않는다.

## 반텐 우선 배치와 유효 관측일 실증

| 제품 | 실제 관측일 또는 자료 기간 | 수집한 자료 | QC 결과 | 원천 수신량 |
|---|---|---|---|---:|
| Sentinel‑2 L2A | 2022-07-03 | 장면 1건의 우선 구간 4개 · 10m B2/B3/B4/B8, 20m B11/B12/SCL | 공백 보완 적격 8,752셀 | 7,000,665 B |
| Landsat 8 SR | 2022-09-03 | 장면 1건의 우선 구간 4개 · 30m 반사도 6밴드, QA_PIXEL, QA_RADSAT | 공백 보완 적격 349셀 | 1,429,693 B |
| Terra MODIS MOD11A1 지표온도 | 2024-08-14 | 낮·밤 지표온도와 품질밴드 4개 | 원천 표본 QC 통과 | 9,346 B |
| Sentinel‑5P OFFL L3 NO₂ | 2024-08-04 | 대류권 NO₂ 수직 기둥 농도 1개 밴드 · mol/m² | 원천 표본 QC 통과 | 8,528 B |
| MODIS MCD64A1 소실면적 | 2023년 10월 월간 자료 | BurnDate와 날짜 불확실성 등 5개 밴드 · 표본 유효 소실 픽셀 16개 | 원천 표본 QC 통과 · 추정 소실일 10월 19~26일 | 5,839 B |

- **광학 선택 기준.** 기존 후보 목록과 SHA-256이 고정된 동일 연도 100m 지원 격자를 사용한다. Landsat 7월 17일 1순위 후보는 사전 검사에서 유효 공백이 없었다. 다음 후보에서 포화·구름·그림자 검사와 필수 반사도 밴드의 공동 유효성을 적용했다. 표의 셀 수는 각 센서가 기존 합성의 품질 공백을 채울 수 있는 면적이다. 연차 합성 갱신과 전역 피복률 재산정은 후속 작업이다.
- **날짜 선택 기준.** 기존 표본에서 필요한 관측이 없었던 3개 제품은 필수 밴드가 동시에 유효한 날짜를 찾아 선택했다. 월간 소실면적의 카탈로그 날짜는 월간 자산 시작일이다. 표본의 추정 소실일은 원본 BurnDate로 계산했다. 지표온도·대기 NO₂·소실면적 실증 범위는 표본 창이다.
- **실행 기준.** 우선 배치와 표본은 공급자 자산·개정 시각·원천 그리드를 고정한 계획으로 수행한다. 승인과 QC를 확인한 결과를 기관 전용 Staging Data Lake에 비공개 등록한다. 자동 예약은 사용하지 않는다.
- **조회 경로.** 기관 인증 후 기존 카탈로그 `GET /api/storage/catalog`에서 공급자, 제품, 관측일, 원천 개정 시각, 품질, 공개 범위와 영수증 ID를 조회한다. 광학 자료는 `광학 공백 보완` 유형이고 계보의 표준 자산에 `recoverable-gap-100m` 및 `optic-gap-quality`가 있다. 상세에서 `수집 영수증 열기`를 선택하면 승인·품질·등록 상태를 연결한다.
- **5280 검증.** 5건 모두 제공기관·제품·반텐·연도와 Dataset ID로 검색했다. 상세의 관측일·공급자 개정 시각·비공개 권한, 계보 해시, 수집 영수증의 QC 결과와 광학 공백 수를 클릭해 확인했다. 검색 결과의 CSV 행과 기관 미인증 요청의 차단을 확인했다. [실행 증거](../../evidence/datahub/banten-gee/priority-validation.json)
- **재현 경로.** `python -m services.datahub.banten_gee_priority_optical sentinel-2 --plan-only` 또는 같은 명령의 `landsat`으로 고정 계획을 확인한다. `services.datahub.banten_gee_valid_observations`는 제품 ID와 증거 JSON 경로를 받아 날짜 후보를 검토하며, `--intake`는 이미 검증된 후보만 대상으로 기존 수집 경로를 호출한다. 승인된 Earth Engine 인증과 반텐 경계·지원 격자가 필요하다.

## 재해·수자원·기후 제품 연결 범위

| 제품 | 반텐 수집기 상태 | 실제 등록 및 활용 범위 |
|---|---|---|
| NASA FIRMS | 활성 화재 탐지 제품 및 원천 자산 연결 | 반텐 활성 화재 픽셀 표본의 수신·QC·등록 대기. 화재 탐지 후보에 사용한다. |
| MODIS Burned Area v061 | 월간 소실면적 제품 연결 | 2023년 10월 표본 1건 등록. 월별 반텐 전역 집계는 후속 작업이다. |
| JRC Global Surface Water v1.4 | 버전별 수역 요약과 Monthly History 별도 연결 | 1984~2021 요약의 5개 밴드 표본 1건 등록. 월별 이력에는 등록 표본이 없다. |
| CHIRPS Daily v2 | 일 강수 원천과 일·월 검색 구간 연결 | 2024-07-01 강수 원천 밴드 표본 1건 등록. 월 누계와 연속 시계열 산출은 후속 작업이다. |
| NASA NEX-GDDP-CMIP6 | MIROC6의 historical, SSP2-4.5 및 SSP5-8.5 프로필 연결 | SSP2-4.5의 2030-07-01 투영 기온·강수 4개 밴드 표본 1건 등록. historical과 SSP5-8.5 표본 등록 및 장기·다중모델 비교는 후속 작업이다. |

5280 신규 수집 창에서 위 8개 프로필을 각각 선택해 공급자 자산 확인 상태를 검증했다. 기관 인증 카탈로그에서 해당 제품별 실물 등록 건수와 영수증을 대조했다. [5280 제품 확인 기록](../../evidence/datahub/banten-gee/priority-source-audit-5280.json) · [기존 표본 등록 근거](../../evidence/datahub/banten-gee/sample-registration.json) · [이번 우선 배치 등록 근거](../../evidence/datahub/banten-gee/priority-validation.json)

구현 [제품 프로필](../../services/datahub/earth_engine_profiles.py) · [공통 조회·표본 수집·검수](../../services/datahub/earth_engine_collector.py)
