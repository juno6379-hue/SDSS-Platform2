# 반텐 GEE Collector·Processor·GeoAI 검수

현재 B0–B8, 수용시험과 메뉴 연결은 [GEE 작업공간 통합 검수](GEE_WORKSPACE_INTEGRATION.md)를 참조한다.

후속 B3 동일 장면 검증과 B4 전역 공백 전후 결과는 [반텐 GEE B3·B4 수용시험](BANTEN_GEE_B3_B4_ACCEPTANCE.md)에 기록했다. 아래는 시작 커밋 `77c912f`에서 진행한 초기 Processor 검수다.

기준 브랜치는 `codex/banten-datahub-collection-v2`이며 시작 커밋은 `77c912f`다. 작업 요구사항은 `SDSS_GEE_Collector_Processor_GeoAI_Codex_Prompt.md`의 제품·처리·입고·모델·인수시험 절을 적용했다. 기존 5280은 반텐 자료의 메뉴 연동 화면을 제공한다. Processor·저장소 시험은 5364와 격리 Kubernetes에서 수행한다.

## 실제 처리와 승인 범위

| 원천 | 검토 창 30m 결과 | 기존 100m 품질 공백 재현 | 배포·독립 검증 |
|---|---|---|---|
| Sentinel‑2 L2A, 2022-07-03 | 유효 97,604 / 102,400셀, 물리 피복 102,330셀, 4구간 | 적격 8,752셀 | 미승인·미측정 |
| Landsat 8 SR, 2022-09-03 | 유효 7,504 / 70,189셀, 물리 피복 70,189셀, 4구간 | 적격 349셀 | 미승인·미측정 |

- 센서별 DN을 한 번만 보정하고 QA를 원천 격자에 먼저 적용한다. 30m/100m 반사도, 지수, 관측 지원 정보와 원천 해상도 COG를 각각 보존한다. 모든 수치는 승인된 우선 구간에서 측정했다. 기존 반텐 전역 연차 합성과 기준 유효 피복률 갱신은 별도 단계다.
- 네 전처리 결과의 COG 144개와 manifest·receipt 8개를 SeaweedFS에서 SHA-256으로 다시 읽었다. 기관 Staging의 PostgreSQL/PostGIS에서 각 원본 Dataset → 처리 Job → 검토 Result 관계를 조회했다. 자료 공개 상태는 `PENDING_REVIEW`다. [등록·해시 검증](../../evidence/gee/banten/staging-processor-readback.json)
- 실제 일별 기후 표본에서 CHIRPS v2 강수, ERA5-Land 기온·강수, MIROC6 SSP2‑4.5 기온·강수의 단위를 검산했다. 세 제품의 관측 추정, 재분석, 미래 전망을 구분했다. 1일 표본으로 월 누계·기후 추세·BMKG 독립 검증을 판단하지 않는다.
- 기존 기관 승인과 별도로 공통 모델의 독립 검증·운영 승인 Gate를 유지한다. 실제 6개 모델의 필수 준비도는 제품 단순 등록 건수로 계산하지 않는다. 2022년 반텐의 전역·독립 입력 부족으로 6개 모델 모두 차단 상태다.
- 자동 예약, 실제 GEE Batch Export, 광역 전송, 재학습, 운영 배포를 시작하지 않았다. 현재 GCS 경로는 기존 소스 계획·One Map·별도 승인·상한과 일치하는 경우에만 운영자가 수동 명령으로 사용할 수 있다. 실제 GCS 경로에 대한 사업 권한은 별도 확인이 필요하다.

## 실행 경로

1. 기존 DataHub에서 기관 인증 후 반텐 공백 자료를 선택한다. **전처리 계획 확인**은 자료 ID와 검증 격자로 등록 노드·객체 해시·원천 버전·Recipe 코드를 동시에 고정한다. 계획 확인은 작업을 제출하지 않는다.
2. 로컬 실증 Processor는 승인 원본의 기술 QC, 기존 One Map ROI와 지원 격자 해시를 검사한 후 별도의 검토 폴더에만 기록한다. 숙련 운영자가 원본과 산출물의 pin, 사업 범위와 byte cap을 확인한다.
3. `services.datahub.gee_staging_review`의 작업자는 명시적으로 허가된 staging에서만 처리 결과를 적재한다. SHA·크기 전체를 다시 읽고 기존 PostgreSQL/PostGIS 계보와 SeaweedFS 객체에 비공개 Result를 기록한다. 승인 파일의 기관, 만료, 선정 계획, 산출물 manifest 해시와 byte cap이 모두 필요하다.
4. `GET /api/v1/datahub/gee/processor/results/{result_id}`와 기존 계보 API의 동일 Dataset·Job·Result를 카탈로그/툴박스/MLOps와 WebGIS·GeoLLM·Reports 입력 근거에서 재조회할 수 있다. 최종 지리 분석 보고서와 새 운영 모델의 발행은 별도 승인 대상이다.
5. `GET /api/v1/toolbox/models/{model_id}/input-readiness`는 같은 기관 카탈로그와 해당 기간으로 평가한다. `POST .../input-plan`은 읽기 전용 입력계획이며 가공 피처를 선택할 때 권한이 검증된 원천 Dataset ID도 포함한다. 필수 요건이 만족돼야 계획 지문을 반환하며 모델 학습이나 배포는 요청하지 않는다.

