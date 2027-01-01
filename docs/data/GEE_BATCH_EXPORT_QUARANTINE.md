# Earth Engine Batch Export와 GCS 격리 입고

## 적용 범위

- **TESTED_SYNTHETIC**. 공급자·공동 저장소를 주입한 테스트로 단일 COG 타일 작업, 재시작과 중복 방지, 취소 경합, 전송 무결성 및 격리 저장을 검증한다.
- **BLOCKED**. 실제 Batch Export와 GCS 전송은 프로젝트의 이용유형·금액 승인, 기관 외부 전송 허용, 관리형 비공개 버킷 및 자격증명이 준비된 뒤 격리 환경에서 별도로 검증한다. 기본 정책은 비활성화다.
- 이 단계의 완료 상태는 `INGESTED_QUARANTINE`이다. 과학 QC, 비공개 Dataset 등록, 모델 적격성, 독립 정확도와 공개 승인은 후속 경로에서 각각 확인한다.

## 워커 계약

| 입력 | 계약 |
|---|---|
| `ExportPolicy` | 서버 고정 staging 환경, Earth Engine 소비 프로젝트, GCS 버킷과 prefix, 픽셀·타일·동시 제출·전송 상한 |
| `ExportPlan` | 반텐 AOI 해시, 원천 설정과 장면 manifest 해시, UTC 시작·종료 제외 일자, recipe·QA·격자·dtype·NoData, 표현식 해시, 목적지 정책 해시 |
| `ExportApproval` | 신뢰할 수 있는 저장소에서 워커가 가져온 기관·계획·승인 revision·reviewer·만료 시각, 비용·권리·GCS 승인과 상한 |
| `GEEExportWorker.step` | 외부 스케줄러나 명시 실행기에서 한 타일 단계만 실행한다. 기본 정책은 호출 자체를 차단한다. 호출부에서 승인 원본, AOI와 recipe를 서버 등록값으로 해석한다. |
| `GoogleExportProvider` | 승인 서비스 계정 세션과 허용 recipe 표현식 resolver를 주입한다. 공개 API는 임의 표현식·URL·버킷·파일경로를 받지 않는다. |

각 타일은 1024×1024 이내의 단일 COG로 제한한다. 분석상 서로 다른 dtype인 출력은 별도 타일 계약으로 분리한다. 생성된 GCS 키는 승인 bucket의 기관/계획/승인 revision/타일 경로에 고정된다. 목록에 하나의 예상 raster만 있어야 하며, 잘린 shard나 다른 결과가 섞여 있으면 차단한다. 예상 전송량은 비압축 배열 크기를 뜻하며 청구 추정치와 구분한다.

## 수동 실행

기존 `Collection.plan`의 식별자로 검토한다. 첫 실행의 기본 모드는 `review`이며 작업 파일을 만들거나 외부 서비스에 요청하지 않는다. `status`도 읽기 전용이다. `step`만 워커의 한 단계를 실행한다.

```powershell
python -m services.datahub.gee_export_cli --collection-plan-id $CollectionPlanId
python -m services.datahub.gee_export_cli status --collection-plan-id $CollectionPlanId
python -m services.datahub.gee_export_cli step --collection-plan-id $CollectionPlanId --scene-index 1
```

