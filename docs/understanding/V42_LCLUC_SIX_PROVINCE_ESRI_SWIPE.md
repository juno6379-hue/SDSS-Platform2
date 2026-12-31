# 6개 주 Esri 연차 토지피복 Swipe 표시 이해자료

- updated_at: 2026-12-18 KST
- source_commit: `UNCOMMITTED_WORKTREE`
- evidence_paths:
  - `services/lcluc/province_esri_preview.py`
  - `services/api/lcluc_cases.py`
  - `frontend/src/ModelAnalysisWorkspace.tsx`
  - `frontend/src/lclucExplorerData.ts`
  - `evidence/lcluc/province-esri-display-api-20261218.json`
  - `evidence/lcluc/province-esri-display-browser-20261218.json`
- status: `VERIFIED_REAL`
- confidence: 높음 — 고정 원본·영수증·API 응답·실제 브라우저 표시를 대조함

## 1. 쉬운 설명

### 한 문장 요약

기존 반텐 중심이던 Esri 연차 토지피복 비교 지도를 First Group 6개 주 전체에서 2020~2025년 두 시점 Swipe로 볼 수 있게 했다.

사용자는 반텐, 서자바, 동자바, 남술라웨시, 고론탈로, 남동술라웨시 가운데 한 주를 선택하고 기준 연도와 비교 연도를 고른다. 화면은 같은 위치·같은 카메라의 왼쪽과 오른쪽 지도에 두 연차를 보여 주므로, 종이를 포개고 경계선을 움직이듯 색 분포 변화를 살펴볼 수 있다.

이번 완료 범위는 **실제 연차 분류지도를 올바른 색과 범례로 표시하는 기능**이다. 반텐은 기존 통계·전이 경로도 유지한다. 다른 5개 주는 지도 표시가 검증됐고, 별도 면적 통계·전이 결과 등록과 독립 정확도는 다음 Gate로 분리한다.

## 2. 이론적 배경

### 2.1 범주형 래스터와 최근린 재표본

Esri v003의 픽셀 값은 연속적인 밝기가 아니라 토지피복 **클래스 코드**다. 따라서 미리보기 격자로 투영할 때 평균이나 선형 보간을 쓰면 존재하지 않는 중간 코드가 생길 수 있다. `WarpedVRT`는 `nearest` 재표본을 사용해 원래 클래스 코드를 보존한다.

### 2.2 타일 모자이크와 고정 경계

6개 주는 7개 공급자 타일 `48M, 49L, 49M, 50L, 50M, 51M, 51N`에 걸쳐 있다. 각 주·연도는 필요한 타일만 같은 출력 격자에 올리고, 먼저 채워진 유효 픽셀을 유지한다. One Map 고정 경계 밖은 투명하게 마스킹한다. 원본 42개 영수증과 경계 SHA-256이 일치하지 않으면 발행을 중단한다.

### 2.3 원본 해상도와 표시 해상도

원본의 자료 해상도는 10m다. 브라우저 표시 PNG는 긴 변을 최대 1,280픽셀로 제한해 주별로 약 147~508m의 지도 표시 격자를 사용한다. 이 미리보기는 빠른 시각 비교용이며, 10m 면적·전이 통계나 독립 정확도를 대신하지 않는다.

### 2.4 두 패널 Swipe

두 MapLibre 지도는 같은 관심영역과 연도 선택을 공유한다. 왼쪽은 기준 연도, 오른쪽은 비교 연도를 표시한다. 50:50 구분선을 움직이면 같은 위치의 클래스 색을 직접 비교할 수 있다. 동일 범례를 사용하므로 연도별 색 의미가 바뀌지 않는다.

## 3. 코드·데이터 동작

```mermaid
flowchart LR
    A[Esri v003 원본 COG 42개\n7 tile × 6 year] --> B[영수증 byte·URI·SHA 검증]
    C[One Map 6개 주 경계\n고정 SHA] --> D[주별 EPSG:3857 표시 격자]
    B --> E[nearest 모자이크]
    D --> E
    E --> F[경계 밖 투명화\nEsri 팔레트 RGBA]
    F --> G[주×연도 PNG 36개\n각 PNG SHA 고정]
    G --> H[공통 province-display API]
    H --> I[왼쪽 기준 / 오른쪽 비교\n동일 viewport Swipe]
```

### 3.1 코드 연결

