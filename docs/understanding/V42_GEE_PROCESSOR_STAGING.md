# 반텐 GEE 전처리와 기관 Staging 검토

## 쉬운 설명

기관에 들어온 2022년 반텐 Sentinel-2와 Landsat 8 원본을 다시 처리해 반사도, 관측 품질, 식생·수역 지수를 만들었다. 네 처리 결과를 비공개 저장하고 원본 Dataset에서 처리 Job과 Result까지 추적했다. 작업자는 같은 자료와 처리 버전을 검토할 수 있다.

## 이론적 배경

센서의 원천 수치를 반사도로 한 번 변환한다. 원천 격자에서 공급자 마스크와 광학 QA를 먼저 적용하고 적격 관측만 분석 격자로 옮긴다. 30m와 100m 결과는 같은 우선 창의 서로 다른 분모를 사용한다. 100m 격자는 기존 지원 격자에서 공백을 보완할 수 있는 셀을 비교하는 데 쓰인다. 센서마다 한 장면을 네 구간으로 읽었으므로, 관측 횟수는 셀마다 0 또는 1이다.

| 센서·관측일 | 30m 창 유효 셀 | 100m 창 유효 셀 | 이전 100m QA 공백에서 새로 적격인 셀 |
|---|---:|---:|---:|
| Sentinel-2 · 2022-07-03 | 97,604 / 102,400 | 8,787 / 9,216 | 8,752 |
| Landsat 8 · 2022-09-03 | 7,504 / 70,189 | 675 / 6,318 | 349 |

## 코드와 데이터 동작

```mermaid
flowchart LR
    A[기관 원본 Dataset과 승인 계획] --> B[원천 격자 반사도와 QA]
    B --> C[30m 또는 100m 격자·지수·지원 정보]
    C --> D[해시·영수증 재검사와 비공개 적재]
    A --> E[PostGIS Dataset → Job → Result]
    D --> E
    E --> F[기관 입력과 결과 검토]
```

- `gee_processor.py`는 계획, source와 ROI의 해시를 검증한다. Sentinel-2 SCL과 Landsat QA_PIXEL·QA_RADSAT를 적용해 반사도 COG, 지수 COG, 물리·유효 관측 지원과 영수증을 만든다.
- `gee_staging_review.py`는 계획·기관·기한·전송 상한이 맞는 별도 승인에 따라 저장한다. 적재 후 기록은 기술 검수 통과와 **검토 대기** 공개 상태를 구분한다. 결과 조회와 기존 계보 API가 같은 Dataset·Job·Result를 참조한다.
- `gee_export_cli.py`의 검토는 기존 계획을 읽고 One Map 범위와 원천 격자, 예상 전송량을 표시한다. GCS 쓰기, 실제 원격 내보내기와 격리 이후 공개는 각각 승인 조건이 있다.
- Toolbox 입력 준비도는 기관에 등록된 실제 자료와 날짜, 전역 피복, 필수 밴드·단위·라벨·독립 표본으로 평가한다. 센서 단독 후보에는 해당 센서로 지정된 별도 승인과 동년 라벨이 필요하다. 두 센서 비교에는 공통 유효 픽셀과 별도 근거가 필요하다.

## 시험 증거와 한계

- `VERIFIED_REAL` 5364 기관 Staging에서 두 센서의 30m·100m 결과 4건을 등록해 PostgreSQL/PostGIS 계보와 SeaweedFS COG 144개, manifest·receipt JSON 8개의 SHA-256을 재확인했다. 기존 100m 적격 공백 수치를 각각 8,752셀과 349셀로 재현했다. [등록·해시 검증](../../evidence/gee/banten/staging-processor-readback.json)
- `VERIFIED_REAL / BLOCKED` 반텐 2022년의 실제 기관 등록부를 사용한 6개 모델 검토에서 LCLUC·기후·탄소·생물다양성·연안·홍수는 모두 필수 입력 미충족으로 차단됐다. 전역 연차 합성의 갱신, 독립 정확도와 운영 승인은 별도다.
- `TESTED_SYNTHETIC` Batch Export·격리 경로 18개 시험에서 중복 제출 방지, 중단 후 재조정과 취소, 객체 체크섬과 전송 한도를 검증했다. 실제 반텐 수집 계획도 읽기 전용으로 검토했다. 실제 GCS Export와 원격 전송은 0건이다.
- `VERIFIED_REAL` 5364 브라우저에서 같은 입력·Job·Result가 Toolbox → MLOps → WebGIS → GeoLLM → Reports에 이어지는 것을 확인했다. 1920·1366·1280·390px, 확대율 125%, 새로고침 후 기관 재인증과 6개 모델의 실제 입력 게이트를 확인했다. [브라우저 검증](../../evidence/gee/banten/browser-staging.json)
- `VERIFIED_REAL` 격리 Kubernetes에서 Pod를 교체한 뒤 동일 Dataset·Job·Result와 Sentinel-2 30m 유효 97,604셀을 확인했다. 새 Pod에서 자산 바인딩 38개를 조회하고 객체 manifest의 SHA-256을 다시 계산했다. 5364에서는 등록 시 네 결과의 객체 152개 전체 해시를 확인했다. 새 Pod에서도 LCLUC 입력 게이트는 `BLOCKED`였다. [Pod 교체 후 재조회](../../evidence/gee/banten/kubernetes-restart.json)
- 자동 예약, 광역 수집, 재학습 및 운영 배포 실행은 각각 0건이다.

[수용시험과 판정 범위](../data/GEE_COLLECTOR_PROCESSOR_ACCEPTANCE.md) · [광학 처리 재현](../data/GEE_OPTICAL_PROCESSOR.md) · [격리 전송 계약](../data/GEE_BATCH_EXPORT_QUARANTINE.md) · [6개 모델 준비도](../data/GEE_TOOLBOX_INPUT_READINESS.md) · [연차 센서 단독 게이트](../data/ANNUAL_SINGLE_SENSOR_GATE.md)

## 발표 대본

“기존에 확보한 위성영상에서 구름과 그림자 같은 부적격 관측을 원래 격자에서 걸러냈습니다. 두 센서의 같은 우선 창을 30m와 100m로 계산해 네 결과를 비공개 저장했습니다. 100m에서는 Sentinel-2 8,752셀과 Landsat 349셀이 기존 품질 공백을 보완할 수 있음을 재현했습니다. 연차 합성과 모델 운영에는 별도의 품질·독립 검증 기준을 적용합니다.”

## 질문과 답변

**30m의 유효 셀과 100m 공백 셀이 왜 다릅니까?** 분석 격자의 해상도와 분모가 다르다. 100m 적격 공백은 기존 합성에서 비어 있던 셀과 품질 통과 관측이 겹치는 개수다.

**처리 결과를 보면 학습을 시작할 수 있습니까?** 실제 자료에서도 여섯 모델의 필수 조건이 부족했다. 동년 자료와 전역 유효 피복, 승인 라벨, 공간·시간 분리 검증을 먼저 확인한다.

**복구 시험은 어느 범위입니까?** GCS 경로는 합성 객체와 공급자 모의 시험으로 검증했다. 공급자에 실제 원격 쓰기와 전송을 실행하기 전에는 사용 권한, 관리형 비공개 저장소와 승인 상한을 확인한다.
