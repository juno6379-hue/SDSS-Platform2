# 반텐 실증·시험·성과물 추적

PostGIS 3.4.3과 SeaweedFS의 고정 입력으로 12개 연산의 완료·계보·내보내기를 Docker에서 확인했다. 증거의 ID는 기관 인증 후 조회할 수 있다. 원천 자료는 기존에 등록된 사본을 읽었다.

| 검증 | 상태 | 실제 값 또는 차단 근거 |
| --- | --- | --- |
| SC-BT-01 반텐 토지피복 변화 | PARTIAL / VERIFIED_REAL | Esri v003 2020→2025년 93,523,132개 공통 유효 픽셀(935,231.32ha), 변화 7,899,891개(78,998.91ha). 수목 감소 31,334.93ha, 시가지 전입 25,714.67ha. 기존 감사 총량과 8×8 셀의 최대 차이 0ha. 공식 산림·보호구역 레이어 미확보로 보호구역 내 산림 감소는 차단. |
| SC-BT-02 홍수 취약지역·노출 | BLOCKED | 승인된 위험도 및 노출 레이어와 시점·통계 단위 필요. |
| SC-BT-03 산불·탄소 | BLOCKED | 승인된 관측/예측 산불 자료와 단위·계수가 고정된 탄소 결과 필요. |
| SC-BT-04 연안 침수·지반침하 | BLOCKED | 수직 기준면·시간·시나리오가 맞는 승인 자료 필요. |
| SC-BT-05 토지적성·RDTR | BLOCKED | 유효 공식 RDTR/RTRW 도형·권한과 가중치 근거 필요. |
| SC-BT-06 API·GeoLLM·보고서 | VERIFIED_REAL (지원 범위) | 3개 언어에서 동일 반텐 Esri 계획, 보호구역 중첩은 차단. 동일 결과 ID로 WebGIS·Reports·GeoLLM 근거·RDTR 검토에서 조회. |
| 별도 Landsat ST 표본 | VERIFIED_REAL | 유효 84,430픽셀(7,598.70ha), 평균 37.095078°C, 평균 보고 불확실성 2.794016K. |
| PostGIS 벡터 검산 | VERIFIED_REAL | 반텐주와 Kota Tangerang Selatan 교차 16,481.043942ha. Intersect와 Clip 일치. 차집합 + 교집합이 반텐 면적과 0.001ha 이내로 일치. |

검사에서 API 경과는 4.01~12.52초다. 동일 환경의 단발·병렬 결과를 기록했다. 권한 없는 조회·실행, 입력 해시 불일치, 뒤집힌 연도, 종료 후 재개, 취소 후 결과 부재를 시험했다. 기존 Backend API 회귀 포함 21개 테스트를 통과했다. 동일 제품 감사 대조와 독립 정확도 검증을 구분한다.

## WG 요구사항 상태

| 범위 | 상태·근거 | 남은 사항 |
| --- | --- | --- |
| WG-01~05 | VERIFIED_REAL. 분석 가능 기관 레이어 검색, 지속된 ID·해시, 토글·불투명도, 출처·버전, 기존 등록자료 사용 | 전체 카탈로그 복합 필터·레이어 순서, 임의 자료 업로드, 서비스 어댑터 |
| WG-06~10 | VERIFIED_REAL. 확대, 축척, 반텐 경계·행정 이름, 지도 선택, 등록 AOI 및 연차 스와이프 | 자유 AOI 그리기·업로드, 측정 도구, 지도 객체·속성 선택 및 시간 재생 확대 |
| WG-11~13 | VERIFIED_REAL. PostGIS 8개 등록 폴리곤 연산과 면적·둘레 | 일반 벡터 업로드와 다중 객체 조인, 버퍼 변형·인접성/거리, 범용 속성 전달 |
| WG-14~16 | VERIFIED_REAL. Landsat Native Grid Clip·품질 마스크 보존, 비교 시 동일 격자 검사 | 재분류·연산식·격자 변환 작업, 클래스별 재표본화, COG 서비스 |
| WG-17~18 | VERIFIED_REAL. Landsat 구역 통계, Esri 클래스 면적·전이행렬 | 다중 구역 일괄 통계·공식 독립 검증 |
| WG-19~20 | LCLUC VERIFIED_REAL, 나머지 주제·특화 BLOCKED | 승인된 검증 모델 결과 ID·지도·통계, 다중모델 가중치 합성 |
| WG-21~25 | VERIFIED_REAL. PostgreSQL 작업·이벤트·취소·결과, 조회·표·행렬·계보, CSV·GeoJSON·PNG·Native GeoTIFF | 자동 복구 워커·감사 정책, 정식 공개 등록과 승인, GPKG·COG·PDF 형식 |
| WG-26 | VERIFIED_REAL. 한국어/인도네시아어/영어 반텐 Esri 구조화 계획 및 결과 ID 근거 | 여러 제품·다중 연산 자동 호출, 보고서 승인 워크플로 |
| WG-27 | BLOCKED. RDTR 결과 참조, 계획 중첩은 차단 | 기관 유효 원본·허가·정책 시나리오 및 운영 승인 |

