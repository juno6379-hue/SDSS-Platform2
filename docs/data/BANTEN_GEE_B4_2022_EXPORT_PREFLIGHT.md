# 반텐 2022년 B4 승인 배치 사전검증

## 2027-01-02 10:37–10:39 KST 추가 확인

같은 작업자 ADC로 발급한 토큰의 버킷 실효 권한 검사에서 생성·읽기·목록 권한이 모두 비어 있었고, 승인 경로 목록은 `storage.objects.list` 부족으로 HTTP 403이었다. 별도의 기존 읽기 자격으로 확인한 버킷 IAM 정책은 HTTP 200이었다. 객체 역할 바인딩 두 항목에 작업 계정이 없었다. 프로젝트 IAM 정책 읽기는 HTTP 403이었으며, 작업자의 실효 권한 확인은 별도의 테스트로 완료했다. 버킷 공개 차단과 균일 접근 제어가 적용 중이다. 신규 Export·입고 작업은 0건이다. [권한 검사 증거](../../evidence/gee/banten/b4-2022-gcs-worker-recheck.json)

## 2027-01-02 09:23 KST 추가 확인

기존 ADC로 작업자 토큰을 다시 발급했다. 버킷 객체 권한 검사는 HTTP 200에 부여 권한 0개를 반환했고, 승인 경로 목록은 HTTP 403 (`storage.objects.list`)이었다. 2개 창·4개 작업·4,897,064바이트 승인은 유지된다. 원격 제출·수신·신규 QC·Data Lake 등록은 0건이다. [검사 응답](../../evidence/gee/banten/b4-2022-gcs-worker-recheck.json)

## 작업자 토큰 복구 후 GCS 재검증

| 명령서 단계 | 현재 판정 | 실측 근거 |
|---|---|---|
| GEE‑05 · 작업자 ADC | VERIFIED_REAL | 작업자 토큰 발급, Earth Engine 작업 목록 HTTP 200, 승인 장면의 메타데이터 조회에 성공했다. |
| GEE‑06 · GCS 입고 권한 | BLOCKED | 작업자 자격으로 객체 생성·읽기·목록 권한을 검사했다. 세 권한이 모두 반환되지 않았고, 실제 승인 prefix 조회에서 `storage.objects.list` 부족으로 403을 받았다. 관리자 자격의 버킷 정책 조회도 해당 작업 계정의 직접 저장소 역할이 없음을 확인했다. 공개 차단과 Uniform access는 적용돼 있다. |
| GEE‑04 · 승인 범위 | VERIFIED_REAL | 작업자 자격으로 동일 생산 장면, 두 창, One Map 경계, 원천 격자를 재대조했다. 2,448,532바이트씩 총 4,897,064바이트, 4개 작업의 범위다. |
| GEE‑09 · 신규 입고·QC·등록 | NOT_STARTED | 신규 원격 작업과 수신은 0건이다. GCS 객체 생성·읽기·목록 권한을 확인한 뒤 승인 범위의 처음 미제출 작업에서 재개한다. |
| B4 / GEE‑17 · 5280 | VERIFIED_REAL · 기존 기준 | 기존 One Map 100m 등록본의 유효 568,457셀·잔여 공백 367,134셀, 지도·다운로드 SHA-256·계보를 다시 검증했다. 새 Export의 추가 유효 셀은 미측정이다. |

기관 관리자는 **승인된 버킷 자체의 권한 화면**에서 지정된 작업 서비스 계정을 선택해 **Storage Object Creator**와 **Storage Object Viewer**를 부여한다. 권한을 저장한 뒤 기존 작업자 ADC로 지정 prefix의 실효 권한을 재검증한다.