- `SDSS_ROOT`와 `SDSS_DATAHUB_WORKSPACE`는 현재 프로젝트와 기존 수집계획 저장소를 가리킨다. 수동 실행 시 `SDSS_GEE_ENABLED=true`, `SDSS_GEE_EXECUTION_ENV=staging`을 명시한다.
- 서버 관리자만 설정하는 `SDSS_GEE_AUTHORITY_DIR`의 `policy.json`과 `approvals/<institution>/<export-plan-sha256>.json`에서 정책과 검토 완료 승인 기록을 읽는다. 관리 경로는 처리 작업이 기록하는 별도의 `SDSS_GEE_EXPORT_WORKSPACE` 밖에서 관리하며 배포 시 읽기 전용으로 마운트한다. 기관은 기존 `SDSS_STORAGE_INSTITUTION` 설정을 사용한다.
- 실제 한 단계 실행에는 정책과 일치하는 `SDSS_GEE_GCS_BUCKET`, 기존 비공개 ObjectStore 설정과 승인된 ADC 세션이 필요하다. 초기 사용에 개인 사용자 로그인이 필요하지 않다. `step --pause`는 승인된 작업의 로컬 상태만 중단하며 `step --cancel`은 원격 operation 취소 확인에 쓴다.
- CLI는 승인된 Sentinel‑2, Landsat 8/9 광학 프로필에 한해 장면/창을 한 번에 한 항목씩 선택한다. 레시피는 반사도 보정을 하지 않고 원천 DN과 QA 값을 32비트 정수로 손실 없이 저장하며 NoData는 -1로 별도 표시한다. 다운로드 원본 파일과는 구분되는 AOI 추출물이다.
- 검토 단계에서 기존 계획 해시, 실제 One Map 경계·격자, 제공자 컬렉션과 밴드 전체, 관측일 범위를 확인한다. 승인된 실행 단계의 제출 직전에는 이번 scene의 제공자 수정 시각과 실제 밴드 격자를 다시 조회한다.
- 실제 반텐 Sentinel‑2 2022 우선 계획 첫 창은 오프라인 검토에서 2개 원천 밴드군과 비압축 배열 4,426,372바이트 예상량을 확인하고 비용·GCS 승인 대기 상태로 반환했다. Landsat 우선 창 1·2번은 One Map 밖까지 걸쳐 있어 거부됐고, 3·4번은 각각 1개 원천 밴드군과 비압축 배열 834,720바이트 예상량을 확인하고 승인 대기에 두었다. 이 검토는 ADC 및 공급자 호출 없이 기존 수집계획만 읽었다.

## 장애 복구와 검증

1. 승인과 전송 상한을 확인하고 동일 작업에 결정적 requestId를 만든다. 공급자 요청 전에 제출 의도와 보수적 동시 제출 예약을 체크포인트에 기록한다.
2. 응답이 유실되면 동일 description의 기존 operation만 찾는다. 확인되지 않은 상태에서 새 요청을 제출하지 않는다. 취소 요청은 provider의 최종 취소 상태가 확인될 때까지 구분한다. 경합으로 완료된 자료는 전송하지 않는다.
3. 정확한 GCS generation과 메타데이터의 바이트 수를 고정하고 읽는다. generation 조건과 응답을 확인하며, 스트리밍에서 CRC32C·바이트 수·SHA-256을 검산한다. 중단된 전송마다 예약 바이트를 보수적으로 반영한다.
4. 임시 파일을 검증한 다음 덮어쓰기 없이 로컬에 입고한다. COG, CRS, affine, 크기·밴드 수·dtype·NoData 검증이 필요하다. 기존 ObjectStore의 기관별 SHA 주소와 put/readback으로 동일 내용을 확인한다.
5. 기관 작업 기록에 격리 상태를 남긴다. 자체적으로 Dataset 노드나 모델 승인·공개 결과를 생성하지 않는다.

## 시험과 공식 자료

`python -m pytest tests/data_lake/test_gee_export.py tests/data_lake/test_gee_export_cli.py -q`

시험은 합성 COG, mock 공급자, mock 공동 저장소만 사용하며 신규 프로젝트·버킷·클라우드 작업을 만들지 않는다.

- 요청 중복 방지와 pinned grid. [Earth Engine image export](https://developers.google.com/earth-engine/reference/rest/v1/projects.image/export)
- 비동기 취소와 operation 조회. [Earth Engine operation cancel](https://developers.google.com/earth-engine/reference/rest/v1/projects.operations/cancel)
- immutable generation 조건과 CRC32C. [Cloud Storage request preconditions](https://cloud.google.com/storage/docs/request-preconditions), [Cloud Storage 검증](https://cloud.google.com/storage/docs/data-validation)