| 파일·함수 | 역할 |
|---|---|
| `province_esri_preview.py::verified_cogs()` | 원본 경로·URI·byte·SHA, One Map 경계 SHA, taxonomy SHA를 재검증 |
| `province_esri_preview.py::preview_grid()` | 주 경계를 EPSG:3857 표시 격자로 만들고 경계 내부 mask 생성 |
| `province_esri_preview.py::compose()` | 필요한 타일을 `nearest`로 모자이크하고 NoData 0 제외 |
| `province_esri_preview.py::publish()` | Esri 팔레트 RGBA PNG와 주별 `index.json`·SHA 발행 |
| `lcluc_cases.py::province_display_index()` | manifest schema·주 ID·경계 SHA 검증, 불일치 시 HTTP 409 차단 |
| `GET /api/lcluc/province-display/{region}` | 범위·자료/표시 해상도·색상·2020~2025 URL 반환 |
| `GET /api/lcluc/province-display/{region}/{year}` | pinned PNG의 SHA·크기 재검증 후 `image/png` 반환 |
| `lclucExplorerData.ts::readProvinceLandCover()` | 반텐은 기존 API, 다른 5개 주는 공통 API로 조회 |
| `ModelAnalysisWorkspace.tsx` | 지역·연도 선택, 두 pane, Swipe, 범례·경계·미등록 안내 연결 |

### 3.2 실제 자료 범위

| 지역 | 원본 타일 | 2020~2025 표시 PNG | 표시 격자 약 m |
|---|---|---:|---:|
| 반텐 | 48M | 6 | 147 |
| 서자바 | 48M, 49M | 6 | 216 |
| 동자바 | 49L, 49M, 50L, 50M | 6 | 468 |
| 남술라웨시 | 50M, 51M | 6 | 508 |
| 고론탈로 | 51N | 6 | 208 |
| 남동술라웨시 | 51M | 6 | 327 |

원본은 42개 COG·영수증, 합계 3,537,430,071B다. One Map 경계 SHA는 `233c034c…c2a423`, Esri taxonomy SHA는 `2e208440…ab76c`로 모두 일치했다. 발행 PNG 36개도 각각 SHA-256으로 고정했다.

### 3.3 API와 화면 예외

- 반텐은 기존 `/api/lcluc/banten-province-display` 경로를 그대로 사용한다.
- 다른 5개 주는 `/api/lcluc/province-display/{region}` 공통 경로를 사용한다.
- 지원하지 않는 주는 HTTP 404, 2020~2025 밖 연도는 HTTP 422다.
- manifest·경계·PNG pin이 맞지 않으면 HTTP 409로 차단한다.
- 표시 가능한 연차가 없으면 화면은 임의 지도를 만들지 않고 준비 중·미등록 상태를 보여 준다.

## 4. 시험 증거

| 항목 | 상태 | 실제 확인 범위 |
|---|---|---|
| 원본 무결성 | `VERIFIED_REAL` | 7타일×6연도 COG·영수증 42개, 3,537,430,071B, 원본·경계·taxonomy SHA 일치 |
| 미리보기 발행 | `VERIFIED_REAL` | 6주×6연도 PNG 36개, 주별 bounds·크기·source tile·PNG SHA 고정 |
| 실제 API 5280 | `VERIFIED_REAL` | 36개 연차 PNG 응답, 모두 HTTP 200. 반텐 기존 index 200, 미지원 주 404, 범위 밖 연도 422 |
| 실제 브라우저 5280 | `VERIFIED_REAL` | 6주 각각 2020→2025, 2021→2022, 2023→2024의 18쌍·두 pane 36개 확인 |
| 시각 표시 | `VERIFIED_REAL` | 6주 모두 NoData 안내 겹침 0, Swipe 렌더링·Esri 색상·범례 확인 |
| 다른 5주 면적 통계·전이 | `PLANNED` | 이번 Gate는 지도 표시이며 별도 결과·통계 등록은 미완료 |
| 독립 정확도·사업통계 승인 | `BLOCKED` | 승인 동년 독립 참조·판독 라벨·기관 사용 승인 미확보 |

`evidence/lcluc/province-esri-display-api-20261218.json`은 36개 PNG의 SHA·크기·source tile과 API 예외를 기록한다. `evidence/lcluc/province-esri-display-browser-20261218.json`은 18개 연도쌍, 두 map canvas, 36개 HTTP 200과 6개 주의 시각 검토를 기록한다.

## 5. 발표 스크립트

### 1분

“기존 반텐 연차 토지피복 Swipe를 First Group 6개 주로 확장했습니다. Esri v003 원본 42개와 영수증, One Map 경계 해시를 검증한 뒤 2020~2025 주별 PNG 36개를 발행했습니다. 실제 5280 브라우저에서 각 주의 세 연도쌍, 총 18쌍을 두 pane으로 확인했고 36개 이미지 요청이 모두 HTTP 200이었습니다. 이 성과는 지도 표시 검증이며 다른 5개 주의 면적 통계·전이와 독립 정확도는 별도 Gate입니다.”

### 5분 핵심 순서