[작업자 IAM·5280 실측 증거](../../evidence/gee/banten/b4-2022-gcs-worker-recheck.json) · [Cloud Storage 버킷 권한 검증](https://docs.cloud.google.com/storage/docs/json_api/v1/buckets/testIamPermissions)

## ADC 설정 후 재점검

| 단계 | 현재 상태 | 실제 확인 |
|---|---|---|
| GEE‑05 · ADC 및 프로젝트 | VERIFIED_REAL · 로그인 및 프로젝트 역할 | Windows ADC 원계정 토큰 갱신, 정확한 작업 계정 존재와 활성 상태, 작업 계정의 Earth Engine Resource Writer 및 Service Usage Consumer 역할을 확인했다. |
| GEE‑05 · 작업 계정 토큰 | BLOCKED · HTTP 403 | 로그인한 Google 계정의 작업 계정 대행 요청에서 `iam.serviceAccounts.getAccessToken` 권한이 거부됐다. 승인 관리자는 대상 서비스 계정에서 ADC 로그인 계정에 Service Account Token Creator를 부여한다. |
| GEE‑06 · GCS | VERIFIED_REAL · 비공개 설정 / BLOCKED · 작업 권한 | 버킷 메타데이터 HTTP 200, 공개 액세스 방지 적용과 Uniform access를 확인했다. 버킷 정책의 작업 계정 직접 부여에 Storage Object Creator와 Storage Object Viewer가 모두 빠져 있다. 작업자 ADC 토큰이 발급된 뒤 실제 생성·목록·조회 권한을 다시 테스트한다. |
| GEE‑04 · 계획 | VERIFIED_REAL · 비활성 계획 대조 | 원천 생산 식별자·두 창·One Map 경계·10m/20m 네 작업을 재고정했다. 각 창의 상한은 2,448,532바이트이며, 총 4,897,064바이트다. 비압축 배열은 562,208바이트다. |
| GEE‑09 · 입고 | NOT_STARTED | 제출 0건, 신규 수신 0바이트, 신규 QC·Data Lake 등록 0건이다. |
| B4 / GEE‑17 · 5280 | VERIFIED_REAL · 기존 기준 대조 | 100m 기준의 유효 568,457셀과 잔여 공백 367,134셀, 카탈로그·LCLUC 화면의 기존 지도 및 다운로드 해시를 다시 확인했다. 새 Export로 인한 추가 유효 셀은 미측정이다. |

예약 실행이나 원격 IAM 정책 변경은 수행하지 않았다. 버킷 역할을 적용하고 작업자 토큰을 확인할 때까지 비활성으로 준비한 두 계획을 유지한다. 실제 제출 직전 공급자 자산 버전과 창·격자를 다시 대조한다.

[ADC·IAM·5280 확인 증거](../../evidence/gee/banten/b4-2022-adc-iam-recheck.json) · [서비스 계정 대행 권한](https://docs.cloud.google.com/docs/authentication/use-service-account-impersonation) · [GCS IAM](https://docs.cloud.google.com/storage/docs/access-control/iam)

## 최초 사전검증

사용자가 Sentinel‑2 2022년 2개 창, 4개 작업, 1회 최대 4,897,064바이트의 전송을 승인했다. 전체 재전송은 승인 범위에 포함되지 않는다. 검토 단계에서 최초 공개 계획의 SHA-256과 두 창의 지문을 일치시켰다.

| 명령서 기준 | 판정 | 근거 |
|---|---|---|
| §4.1 · §4.2 · GEE‑02/05 | VERIFIED_REAL · 원천 조회 및 전송 승인 확인 | 승인된 두 창의 대상 장면은 Earth Engine 조회 HTTP 200이다. 6밴드와 SCL, 취득 시각과 10m·20m 원천 격자를 확인했다. |
| §4.2 · GEE‑04 | BLOCKED · 원천 버전 재고정 | 공급자의 자산 수정 시각이 기존 승인 계획과 달랐다. 생산본 ID, 동일 좌표, One Map 포함 여부, 원천 격자, 총 4개 작업과 4,897,064바이트 상한을 재확인해 새 검토안을 작성했다. |
| §6.1 · GEE‑05/06 | BLOCKED · 작업자 인증과 GCS 목적지 필요 | 현재 5280 작업 환경에서 ADC, 승인 GCS 버킷·prefix, 서버 정책을 확인할 수 없었다. 기존 GEE 조회 자격으로 프로젝트 IAM을 검사한 결과는 HTTP 403과 OAuth 범위 부족이다. GCS 버킷 목록도 HTTP 403이었다. 이 응답만으로 프로젝트의 실제 IAM 부여 여부나 버킷 존재 여부는 판정할 수 없다. |
| §6.1–6.3 · GEE‑09 | NOT_STARTED · 신규 수집·QC·등록 | 원격 Export 제출 0건, 신규 픽셀 수신 0바이트다. 이를 입력으로 한 QC와 Data Lake 등록은 아직 시작하지 않았다. |
| §10.1 B4 · §10.2 GEE‑17 | VERIFIED_REAL · 기존 기준 재조회 / 신규 개선 미측정 | 5280에서 기존 결과의 경계·유효 셀·전후 지도·GeoTIFF 해시·계보를 다시 대조했다. 새 Export 이후의 품질 변화는 자료 입고 후 측정한다. |

[사전검증과 5280 증거](../../evidence/gee/banten/b4-2022-approved-export-preflight.json) · [승인 전 계획·산정 근거](BANTEN_GEE_B4_EXPORT_REVIEW.md)

## 5280에서 재확인한 기준값

동일 One Map 경계, EPSG:6933 100m 격자 935,591셀 중 최근 등록된 2022년 검토 결과의 물리 피복은 **935,587셀**이다. 보유 자료 보완을 반영한 유효 관측은 **568,457셀(60.76%)**, 잔여 유효 관측 공백은 **367,134셀**이다. 80%까지 180,016셀을 추가로 확보해야 한다. 같은 검토 Result의 GeoTIFF 해시는 이전 Data Lake 등록 당시와 일치했다. 이 값은 다음 Export 배치의 비교 기준으로 사용한다.

## 실행을 재개할 조건

- 기관 관리자가 승인한 **비공개 GCS 버킷과 prefix**를 서버 정책에 지정한다. Export 주체의 객체 생성과 입고 주체의 객체 목록·읽기 권한을 설정하고, 지정된 대상에서 확인한다. [Cloud Storage 권한 확인](https://docs.cloud.google.com/storage/docs/json_api/v1/buckets/testIamPermissions)
- 작업자 ADC를 연결해 Earth Engine 프로젝트의 `earthengine.exports.create` 및 Service Usage 권한, GCS 목적지와 사용량 정책을 확인한다. 기존 로그인에서의 메타데이터 HTTP 200은 Export 권한 판정에 사용하지 않는다. [Earth Engine Export 권한](https://developers.google.com/earth-engine/reference/rest/v1/projects.image/export)
- 로컬 `data/staging/banten-gee-b4-export/2022-review-cb5025cf13010a56.json`의 재고정 검토안과 승인된 목적지 정책을 검토한다. 실제 제출 직전 공급자 버전이 다시 바뀌면 지문을 다시 검증한다. [Batch 실행·중단·격리 전송](GEE_BATCH_EXPORT_QUARANTINE.md)
- 승인된 네 작업의 파일·generation·CRC32C·SHA‑256을 확인하고, native SCL과 6밴드를 검수한 자료만 기존 Data Lake에 비공개 등록한다. 5280의 568,457셀 기준에 새 유효 셀을 중복 없이 합쳐 같은 100m 격자에서 차이를 측정한다.
