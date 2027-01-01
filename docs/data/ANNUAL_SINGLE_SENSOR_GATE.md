# 연차 광학 품질 게이트와 센서 단독 후보

연차 worker가 Sentinel‑2와 Landsat의 물리 피복 및 구름 제거 유효 비율을 각자 판정한다. 기본 두 센서 경로는 기존 `bundle.json`, `training-approval.json`, `verification.json`을 그대로 사용한다. 두 센서가 각자 최소 기준을 통과하고 **공통 유효 픽셀**이 확인돼야 두 센서 학습과 같은 해 지도 일치도 계산을 진행한다.

## 운영자 승인 파일

센서 한 개로 별도 후보를 만드는 경우에만 기존 승인 계약에 `sensor`를 붙여 `training-approval-landsat.json` 또는 `training-approval-sentinel-2.json`을 신뢰된 접수 폴더에 둔다. `input_sha256`은 해당 원본 `bundle.json`의 실제 SHA-256이고 승인자·승인 ID는 기관 승인 기록과 일치해야 한다. 센서명과 파일명·품질 Gate·동년 학습 라벨이 일치하는 경우에만 실행한다. Landsat 단독 후보에는 모든 원천 장면의 QA_RADSAT가 필요하다. 기존 센서 지정 없는 paired 승인은 단독 파일에서 사용할 수 없다.

단독 결과는 원본 run, 센서, 승인 파일 SHA-256, 전처리 반사도 해시로 계산한 별도 run ID에 저장한다. 반대 센서 모델 파일이나 두 센서 일치도는 만들지 않는다. 단독 검증도 `verification-{sensor}.json`에서 센서와 **단독 run ID**를 함께 지정한다. 같은 연도·분류체계 조건과 학습 라벨 독립성·공간 버퍼·최소 표본 검사를 사용한다. 단독 증거는 paired 검증이나 운영 배포 승인을 대신하지 않는다.

목록과 연차 UI는 `SINGLE_SENSOR`, 후보 센서 및 원본 run ID를 제공한다. 처리·검증은 기존 연차 worker를 사용하므로 별도 백그라운드 작업을 예약하지 않는다.

## 검증 범위

`tests/lcluc/test_annual_pipeline.py`에서 합성 자료로 Landsat 적격/Sentinel‑2 불충족과 역방향 경우, 단독 승인 부재, 단독 파일의 과거 paired 승인 거절, 대상 센서 외 검증 거절, 두 센서 공통 유효 영역 미확보를 검증한다. 연차 게이트 8건과 광학 Processor 4건의 시험을 Windows 및 네트워크를 차단한 Docker 런타임에서 각각 통과했다. 합성 모델 시험은 실제 반텐 모델의 승인 또는 정확도 증거와 구분한다. [반텐 GEE 실자료 Processor](GEE_OPTICAL_PROCESSOR.md)