실제 D1~D21 계약 정의를 검토 범위에서 확인하지 못해 번호별 완료 매핑은 보류한다.

## 재현 및 운영 인계

1. 기존 Docker API 이미지에서 PostGIS와 SeaweedFS 권한을 설정한다. 빌드는 루트 Dockerfile 및 deploy/frontend/Dockerfile을 사용한다. Nginx가 /api/v1/spatial을 기존 FastAPI로 전달한다. 래스터 엔진은 GDAL을 포함한 Rasterio를 사용한다.
2. Staging API에 SDSS_WEBGIS_EXECUTION_ENV=staging, 기관 조회 키, 전용 실행 키 또는 기존 DataHub 실행 키를 Secret 또는 로컬 API 환경 파일로 주입한다. 스키마 마이그레이션 없이 원본 권한과 기존 계보를 사용한다.
3. python -m pytest tests/spatial tests/api_ui/test_api.py, ruff check services/spatial services/api/webgis_spatial.py tests/spatial, npm --prefix frontend run build를 실행한다.
4. UI에서 반텐 AOI, Esri 2020·2025년, 전이행렬을 선택한다. 실행 완료 후 공간통계·행렬·품질·CSV·보고서를 확인한다. GeoLLM에서 같은 ID를 비교한다. Landsat ST는 2025년 10월 4일 표본을 사용한다.
5. 배포 변경에는 이전 API·UI 이미지와 같은 스토리지 자격·네트워크를 유지한다. 문제 발생 시 이전 이미지로 되돌린다. Staging 결과와 계보는 유지된다. Kubernetes Staging 배포에는 deploy/kubernetes/webgis-validation.yaml을 사용했다. API·UI는 Pod 안에서 루프백으로 통신하고 Secret이 Data Lake 및 기관 실행 권한을 제공한다. 기존 S3 ExternalName 서비스의 대상 포트가 응답하지 않아, 검증 Pod에만 허용된 objects 호스트 이름을 사설 Service/EndpointSlice에 연결했다. 기존 기관 서비스와 승인 설정을 건드리지 않았다. EndpointSlice는 Staging 저장소 주소를 등록하며 운영은 안정된 내부 S3 서비스 이름과 TLS를 사용한다.

[Docker API 증거](../../evidence/webgis/staging/api.json)


## 5280와 Kubernetes Staging 수용시험

- 5280 브라우저에서 1920×1080, 1366×768, 390×844 화면을 확인했다. 실제 경계·행정명·결과 지도, 연도 변경과 스와이프, 전이행렬·품질·CSV, Reports·GeoLLM 결과 ID, RDTR 차단, 새로고침 후 작업 이력을 확인했다.
- Kubernetes Staging의 동일 Data Lake에서 Docker 결과 및 SeaweedFS PNG를 읽고 Kota Tangerang Selatan 면적을 PostGIS로 새로 실행했다. UI 이미지 교체로 Pod가 바뀐 뒤 동일 결과·GeoJSON SHA-256을 대조했다. Kubernetes 브라우저에서도 5280과 같은 결과 ID의 지도, 78,998.91ha 변화량, 출처·버전, 보고서를 확인했다.
- 단일 Pod 교체를 검증했다. 노드 장애, 백업 복원 및 부하 시험은 별도 운영 검수 범위다. 신규 분석은 Staging 기관 전용으로 남아 있다.

[5280 클릭 증거](../../evidence/webgis/staging/browser-5280.json) · [5280 화면](../../evidence/webgis/staging/webgis-5280-desktop.png) · [Kubernetes Staging 증거](../../evidence/webgis/staging/kubernetes.json)

## 배포 커밋 분리 검증

기존 브랜치 1e922cb에서 WebGIS 변경만 분리해 검증했다. WebGIS·계보 시험 7개가 통과했다. API 회귀까지 포함하면 변경 후 18개 통과와 3개 실패, 기준 커밋에서 12개 통과와 같은 3개 실패가 재현됐다. 실패 항목은 기존 정적 페이지의 수집 항목 표시, 수집 진척 증거, KLHK 벡터 색인 증거다. 위 5280·Kubernetes 수용시험은 이 커밋을 분리하기 전 Staging 환경에서 이루어졌다.
