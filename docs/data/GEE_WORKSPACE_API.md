# 반텐 GEE 수집·처리 작업공간 API

기존 기관 Data Catalog 인증 세션으로 GEE 수집원과 반텐 검증 현황을 조회한다. 작업공간의 승인 한도와 진행 수치는 기록의 검증 시각을 기준으로 해석한다.

| 화면 | API에서 쓰는 자료 | 확인 범위 |
|---|---|---|
| 수집원 | sources | 공식 프로필의 제품·레이어·밴드·기간·라이선스와 파일에 기록된 실제 메타데이터 확인 시각 |
| 검색·AOI | boundary, workspace/search | SHA-256으로 고정한 반텐 One Map 경계와 제품별 소형 검증창의 장면 메타데이터 |
| 처리 규격 | recipes | 기존 광학 처리기 버전, 코드 SHA-256, 마스크 적용 순서, EPSG:6933의 30m·100m 분석 격자 |
| 승인·전송 한도 | workload | 반텐 2022년 Sentinel‑2 승인 대상으로 기록된 2개 창, 4개 작업, 4,897,064바이트 |
| 작업 모니터 | workload, stages, checks | 검증 시각의 GCS 권한 차단, 생성된 작업과 신규 입고 시도 수, B0~B8·GEE-01~30 추적 |
| 품질·영수증 | results.b3, results.b3_landsat, results.b4, results.b5, results.native_qc, datasets | 기관에 등록된 Sentinel-2 동일 장면·공백 감사, Landsat 동일 장면 검측, 동년 약한 참조 비교, 제품별 원천 표본 QC, Dataset·영수증 ID |
| 등록·활용 | datasets, summary | 기관 카탈로그에 실제 등록된 반텐 GEE 자료와 기관 전체 카탈로그의 KPI |

## 요청과 응답

조회 경로는 **GET /api/v1/datahub/gee/workspace**다. 현재 기관 세션의 Bearer 인증을 요구한다. 카탈로그와 결과는 같은 기관 거래 범위에서 조회한다. 저장소 연결이 끊기면 HTTP 503과 GEE_WORKSPACE_STORAGE_UNAVAILABLE을 돌려준다. 새 화면의 응답은 private, no-store이며 Authorization에 따라 구분된다.

**POST /api/v1/datahub/gee/workspace/search**는 허용된 공개 프로필의 메타데이터만 검색한다. 요청은 source_id, region, start, end, limit을 받으며 region은 banten, limit은 1~8이다. 기간은 종료일을 포함해 하루도 가능하다. 두 날짜의 간격은 최대 366일이다. 예를 들어 gee-sentinel-2-l2a에 2022-07-01부터 2022-07-04를 지정하면 기존 제품 프로필과 소형 검증창을 사용한다. 후보와 배제 이유, 표본 좌표, 추가 후보 가능 여부를 함께 반환한다. 후보별 transfer_byte_cap은 기존 수집기의 소형 표본 상한이며 전역 수집비·관측 품질을 사전에 입증하는 값과 구분한다.

PLAN_READY의 plan_id는 경계 SHA-256, 원천 장면 개정본과 창을 고정한 미리보기 지문이다. 실행용으로 등록하려면 기존 수집 계획과 승인 절차를 거친다. DISCOVERY 요청은 픽셀 다운로드·작업 제출 없이 종료되며 execution_started는 false다. 비공개 기관 자산은 별도 검토가 필요하다. 날짜 또는 제품이 계약에 맞지 않으면 422, 기관 자산 요청은 409를 돌려준다. One Map 또는 공급자 연결이 차단되면 200 응답의 status와 blocker에서 상태를 확인한다.

작업 모니터 수치는 기록을 읽는 시점의 원격 실시간 상태와 구분한다. 2022년 새 Export의 검증 기록에서 생성 작업, 픽셀 전송, QC, Data Lake 등록은 각각 0이었다. 보유 영상으로 확인한 기존 2022년 공백 측정은 별도 기관 등록 결과다. 기록이 배포에 없으면 수치 대신 null, 상태는 UNVERIFIED다. 등록 자료가 아직 없는 기관에는 B3 Sentinel-2 결과 null, B4 빈 배열을 제공한다. 소스 권한 확인 시각·403 응답은 workload.prefix_list_http와 workload.checked_at에서 조회한다.

Landsat 기술 대조는 원천 표본의 공통 유효 픽셀과 QA 일치수를 반환한다. 8개 제품 10개 원천창 결과에서 제공되는 개수·최소·최대·평균은 각 표본의 원천 격자 통계다. 전역 등록과 독립 검증은 별도 상태로 본다. B5의 WorldCover와 Esri 수치는 같은 2021년 경계·30m 격자의 약한 참조 일치도다. MapBiomas 2024와 2020~2023 원본의 확보 범위를 구분한다.

## 검증과 운영 조건

- API 회귀시험에서 미인증 403, 기관 범위, 기간·상한·제품 오류, 임의 승인 필드 거부, 후보 ID 범위, 재검색 지문의 재현성과 공급자 개정본 변경을 확인했다.
- 저장소·공급자 회귀시험은 격리된 대역 구현을 사용했다. 실제 Earth Engine의 반텐 2022-07-03 Sentinel-2 제품 검색에서 후보 1개와 PLAN_READY를 확인했다. 검색 중 픽셀 다운로드나 원격 작업 제출은 발생하지 않았다. 기존 반텐 실자료와 원격 권한 결과는 각각 검증 기록으로 조회한다.
- 기관 자격증명과 GCS 경로는 기존 서버 설정에 둔다. 이 API에서 보안 검토를 받는 Export 제출·취소·재개는 기존 운영자 승인 흐름에 연결해야 한다.
- Docker/Kubernetes는 허용된 소스·전송 권한·QC 기록을 기존 증거 볼륨 또는 검토된 이미지 스냅샷에서 읽는다. One Map 경계는 기존 고정 경계 자산을 사용한다. 원본·결과 파일은 짧은 만료 시간을 가진 기존 기관 경로를 사용한다.

[수집기 검수 기록](GEE_COLLECTOR_PROCESSOR_ACCEPTANCE.md) · [동일 장면과 연차 공백 검증](BANTEN_GEE_B3_B4_ACCEPTANCE.md) · [B4 권한 점검](../../evidence/gee/banten/b4-2022-gcs-worker-recheck.json) · [원천 표본 품질 검수](GEE_BANTEN_NATIVE_PRODUCT_QC.md)
