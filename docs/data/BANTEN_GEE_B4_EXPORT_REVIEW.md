# 반텐 Sentinel-2 공백 후속 Export 검토

원본 명령서 §4.2, §5.2, §6.1, §10.1 B4 및 수용시험 GEE-17의 준비 범위다. 반텐 2022 → 2021 → 2025년 순서로 One Map 경계와 EPSG:6933 100m 기준을 고정했다. **실제 확인**은 보유 자료의 피복과 공식 GEE 장면 메타데이터이며, **승인 대기**는 외부 Batch Export 및 그 자료의 픽셀 검수다.

2022년 우선 배치의 전송 상한은 승인됐다. 이번 실행은 프로젝트·GCS 권한과 원천 버전 재검증에서 멈췄다. 최신 판정은 [2022년 승인 배치 사전검증](BANTEN_GEE_B4_2022_EXPORT_PREFLIGHT.md)에 기록했다.

## 연도별 작업량

| 연도 | 유효 피복 80%까지 필요한 100m 셀 | 첫 소형 배치 | 비압축 배열 | 1회 권고 전송 상한 | 전체 1회 재전송 포함 |
|---|---:|---:|---:|---:|---:|
| 2022 | 180,016 | 2창·4작업 | 562,208 B | 4,897,064 B | 9,794,128 B |
| 2021 | 47,300 | 2창·4작업 | 560,512 B | 4,894,944 B | 9,789,888 B |
| 2025 | 6,755 | 2창·4작업 | 559,144 B | 4,893,234 B | 9,786,468 B |

첫 소형 배치는 연도별 잔여 공백 288셀에 footprint가 겹친다. 실제 유효 증가량은 미측정이다. 전체 검토 범위의 SHA-256은 `3539f92bc3f187a7e1adf00b26c2e5192c06f1f05793be2a8c4c0d4ea0daced2`다. 6개 창이 기존 Batch Export CLI의 오프라인 계획 검증을 통과했고, 두 격자의 배열 전송량이 계산값과 일치했다. [승인 범위와 전송량 증거](../../evidence/gee/banten/b4-export-plan-review.json)

| 연도 | 80% 도달에 필요한 모든 대상 셀이 유효하다고 가정한 탐색 규모 | 비압축 배열 | 1회 권고 전송 상한 | 후보·격자 제한 때문에 계획 범위 밖인 잔여 셀 |
|---|---:|---:|---:|---:|
| 2022 | 220창·440작업 | 389,349,300 B | 948,060,065 B | 23,078 |
| 2021 | 72창·144작업 | 96,758,976 B | 271,943,664 B | 13,633 |
| 2025 | 13창·26작업 | 15,691,560 B | 46,877,426 B | 9,929 |

두 번째 표는 모든 대상 셀이 구름·그림자·밴드 QC를 통과한다는 가정으로 계산한 작업량이다. 현재 지원 범위의 한 승인 배치당 최대 32개 작업으로 나누어 산정했다. 승인 요청은 먼저 2022년도 4개 작업에 한정하고, 실제 QA에 근거해 다음 배치와 계절별 후보를 확정한다.

## 계획과 실제 작업의 차이