[공개 원천 메타데이터 재확인](../../evidence/gee/banten/source-probe.json) · [반텐 전역의 기존 연차 기준](../../evidence/gee/banten/regional-optical-baseline.json) · [일별 기후 표본](../../evidence/gee/banten/daily-climate-samples.json) · [API 명세](../../evidence/gee/banten/openapi-workbench.json)

[광학 Processor 재현](GEE_OPTICAL_PROCESSOR.md) · [Batch/GCS 격리 전송](GEE_BATCH_EXPORT_QUARANTINE.md) · [6대 모델 준비도](GEE_TOOLBOX_INPUT_READINESS.md) · [등록자료 화면 연계](BANTEN_GEE_WORKSPACE_HANDOFF.md)

## 수용시험 판정 범위

| 기준 | 상태와 근거 |
|---|---|
| GEE-01~04 | 기존 Collector 경로, 공개 메타데이터, 품질 확인된 등록 입력·One Map·원천 버전·Recipe를 고정하는 dry-run을 검증했다. 실제 외부 쓰기 권한은 별개다. |
| GEE-05~10 | 기관 인증, 로컬 조회/등록 권한, 승인 상한·기한, 콘텐츠 해시를 검사한다. 원격 429/모호 응답, 재조정·취소, generation·CRC32C 및 격리 입고는 합성 검증이다. 실제 GCS 원격 작업·원격 재개 및 기관 간 RLS 상호검증 전체는 별도 단계다. |
| GEE-11~13 | 실제 등록부·카탈로그 E2E와 보유 Sentinel‑2·Landsat의 출처 QA·해상도·기존 공백 수치를 검증했다. 정확히 같은 시각·장면의 별도 STAC 원본이 없어 두 공급 경로의 픽셀 편향/RMSE는 미산정이다. |
| GEE-14~16 | 기존 Landsat ST, Sentinel‑1 IW, GLO‑30 보유 표본과 연결을 확인했다. 이번 Processor에서의 제품별 전역 유효성·현장 온도·홍수·수직 기준면 검증은 미완료다. |
| GEE-17~20 | 기존 연차 QA를 읽고 2022 우선 4구간을 재현했다. 신규 2021/2025 광역 합성, MapBiomas 2020~2023 신규 래스터 검수 및 KLHK 공간 원본·공식 분류 대응표 검토는 별도 범위다. 기존 MapBiomas 2024와 Esri 공통 격자 결과는 유지했다. |
| GEE-21~25 | 원천 및 산출물 pin·QC, 소형 일별 기후 단위, 6대 모델 입력 부족 및 후보 차단을 시험했다. 기관 승인 라벨, 독립 표본, 공식 자료가 필요한 실모델 학습·특화분석은 막혀 있다. |
| GEE-26~28 | 5364 실브라우저에서 같은 Dataset·Job·Result를 Toolbox, MLOps, WebGIS, GeoLLM, Reports & RDTR로 이동하고 1920/1366/1280/390px·125% 확대·재인증을 확인했다. [브라우저 검증](../../evidence/gee/banten/browser-staging.json) COG 다운로드는 기존 기관 파일 서명 경로를 사용한다. 새 환경에서 전역 COG 렌더링·다국어 질의가 직접 Processor Result를 계산하는 것은 별도 범위다. |
| GEE-29 | 5364 Docker와 격리 Kubernetes에서 동일 Dataset·Job·Result를 조회했다. Pod 교체 뒤 Sentinel‑2 30m 유효 97,604셀, 목록 자산 38개, manifest SHA-256과 LCLUC 차단 상태가 유지됐다. 운영 배포와 실제 원격 EE 작업 복구는 별도 승인 범위다. [Pod 교체 검증](../../evidence/gee/banten/kubernetes-restart.json) |
| GEE-30 | D1~D21 계약 원문과 합격 기준 미확보. 개별 산출물 번호별 확정·책임기관·공개 승인은 보류한다. |

## 격리 배포와 CI

Docker에서는 동일 출처 프록시로 `/api/v1/datahub/gee/` 및 `/api/v1/toolbox/`를 기존 운영 API로 보낸다. Kubernetes 검증 매니페스트는 `deploy/kubernetes/gee-processor-staging.json`이다. 시험 이미지를 격리 노드의 로컬 캐시에 준비하고 승인된 스테이징 저장소 Secret과 기존 SeaweedFS에 연결되는 `objects` EndpointSlice를 제공한 뒤 적용한다. Secret 데이터와 EndpointSlice의 실주소는 Git에 저장하지 않는다. 기존 5280과 다른 Kubernetes Deployment는 그대로 유지한다. 이 매니페스트에는 예약이나 자동 Export 작업이 없다.

공개 CI와 비공개 VectorDB 실증을 구분했다. 검토된 증거 파일의 원래 해시를 유지하도록 체크아웃 줄바꿈 변환을 막았다. 공개 CI는 비공개 SQLite가 없을 때 접근 차단을 확인하고, 기관 비공개 시험에서는 동일 SHA의 실제 파일로 122청크와 7문서를 검증한다. [이식성 증거](../../evidence/gee/ci-evidence-portability.json)

기술 계약 확인 [Earth Engine Batch Export](https://developers.google.com/earth-engine/reference/rest/v1/projects.image/export) · [Cloud Storage 객체 메타데이터·generation](https://cloud.google.com/storage/docs/metadata)
