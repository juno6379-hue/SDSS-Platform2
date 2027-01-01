# WebGIS 기준 감사

기준 브랜치 `codex/banten-datahub-collection-v2`, 커밋 `1e922cb`. 기존 작업 트리에서 카탈로그 및 MLOps 변경을 확인했다. 감사 대상 명령서는 기존 GeoAI 작업 루트의 `SDSS_WebGIS_Analysis_Codex_Prompt.md`다.

| 영역 | 기존 경로 | 감사 결과 |
| --- | --- | --- |
| UI | `frontend/src/App.tsx` WebGIS 14, Reports 19, RDTR 20 | 지도와 기존 결과 조회가 있다. 기관 카탈로그에서 레이어와 연산을 선택해 실행하는 작업 공간이 없다. |
| 공동 저장소 | `/api/storage/catalog`, `/api/lineage`, `services/storage` | Docker 5280의 Staging DB PostGIS 3.4.3과 SeaweedFS에 접근했다. 해시 검증이 가능한 BIG 군·시 GeoJSON, One Map 반텐 경계, Esri 2020~2025년 10m 분류 격자, Landsat ST 30m 표본을 확인했다. |
| 사용자 작업 | `services/jobs` | 외부 모델 제공자 전용 작업 계약이 있다. 범용 공간연산 및 실행 이력 표면이 없다. |
| 모델·승인 | `/api/model-releases`, `/api/common-results`, GeoLLM GIS 질의 | 기존 결과 및 검토 경로를 유지한다. 분석 완료, 기술 QC, 독립 검증, 기관 공개를 별도로 다뤄야 한다. |
| 반텐 실증 | 카탈로그, 객체 바인딩, 기존 LCLUC | Esri 비교를 수행할 수 있다. 공식 KLHK 보호구역, 승인된 노출·위험 지도, 수직 기준이 확인된 연안 입력, 유효 RDTR/RTRW 자료를 이번 실증용으로 확인하지 못했다. |
