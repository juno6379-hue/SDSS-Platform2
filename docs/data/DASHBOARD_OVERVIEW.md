# 통합 현황판과 1차 6개 주

기존 대시보드의 KPI, 지도, 모델, 수집·작업, 결과 링크를 로컬 API에 연결했다. 개발 레거시 서버가 중단되어도 기관 API에서 조회한 수치는 표시한다. 조회 실패가 빈 목록이나 0건으로 바뀌지 않는다.

| 화면 | 읽는 근거 | 해석 범위 |
| --- | --- | --- |
| 6개 주 지도 | `/api/lcluc/boundaries` | One Map/BIG의 기록된 주·군·시 경계. 주 이름·군/시 이름, 시점 및 범위는 지도에서 확인한다. |
| 폴백 지도 | 번들의 해시 고정 `first-group-provinces.geojson` | geoBoundaries/OSM 2017 ADM1만 표시한다. 군·시 또는 One Map 경계로 표기하지 않는다. |
| 등록 데이터셋·관측일·도넛 | 인증된 `/api/storage/catalog` | 현재 기관 등록부 조회 범위. 관측일은 데이터셋의 관측 시점이며 API 조회 시각이나 등록일과 별개다. 토큰은 컴포넌트 메모리에 유지한다. |
| 모델 후보 및 승인 | `/api/mlops/lifecycle?evidence_kind=real&limit=100` | 실제 자료가 연결된 기관 후보의 검증·승인 대기·활성 상태. 후보 수를 독립 정확도나 운영 서비스 수로 집계하지 않는다. |
| 최근 기관 작업 | `/api/jobs?limit=100` | 최근 응답 최대 100건. 목록 0건과 실행 차단은 각각 판정한다. |
| 수집·품질 근거 | `/api/collection-progress` | 고정 검증 이력을 조회한다. 기한이 지난 수치는 미확인으로 표시한다. 수집 상세 연결도 같은 API를 사용한다. |
| 제품별 발행 상태 | 반텐 `/api/lcluc/banten-province-display`의 `optical`, 다른 주 `/api/lcluc/province-optical/{region}` | 공개된 Sentinel-2·Landsat 최신 연도 영상의 표시 유효율. 일부 관측창이면 범위를 따로 표시한다. |
| 공통 결과 | `/api/common-results?limit=100` | 등록된 최근 결과 수. 공통 결과 화면의 검토 근거가 승인과 과학 분석의 기준이다. |
| 서비스 확인 | `/api/health`, `/api/storage/status` | 로컬 API 응답과 기관 저장소 설정 상태. `/api/storage/status`의 설정 표시는 버킷 동작이나 서비스 전체 가동 증거가 아니다. |

지도 목록과 마커는 같은 선택을 사용한다. 초기 화면에서 주 6개를 표시하고, 주 선택 시 표시 범위로 이동한다. `첫 그룹 전체 보기`가 선택과 범위를 초기화한다. `WebGIS에서 보기`는 선택한 주의 범위를 기존 지도·분석 메뉴에 전달한다. 실제 위성영상의 발행 유효율과 독립 검증 과학 지표는 각각 발행 현황과 정확도 검증센터로 연결한다.

## 검증

- `VERIFIED_REAL` 최종 5280 버전의 1280px·390px 화면에서 지도 안에 6개 주 이름을 확인했다. 반텐 2025년 Sentinel-2 발행 유효율 80.22%와 Landsat 92.70%가 기존 발행 목록에 연결됐다. 경계 재조회로 장애 후 One Map 표시를 복구했다. [최종 화면 증거](../../evidence/ui/workspaces-5280/final-dashboard-smoke.json)

- `VERIFIED_REAL` 5280 화면은 검수된 One Map 주 6개·군·시 129개를 표시했다. 기관 읽기 인증 후 등록부 22건과 KPI가 일치했다. 1280px·390px에서 수평 넘침은 0px였다. [검증 기록](../../evidence/ui/dashboard-overview/store-layout-fallback.json) · [대시보드 화면](../../evidence/ui/dashboard-overview/dashboard-1536.png)
- `VERIFIED_REAL` 5317에서 5280 API를 연결한 실제 브라우저로 각 주 선택, 활성 마커, 지도 초기화, 반텐 WebGIS 연결, 모델·카탈로그·기관 작업 KPI, 수집 상세 이동을 확인했다.
- `TESTED_SYNTHETIC` 5280 브라우저에서 One Map와 기관 작업 조회에 HTTP 503을 주입했다. 공개 ADM1 주 경계 6개와 작업 수 미확인 표시를 확인했다. 주입 해제 후 새로고침으로 실제 기관 작업 0건을 다시 표시했다. [장애와 복구 기록](../../evidence/ui/dashboard-overview/store-layout-fallback.json)