- 기존 후보로 고정한 GEE Harmonized Sentinel-2 31개 장면의 정확한 asset ID, 수정 시각 및 원천 밴드 격자를 읽었다. 날짜는 후보별 7월 초에 한정된다. 메타데이터 조회는 동일 장면의 광학 픽셀·구름·그림자 검수를 대신할 수 없다. [Harmonized Sentinel-2 공식 카탈로그](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED)
- 100m 격자의 실제 잔여 공백 셀을 후보 footprint와 겹치고, 해당 장면으로 이미 전처리·검수한 2022년 셀은 신규 잠재 개선량에서 빼고 평가한다. 감사 격자에서 겹치지 않는 창을 사용하며, 지오메트리와 원천 격자 정렬 모두 One Map 안에 드는 창만 계획한다. 이 정책으로 다룰 수 없는 경계 셀이나 후보 부족 셀은 별도 집계한다.
- 작업당 10m B02/B03/B04/B08와 20m B11/B12/SCL 그룹을 별도 COG로 처리한다. 기존 Batch Worker가 사용하는 손실 없는 `int32` 및 `NoData=-1` 값을 기준으로 원천 배열을 계산하며 출력 격자를 재표본화하지 않는다. 두 해상도 그룹은 두 작업으로 집계한다. 100m 셀의 잠재 적용량은 중복하지 않지만, 원천 격자로 맞춘 파일 경계 여유와 그룹별 바이트는 각각 예산에 포함한다. [Earth Engine Export 격자](https://developers.google.com/earth-engine/guides/exporting_images)
- 1회 권고 전송 상한은 `ceil(비압축 배열 바이트 × 1.25) + 작업당 1MiB`다. 한 차례 전체 재전송까지 승인할 때에는 두 배로 예약한다. 이 상한은 실측 압축률이나 클라우드 청구액 예측이 아니다. 첫 표본 두 창과 후속 전역 추정표는 서로 겹칠 수 있으므로 합산하지 않는다.

## 실행 승인에 필요한 사항

1. 프로젝트 관리자가 승인된 Earth Engine 이용 유형과 배치 할당량을 확인한다. GCS 기반 전송 시에도 버킷의 위치·저장 등급·보유기간·요청·외부 전송 비용이 별도로 발생할 수 있다. 원격 측정 전에는 청구액 및 EECU 수치를 확정하지 않는다. [Earth Engine 비상업 쿼터](https://developers.google.com/earth-engine/guides/noncommercial_tiers) · [Cloud Storage 비용 기준](https://cloud.google.com/storage/pricing)
2. 기관 관리자가 원천 권리와 One Map 경계 내 원격 처리, 관리형 비공개 GCS 버킷·prefix, 승인된 기관별 Data Lake 연결을 확인한다. 서비스 계정의 Earth Engine 호출 및 지정 GCS 권한을 분리한다. GCS 객체 생성과 전송 계정의 지정 범위 목록·읽기 권한은 최소화한다. [Earth Engine IAM](https://developers.google.com/earth-engine/guides/access_control) · [Cloud Storage IAM](https://cloud.google.com/storage/docs/access-control/iam-roles)
3. 운영자가 표본 계획의 예산을 기관 승인으로 받는다. 서버 Worker의 기관별 최종 계획 SHA, 원천 버전, GCS 목적지, 승인 revision, 담당 및 만료 시각, 최대 픽셀·작업·바이트와 1개 동시 제출을 고정한다. 원천 수정, 경계/레시피 변경, 범위/상한 초과, 429, 401/403, 모호한 제출 응답, 누락 shard나 generation/CRC32C/SHA 불일치에서 해당 배치를 멈춘다. 모호한 상태는 기존 task를 확인한 뒤에 재개한다.
4. 첫 실제 소형 Batch의 `task`, EECU, 객체 generation, 수신·청구 바이트를 검증하고, native QA를 먼저 적용한 후 동일 100m 셀의 유효 증가량을 다시 측정한다. 광역 후보를 별도 승인할 때에는 표본의 실제 품질과 계절별 장면 대표성을 재계산한다. 전역 95% 물리 피복·80% 유효 피복과 기관 승인을 모두 충족할 때 후속 분석 판정을 갱신한다.

## 재현

```powershell
python -m services.datahub.banten_gee_export_plan --root $DataRoot --metadata $MetadataSnapshot --refresh-metadata
python -m services.datahub.banten_gee_export_plan --root $DataRoot --metadata $MetadataSnapshot --measured $VerifiedCoverageFolder --prior-processor $PriorProcessorManifest --output $ReviewOnlyOutput --summary $PublicSummary
python -m pytest tests/data_lake/test_banten_gee_export_plan.py
```

전체 검토안은 운영자의 승인 목적지와 권한에 맞춰 서버 계획을 확정하는 입력이다. 명령은 GEE Batch 작업과 Data Lake 변경을 수행하지 않는다. 상세 창과 공개 요약의 검토안 해시를 함께 확인한 후 작동 권한·상한을 연결한다. [기존 Batch Export 워커 계약](GEE_BATCH_EXPORT_QUARANTINE.md)
