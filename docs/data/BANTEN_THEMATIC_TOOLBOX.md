# 반텐 6대 주제도와 특화모델 검토

GeoAI 툴박스의 기존 6개 모델 ID에 반텐 기관 Data Lake의 등록 근거를 연결했다. 주제도는 승인된 보유 자료에서 계산한 기관 비공개 검토 결과다. 외부 제품, 현황 지표, 추론 산출물, 독립 정확도와 기관 공개 승인을 구분한다.

## 6대 주제에서 확인할 수 있는 지도

| 기존 ID | 연결한 지도·수치 | 운영 모델에 필요한 근거 |
|---|---|---|
| lcluc | Esri v003 2020–2025 변화 면적 78,998.91ha, 공통 유효 면적 935,231.32ha, 주요 전이 4종, 연차 분류와 MapBiomas 참조 | 동년 승인 학습 라벨, 독립 공간 판독 |
| climate | CHIRPS 일강수량 표본 유효 4셀, ERA5-Land 2m 일기온 표본 평균 25.7958°C, Landsat 지표온도 참고 | 전역 관측 시계열, BMKG, 기후 전망 앙상블 |
| carbon | Esri 2025 수목 피복 527,945.7ha, MODIS 소실 관측과 조림 참조 | 생물량과 공식 배출계수, 독립 플롯 |
| biodiversity | MODIS SummaryQA 양호 NDVI 274셀, 평균 0.6108, 수체·맹그로브 참조 | 공식 보호구역, 독립 종 관측과 공간 홀드아웃 |
| coastal | BIG 서부 반텐 표본 해안선 103,850.9m, JRC 수체와 맹그로브 참조 | 동시기 다중 해안선, 조위·수직기준면, 독립 해안 측량 및 변위 |
| flood | JRC 장기 수체 빈도 표본 3,568셀, Sentinel-1 공통 창 VV 변화 평균 −0.669dB, 일강수 참조 | 독립 침수 범위와 수위·유량, 가뭄 기준기간 |

강수와 2m 기온은 2024-07-01 UTC 원천 표본이다. SAR은 2024-07-03과 2024-07-15의 상승궤도 98번 장면을 비교했다. Landsat 지표온도는 2024-08-14 장면이다. Esri 2025의 눈·얼음 코드 9는 12픽셀(0.12ha)로 원천에 들어 있으며 독립 판독은 미수행이다. [원천 표본 검증](GEE_BANTEN_NATIVE_PRODUCT_QC.md)

탄소배출량, 종 분포, 해안선 추세, 홍수 피해 및 가뭄 판정은 운영 근거가 확보될 때까지 차단한다. 주제별 범위는 전역 지도와 원천 표본을 구분하고 지도와 수치 옆에 표시한다.

## 특화모델 10개 연결

| 특화 기능 | 확인할 수 있는 자료 | 현재 단계 |
|---|---|---|
| 산불 위험 | 일강수, 식생지수, MODIS 소실일 | 공식 이력·장기 기상 피처·독립 사건 표본 대기 |
| 산불 피해면적 | 유효 육지 QA를 통과한 MODIS 소실 관측 16픽셀 | 독립 화재 경계 및 검증된 피해면적 대기 |
| 토지 적성 | Esri 토지피복과 NDVI | 공식 RDTR·보호구역·제약과 가중치 근거 대기 |
| 논·농경지 | MapBiomas 4.1의 2024년 논 2,201,664픽셀 | 동년 승인 라벨 및 독립 표본 대기 |
| 맹그로브·양식장 | MapBiomas 2024 맹그로브 32,348픽셀·양식장 156,112픽셀 | 조위·독립 동년 판독 대기 |
| 팜유·목재조림 | MapBiomas 2024 팜유 331,659픽셀·목재조림 코드 0픽셀 | 독립 승인 라벨 대기. 제품 코드 0은 현장 부재 판정에 사용하지 않음 |
| 도시 확장·열환경 | Esri 연차 변화와 Landsat 지표온도 유효 22,201픽셀, 평균 36.9185°C | 다중 관측 시점·RDTR·독립 온도관측 대기 |
| 해안선 변화 | BIG 단일 해안선 스냅샷·JRC 장기 수체 | 기준면 및 조위가 정합된 시계열과 독립 측량 대기 |
| 극한기후·가뭄 | CHIRPS·ERA5-Land 원천 표본 | 기준기간 전체와 독립 관측 및 전망 앙상블 대기 |
| 정책 시나리오 | 부모 6개 주제와 RDTR 연결 | 공식 공간계획과 승인 결과, 민감도 검증 대기 |

