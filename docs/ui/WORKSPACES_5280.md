# 5280 통합 현황판과 LCLUC Workspace 검증

## 지도와 발행 데이터 복원

5280 API의 읽기 전용 증거 마운트에 One Map 경계 스냅샷과 주별 GeoJSON이 없었다. 지도 경계 요청은 HTTP 409였고, 반텐 연차 지도 인덱스는 빈 상태, 다른 다섯 주의 연차 지도 인덱스는 HTTP 409였다. 기존 발행 증거와 원본을 저장소에서 조회했다. [발행본 런타임 복원 결과](../../evidence/ui/workspaces-5280/assets-api.json)

One Map의 일곱 파일은 저장된 SHA-256을 대조해 읽기 전용 런타임 마운트에 복원했다. 경계 API는 6개 주, 129개 군·시 및 주 이름을 반환한다. 이 스냅샷은 표시용 참조이며 출처 메타데이터의 사업통계 승인 상태가 유지된다.

LCLUC의 공개 발행본과 반텐 분석용 기존 Esri 원본을 고정 파일 크기와 SHA-256에 맞춰 복원했다. 662개 객체를 대조했고, 이미 일치하는 100개를 보존하며 누락 562개를 로컬 런타임으로 복사했다. 2020~2025년 6개 주 Esri 지도와 발행된 광학 계열을 포함한 이미지 응답 84건을 확인했다. 반텐·서자바 2020→2025 전이 분석 비교 API도 HTTP 200이었다. 4개 주의 Sentinel-2는 발행된 관측 범위를 쓰며 Landsat 발행 증거는 확인되지 않았다. [지역·제품·연도별 응답](../../evidence/ui/workspaces-5280/assets-api.json)

## 5280 실제 화면 확인

- `VERIFIED_REAL` 통합 현황판에서 주 6개를 각각 선택하고 초기화했다. 기관 인증 카탈로그 22건과 KPI가 일치했다. 등록 데이터셋, 기관 작업, 모델, 공통 결과 및 서자바 WebGIS로 이동했다. 1280px·390px에서 6개 주 이름이 지도 내에 표시됐다. 반텐의 2025년 발행 유효율은 Sentinel-2 80.22%, Landsat 92.70%였다. [이동·등록부 검증](../../evidence/ui/workspaces-5280/browser-verification.json) · [최종 화면과 장애 복구 검증](../../evidence/ui/workspaces-5280/final-dashboard-smoke.json)
- `VERIFIED_REAL` LCLUC에서 6개 주의 2020·2025년 좌우 연차 지도와 One Map 경계 토글을 확인했다. 반텐과 서자바에서 Swipe 조정, 50:50 복귀, 단일 지도, 7개 분석 탭을 검증했다. 반텐 분석 실행은 HTTP 200, 보고서 생성은 HTTP 201이었고 생성된 전환행렬 CSV 598 B를 조회했다. [브라우저 증거](../../evidence/ui/workspaces-5280/lcluc-browser.json)
- `VERIFIED_REAL` 반텐 2020→2025 발행본의 공통 유효 면적은 935,231.32ha, 변화 면적은 78,998.91ha다. 현행 환경에서 다시 계산한 전이행렬은 고정 발행본과 달라 API가 `DIFFERS_FROM_PUBLISHED`를 반환하고 화면은 두 값을 구분한다. 보고서는 발행본을 사용한다. 이 검증에서 독립 정확도는 측정하지 않았다. 반텐·서자바 외 4개 주의 별도 전이 통계·보고서는 미발행이다.
- `TESTED_SYNTHETIC` 대시보드 경계 API의 HTTP 503을 브라우저에서 재현했다. 공개 ADM1 경계로 전환한 뒤 오류를 해제하고 지도 재조회로 One Map을 복구했다. [장애 복구 증거](../../evidence/ui/workspaces-5280/final-dashboard-smoke.json)

## 다른 실행 환경에서 복원

검증한 5280과 같이 런타임 루트 아래 `evidence/`, `data/curated/`, `data/raw/`를 컨테이너에 연결한다. 원본과 발행본은 권한이 있는 기존 보관본을 사용한다. Git에는 복원 목록의 해시와 검증 증거를 보관한다.

저장소 루트에서 먼저 원본과 런타임 대상의 SHA-256과 크기를 대조한다. 일치하는 런타임 자산을 보존하고, 대상 경로에 다른 파일이 있으면 전체 사전 검사에서 실패한다.

```powershell
python -m services.lcluc.restore_workspace_assets --source-root <보관본-루트> --runtime-root <5280-런타임-루트>
```

복사량을 확인한 뒤 같은 명령에 `--apply`를 붙인다. 671개 고정 파일에는 One Map 경계, 발행 인덱스와 이미지, 반텐 분석용 기존 Esri COG와 영수증이 포함된다. [복원 목록](../../evidence/ui/workspaces-5280/workspace-pins.json)

대시보드의 모델 후보 수는 MLOps Lifecycle API를 연결한 환경에서 실제 후보를 조회한다. 해당 API가 없는 환경에서는 미확인으로 나타난다. 정확도 검증센터 메뉴가 없는 브랜치에서는 검증 카드를 기존 수집·품질 근거 화면으로 연결한다.