1. 6개 주가 교차하는 7개 Esri tile과 2020~2025 원본 42개를 설명한다.
2. 원본 byte·URI·SHA, taxonomy SHA, One Map 경계 SHA를 먼저 검증한다.
3. 범주형 클래스 보존을 위해 `nearest`로 주별 표시 격자에 모자이크한다.
4. 경계 밖·NoData는 투명 처리하고 Esri 고정 팔레트로 PNG 36개를 만든다.
5. 반텐 기존 API와 다른 5개 주 공통 API를 같은 React 조회 함수에서 선택한다.
6. 기준·비교 두 pane이 같은 viewport와 범례를 공유하는 Swipe 흐름을 시연한다.
7. 18개 연도쌍·36개 HTTP 200의 실제 증거를 제시한다.
8. 표시 PNG의 147~508m 격자와 원본 10m 자료 해상도를 구분한다.
9. 면적 통계·전이·독립 정확도·기관 승인을 별도 후속 Gate로 남긴다.

### 발표 슬라이드 제목

1. 반텐에서 First Group 6개 주로
2. 42개 원본을 36개 고정 표시 지도로
3. 범주형 nearest·고정 경계·SHA 검증
4. 18개 연도쌍 실제 Swipe 증거
5. 지도 표시와 과학 검증의 경계

## 6. Q&A

### Q1. 6개 주 모두 2020~2025 지도를 볼 수 있나요?

그렇다. 실제 API에서 6개 주×6개 연도 36개 PNG가 HTTP 200으로 응답했고, 브라우저에서 각 주의 세 연도쌍을 확인했다.

### Q2. 36개 PNG가 원본 10m 분석 래스터인가요?

PNG는 빠른 화면 표시용이다. 원본 자료 해상도는 10m이고 PNG의 표시 격자는 주 크기에 따라 약 147~508m다. 10m 통계 계산에는 고정 원본 COG를 사용해야 한다.

### Q3. 왜 bilinear 대신 nearest를 사용하나요?

토지피복 코드는 범주다. bilinear 보간은 존재하지 않는 중간 코드를 만들 수 있으므로 nearest로 원래 코드를 보존한다.

### Q4. 모든 주의 면적과 전이행렬도 화면에 나오나요?

반텐의 기존 통계·전이 경로는 유지된다. 다른 5개 주는 이번 Gate에서 연차 지도 표시를 검증했으며 면적·전이 결과 등록은 `PLANNED`다.

### Q5. 화면의 차이가 실제 토지이용 변화라고 확정되나요?

두 발행 분류지도의 클래스 색 차이를 시각 비교한 것이다. 실제 원인 판정과 독립 정확도에는 동년 독립 참조, 표본 설계, 판독·검토가 필요하다.

### Q6. WorldCover 2021을 다른 연도 정답으로 사용했나요?

사용하지 않았다. 이 기능은 Esri v003의 같은 제품 연차를 표시하며 WorldCover 2021은 해당 연도 제품 일치도 비교 범위에만 둔다.

### Q7. 원본이나 표시 파일이 바뀌면 어떻게 되나요?

원본 byte·URI·SHA, 경계·taxonomy SHA 또는 PNG SHA가 pin과 다르면 발행이나 API 응답을 차단한다.

## 5280 통합 현황판과 Workspace 복구

**쉬운 설명.** 통합 현황판에서 6개 주를 선택하고 LCLUC에서 두 해의 지도를 나란히 볼 수 있다. 5280 실행 폴더에 빠진 지도 자료를 기존 발행 증거로 복원했다.

**이론.** 발행된 지도는 자료 버전과 파일 해시를 같이 검증한다. 표시 확인, 두 분류도의 전이 면적, 독립 표본에서 측정한 정확도는 각각 다른 검증이다.

**코드와 데이터.** `DashboardMap.tsx`는 `/api/lcluc/boundaries`의 One Map 주·군/시 경계와 이름을 그린다. `lclucExplorerData.ts`와 `ModelAnalysisWorkspace.tsx`는 연도별 발행 목록을 읽어 두 지도에 표시한다. 지역별 발행 및 이미지 오류를 구분하고 재조회를 제공한다.

**시험 근거.** `VERIFIED_REAL` 5280에서 지도 6개 주, 반텐·서자바 분석 탭, 반텐 보고서 및 CSV를 확인했다. 반텐 재계산 전이행렬과 기존 발행본의 차이는 UI에 표시된다. `TESTED_SYNTHETIC` 지도 장애 복구를 시험했다. [통합 검증](../ui/WORKSPACES_5280.md)

**발표 대본.** “통합 현황판의 6개 주를 눌러 관측 자료와 기관 등록현황을 확인합니다. LCLUC의 연차 지도는 6개 주를 지원하며 반텐·서자바는 시계열과 전이표도 조회합니다. 반텐 재계산 차이는 보고서 발행값과 함께 기록합니다.”

**Q. 지도에 보이는 모든 주에 전이 통계와 보고서가 있나요?** 현재 발행된 전이 통계와 보고서는 반텐·서자바 범위다. 다른 네 주는 연차 지도까지 검증했다.