MapBiomas 분류 코드는 고정된 Collection 4.1 범례를 사용한다. 비교 참조 제품의 클래스를 자체 AI 예측이나 독립 정답으로 사용하지 않는다. [MapBiomas 분류체계](../../services/lcluc/taxonomies/mapbiomas-id-4.1-l2.json)

## 처리·등록 계약

- 고정 Dataset ID와 본문 SHA, 원천 자산 SHA, One Map 경계 SHA를 읽는다. 소스는 강제 권한 조회 범위에 있다. 표본 입력 파일은 12MiB 상한, 등록 산출물은 파일당 6MiB 상한을 적용한다.
- Esri 전이는 같은 EPSG:6933 격자의 공통 유효 클래스만 세며, 흐림·NoData를 제외해 헥타르로 변환한다. MapBiomas 참조는 EPSG:4326 원천 픽셀 중심으로 반텐 경계를 자르고 픽셀 수를 제공한다. 지도 미리보기는 EPSG:3857 최근접 투영이며 통계는 원천 격자에서 계산한다.
- NDVI는 SummaryQA 0 및 스케일을 적용한다. MODIS 소실일은 공급자 마스크와 육지·유효자료 QA, 양의 연중 일 번호를 함께 검수한다. Landsat 지표온도는 QA_PIXEL·QA_RADSAT 및 ST_QA를 적용해 섭씨와 불확실성을 분리한다. SAR은 두 지리 격자를 최근접으로 맞춘 뒤 공통 유효 픽셀에서 나중 장면에서 먼저 장면을 뺀다. BIG 해안선의 길이는 경계 교차 뒤 WGS84 지오데식으로 계산한다. [MODIS NDVI](https://developers.google.com/earth-engine/datasets/catalog/MODIS_061_MOD13Q1) · [MODIS 소실일](https://developers.google.com/earth-engine/datasets/catalog/MODIS_061_MCD64A1) · [Landsat ST](https://developers.google.com/earth-engine/datasets/catalog/LANDSAT_LC08_C02_T1_L2)
- PostgreSQL의 기관별 스코프와 SeaweedFS의 콘텐츠 해시로 14개 결과를 고정했다. 각각 Dataset→Job→Result를 연결하고 같은 해시의 지도·보고서를 재조회한다. API는 조회 전용이며 신규 GEE Export나 운영 모델 실행을 시작하지 않는다.
- GET /api/v1/toolbox/thematic-workbench는 6개 주제와 10개 특화모델을 반환한다. GET /api/v1/toolbox/thematic-results/{id}와 하위 artifacts/{role}은 동일 기관의 등록 결과·산출물에만 접근한다.

툴박스에서 주제, 등록 지도를 선택하면 WebGIS 지도에 중첩할 수 있다. GeoLLM, Reports와 RDTR로 이동하면 같은 Result ID, 지표, 출처, 지도와 제한을 조회한다. 모델 검토 버튼은 기존 Model Workspace로 연결된다. 기관 권한 없이는 조회가 차단되며 독립 정확도는 미산정이고 공개는 검토 대기 상태다.

## 배포 검증

격리 Docker 화면과 기존 5280 화면에서 각각 6대 주제도, 10개 특화 카드, 5개 특화 지표, WebGIS의 중첩 토글과 GeoLLM·Reports·RDTR의 동일 결과 ID를 확인했다. API에서 14개 주제도의 지도·보고서 해시와 Dataset→Job→Result 계보를 재검사했다. 별도 읽기 전용 Kubernetes Deployment는 Pod 교체 뒤에도 14개 동일 결과 ID와 지도 해시를 읽었다. [5280 브라우저 검증](../../evidence/gee/banten/banten-thematic-browser-5280.json) · [Kubernetes 재시작 검증](../../evidence/gee/banten/banten-thematic-kubernetes.json)
