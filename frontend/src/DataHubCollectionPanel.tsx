import {useCallback, useEffect, useRef, useState} from 'react';
import {ReferencePanel} from './DashboardReference';
import {firstGroupProvinces} from './provinces';
import {CollectionJobControls, SentinelGapPanel} from './DataHubCollectionActions';

const base = '/api/v1/datahub/collection';
type GeeProfile = {group: string; cadence: string; usage: string; units: string; asset: string;
  suggested_start: string; suggested_end: string; bands: string[]; handoff?: string | null};
type Source = {id: string; name: string; protocol: string; endpoint: string | null; blocker: string | null;
  profile?: GeeProfile};
type GeeCatalog = {provider_checked_at: string | null; products: (Source & {provider_status: string})[]};
type Candidate = {
  id: string | number; acquired?: string; missing_assets?: string[]; planned_payload_bytes?: number | null;
  known_required_payload_bytes?: number; unsized_required_assets?: string[];
  transfer_byte_cap?: number; potential_gap_pixels?: number; before?: string; after?: string;
};
type Plan = {plan_id: string; status: string; selected: Candidate[]; additional_candidates_possible: boolean; source: Source};
type ReceiptQc = {
  status: string; inside_aoi_features?: number; technical_profile?: string; scene?: string; acquired?: string;
  aoi_pixels?: number; valid_pixels?: number; valid_fraction?: number; resolution_m?: number;
  temperature_c?: {median: number} | null; uncertainty_k?: {p95: number} | null;
  footprint_pixels?: number; layover_shadow_pixels?: number; valid_fraction_in_footprint?: number;
  bands?: number; scene_count?: number; source_masks_verified?: boolean;
  eligible_recovery_pixels?: number; physical_gap_recovery_pixels?: number; qa_gap_recovery_pixels?: number;
  qa_policy?: string;
};
type Receipt = {status: string; stage: string; stages?: string[]; blockers: string[]; dataset_id?: string;
  transferred_bytes?: number; transfer_scope?: string; qc?: ReceiptQc; model?: {status: string};
  approval_scope?: string; approved_bytes?: number; item_id?: string; received_payload_bytes?: number;
  unsigned_manifest_head_http?: number | null; s3_head_verified_count?: number;
};
type OpticalAudit = {
  resolution_m: number;
  rows: {sensor: string; year: number; scene_count: number; radsat_scenes: number; physical_fraction: number;
    clear_fraction: number; registration: string; training_gate: string; candidate_status?: string}[];
};

const statuses: Record<string, string> = {
  SEARCH: '검색', ACQUIRE: '원천 수집', NORMALIZE: '표준화', QC: '품질검증',
  REGISTER: '데이터셋 등록', MODEL_HANDOFF: '분석 입력 연계',
  PLAN_READY: '수집계획 생성', BLOCKED: '차단', STAGING_VALIDATED: '스테이징 품질검증 완료',
  REGISTERED_PRIVATE: '기관 비공개 등록', RUNNING: '처리 중',
  PASS: '통과', PASS_NATIVE_FILES: '원본 파일 검사 통과',
  REFERENCE_GEOMETRY: '분석 참조경계 등록',
  MOSAIC_INPUT_VALIDATED_COVERAGE_PENDING: '합성 입력 확인 · 유효 피복률 검사 대기',
  WORKER_AUTHORIZATION_REQUIRED: '수집 담당자의 실행 승인 대기',
  INSTITUTIONAL_REGISTRATION_NOT_REQUESTED: '기관 Data Lake 등록 대기',
  EARTH_ENGINE_CUSTOM_PROFILE_REQUIRED: '기관 승인 자산 설정 필요',
  EARTH_ENGINE_CUSTOM_PROFILE_INVALID: '기관 자산 설정 확인 필요',
  EARTH_ENGINE_SAMPLE_BAND_GRID_UNAVAILABLE: '원천 밴드·격자 확인 필요',
  EARTH_ENGINE_PROFILE_ASSET_TYPE_MISMATCH: '카탈로그 제품 유형 확인 필요',
  EARTH_ENGINE_SAMPLE_NO_ELIGIBLE_ASSET: '선택 기간에 검수 가능한 표본 없음',
  EARTH_ENGINE_PROFILE_REFERENCE_YEAR_REQUIRED: '자료에 지정된 연차만 선택',
  EARTH_ENGINE_HISTORICAL_YEAR_REQUIRED: '하나의 MapBiomas 연도 선택 필요',
  EARTH_ENGINE_SAMPLE_NO_VALID_PIXELS: '필수 밴드에 유효 관측 없음',
  EARTH_ENGINE_PROJECT_REQUIRED: '서버의 Earth Engine 프로젝트 연결 필요',
  EARTH_ENGINE_PROJECT_NOT_REGISTERED: 'Google Cloud에서 Earth Engine 프로젝트 등록 필요',
  EARTH_ENGINE_LOCAL_AUTH_REQUIRED: 'Earth Engine 인증 확인 필요',
  EARTH_ENGINE_BANTEN_ONLY: 'Earth Engine 수집 범위는 반텐',
  EARTH_ENGINE_PYTHON_SDK_REQUIRED: '수집 서버의 Earth Engine SDK 설치 필요',
  EARTH_ENGINE_MAPBIOMAS_2024_ONLY: 'MapBiomas 시범 수집은 2024년',
  EARTH_ENGINE_OPTICAL_SAME_YEAR_REQUIRED: '광학영상 공백 검색은 한 해씩 실행',
  EARTH_ENGINE_OPTICAL_SUPPORT_QC_REQUIRED: '동년 반텐 유효 피복 자료 확인 필요',
  EARTH_ENGINE_OPTICAL_EXPORT_QC_REQUIRED: '후보 장면의 전송량·원천 격자·QA 확인 필요',
  EARTH_ENGINE_FLOOD_EVENT_AND_QC_REQUIRED: '침수 사건 날짜와 전후 영상 품질 확인 필요',
  NO_CANDIDATES: '이번 검색 범위에서 후보 미확인',
  LANDSAT_ST_THERMAL_QC_FAILED: '지표온도 표본 품질검사 기준 미달',
  LANDSAT_ST_BANTEN_WINDOW_PLAN_REQUIRED: '반텐 표본 창의 새 수집계획 필요',
  SAR_NORMALIZATION_UNVERIFIED: 'Sentinel-1 수집 승인과 방사·지형 보정 및 품질 근거 필요',
  S1_CDSE_S3_CREDENTIALS_REQUIRED: 'Copernicus Data Space S3 전용 접근 키 필요',
  S1_LOCAL_NATIVE_REQUIRED: 'CDSE 수집 건너뜀 · 승인 장면의 로컬 SAFE 원본 필요',
  S3_LST_NATIVE_QC_UNVERIFIED: 'SLSTR LST 원본의 단위·품질 플래그·관측시간 검증 필요',
  S3_SST_NATIVE_QC_UNVERIFIED: 'SLSTR SST 해양 수집 승인과 수온·품질 플래그 검증 필요',
  S3_OLCI_NATIVE_QC_UNVERIFIED: 'OLCI LFR 원본의 육상 지표·좌표·품질 플래그 검증 필요',
  S3_OLCI_WATER_NATIVE_QC_UNVERIFIED: 'OLCI WFR 해양 수집 승인과 수질 지표·품질 플래그 검증 필요',
  S3_FRP_NATIVE_QC_UNVERIFIED: 'SLSTR FRP 원본의 화재 탐지 좌표·출력 단위 검증 필요',
  COLLECTION_PRODUCT_QC_AND_AUTHORIZATION_REQUIRED: '제품별 수집 승인 및 품질검증 근거 필요',
};

async function getJson<T>(relative: string, init?: RequestInit): Promise<T> {
  const reply = await fetch(base + relative, init);
  const body = await reply.json();
  if (!reply.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'COLLECTION_API_FAILED');
  return body as T;
}

export default function DataHubCollectionPanel({initialPlanId, onRegistered, readAuthorization}: {
  initialPlanId?: string; onRegistered?: () => void; readAuthorization?: () => string;
} = {}) {
  const [sources, setSources] = useState<Source[]>([]);
  const [geeCatalog, setGeeCatalog] = useState<GeeCatalog>();
  const [group, setGroup] = useState('');
  const [source, setSource] = useState('big-admin-district');
  const [region, setRegion] = useState('banten');
  const [start, setStart] = useState('2025-07-01');
  const [end, setEnd] = useState('2025-09-30');
  const [plan, setPlan] = useState<Plan>();
  const [receipt, setReceipt] = useState<Receipt>();
  const [lookup, setLookup] = useState('');
  const [activePlan, setActivePlan] = useState('');
  const [optical, setOptical] = useState<OpticalAudit>();
  const [opticalError, setOpticalError] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const observedRegistration = useRef('');
  const current = sources.find(row => row.id === source);
  const groups = Array.from(new Set(sources.flatMap(row => row.profile ? [row.profile.group] : [])));
  const visibleSources = group ? sources.filter(row => group === 'gee'
    ? row.protocol === 'Earth Engine' : row.profile?.group === group) : sources;
  const providerStatus = geeCatalog?.products.find(row => row.id === source)?.provider_status;
  async function applyRefreshWindow() {
    setBusy(true);
    setError('');
    try {
      const window = await getJson<{start: string; end: string}>('/earth-engine-refresh?source=' + encodeURIComponent(source));
      setStart(window.start);
      setEnd(window.end);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'COLLECTION_API_FAILED');
    } finally {
      setBusy(false);
    }
  }
  function chooseSource(id: string) {
    const selected = sources.find(row => row.id === id);
    setSource(id);
    setPlan(undefined);
    setReceipt(undefined);
    setActivePlan('');
    setError('');
    if (selected?.protocol === 'Earth Engine') setRegion('banten');
    if (selected?.profile) {
      setStart(selected.profile.suggested_start);
      setEnd(selected.profile.suggested_end);
    } else if (id === 'earth-engine-mapbiomas-4-1') {
      setStart('2024-01-01');
      setEnd('2024-12-31');
    }
  }
  const dated = current?.protocol === 'STAC' || current?.protocol === 'Earth Engine';
  const label = (value: string) => statuses[value] ?? value;
  const request = useCallback(<T,>(path: string, init?: RequestInit) => {
    const authentication = readAuthorization?.();
    if (!authentication || (init?.method && init.method !== 'GET')) return getJson<T>(path, init);
    const headers = new Headers(init?.headers);
    headers.set('Authorization', authentication);
    return getJson<T>(path, {...init, headers});
  }, [readAuthorization]);

  useEffect(() => {
    const controller = new AbortController();
    getJson<{sources: Source[]}>('/sources', {signal: controller.signal})
      .then(data => setSources(data.sources))
      .catch(reason => { if (!controller.signal.aborted) setError(reason.message); });
    void getJson<GeeCatalog>('/earth-engine-catalog', {signal: controller.signal})
      .then(setGeeCatalog).catch(() => undefined);
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!initialPlanId || !/^[a-f0-9]{64}$/.test(initialPlanId)) return;
    const controller = new AbortController();
    setLookup(initialPlanId);
    setBusy(true);
    void request<Receipt>('/plans/' + initialPlanId + '/status', {signal: controller.signal})
      .then(currentReceipt => {
        if (controller.signal.aborted) return;
        setReceipt(currentReceipt);
        setActivePlan(initialPlanId);
      })
      .catch(reason => { if (!controller.signal.aborted) setError(reason.message); })
      .finally(() => { if (!controller.signal.aborted) setBusy(false); });
    return () => controller.abort();
  }, [initialPlanId, request]);

  async function refresh(id: string) {
    const currentReceipt = await request<Receipt>('/plans/' + id + '/status');
    setReceipt(currentReceipt);
    setActivePlan(id);
    if (currentReceipt.dataset_id && currentReceipt.dataset_id !== observedRegistration.current) {
      observedRegistration.current = currentReceipt.dataset_id;
      onRegistered?.();
    }
  }

  async function loadStatus(id: string) {
    setError('');
    setBusy(true);
    setReceipt(undefined);
    setActivePlan('');
    try { await refresh(id); }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'COLLECTION_API_FAILED'); }
    finally { setBusy(false); }
  }

  async function search() {
    setBusy(true);
    setPlan(undefined);
    setReceipt(undefined);
    setActivePlan('');
    setError('');
    try {
      const reply = await getJson<Plan>('/plans', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          source, region, start, end,
          limit: source === 'earth-engine-mapbiomas-4-1' || current?.protocol === 'STAC'
            ? 1 : current?.profile ? 2 : current?.protocol === 'Earth Engine' ? 12 : 8,
        }),
      });
      setPlan(reply);
      setLookup(reply.plan_id);
      await refresh(reply.plan_id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'COLLECTION_API_FAILED');
    } finally {
      setBusy(false);
    }
  }

  async function auditOptical() {
    setOpticalError('');
    try { setOptical(await request<OpticalAudit>('/banten-optical')); }
    catch (reason) {
      setOpticalError(reason instanceof Error && reason.message === 'BANTEN_OPTICAL_VERIFICATION_PENDING'
        ? '반텐 광학 검증 결과 대기' : '반텐 광학 검증 조회 실패');
    }
  }

  return <ReferencePanel title="자료 검색 및 수집계획" icon="search">
    <div className="dc-help">
      <label>수집 분야
        <select value={group} disabled={busy} onChange={event => {
          const next = event.target.value;
          setGroup(next);
          const matches = (row: Source) => next === 'gee' ? row.protocol === 'Earth Engine' : row.profile?.group === next;
          if (next && current && !matches(current)) {
            const first = sources.find(matches);
            if (first) chooseSource(first.id);
          }
        }}>
          <option value="">전체 수집원</option>
          <option value="gee">Earth Engine 전체</option>
          {groups.map(name => <option key={name} value={name}>{name} · Earth Engine</option>)}
        </select>
      </label>
      <form className="dc-filter-three" onSubmit={event => { event.preventDefault(); void search(); }}>
        <label>제품·기관
          <select value={source} disabled={busy} onChange={event => chooseSource(event.target.value)}>
            {visibleSources.map(row => <option key={row.id} value={row.id}>{row.name} · {row.protocol}</option>)}
          </select>
        </label>
        <label>One Map 지역
          <select value={region} disabled={busy || current?.protocol === 'Earth Engine'} onChange={event => setRegion(event.target.value)}>
            {firstGroupProvinces.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
          </select>
        </label>
        {dated && <label>관측기간
          <span className="dc-time-filter">
            <input aria-label="검색 시작 날짜" type="date" required value={start} onChange={event => setStart(event.target.value)} disabled={busy}/>
            <input aria-label="검색 종료 날짜" type="date" required value={end} min={start} onChange={event => setEnd(event.target.value)} disabled={busy}/>
          </span>
        </label>}
        <button disabled={!current || busy}>{busy ? '확인 중…' : '후보 검색 및 계획 생성'}</button>
      </form>
      {current?.profile && <div aria-label="Earth Engine 제품 범위와 수집 정책">
        <p>{current.profile.group} · 갱신 기준 {current.profile.cadence} · 반텐 One Map</p>
        <p>{current.profile.usage} · {current.profile.units}</p>
        <p>원천 밴드 {current.profile.bands.join(', ')} ·
          {providerStatus === 'VERIFIED_REAL' ? ' 공급자 자산 확인' : ' 공급자 확인 대기'} ·
          담당자 승인 후 원천 격자 표본 수집</p>
        <button type="button" disabled={busy || !!current.blocker} onClick={() => void applyRefreshWindow()}>
          갱신 구간 적용
        </button>
        {current.profile.handoff && <button type="button" disabled={busy} onClick={() => {
          setGroup('gee');
          chooseSource(current.profile!.handoff!);
        }}>기존 전용 수집 경로 열기</button>}
      </div>}
      {current?.endpoint && <p><a href={current.endpoint} target="_blank" rel="noreferrer">공급기관 서비스</a></p>}
      {current?.blocker && <p>현재 실행 조건 · {label(current.blocker)} <code>{current.blocker}</code></p>}
      {error && <p className="dc-error" role="alert">자료 확인 실패 · {label(error)}</p>}
      {plan && <div aria-live="polite">
        <p><strong>{plan.source.name}</strong> · {label(receipt?.status ?? plan.status)} · 후보 {plan.selected.length}건
          {plan.additional_candidates_possible ? ' · 추가 후보 확인 필요' : ''}</p>
        <ul>{plan.selected.map(row => <li key={row.id}>
          {row.id} {row.acquired?.slice(0, 10)} {row.missing_assets?.length ? ' · 미확인 ' + row.missing_assets.join(', ') : ''}
          {row.transfer_byte_cap != null && <> · 전송 상한 {row.transfer_byte_cap.toLocaleString()} B</>}
          {row.potential_gap_pixels != null && <> · 장면 범위와 겹치는 공백 {row.potential_gap_pixels.toLocaleString()}셀</>}
          {row.before && row.after && <> · {row.before.slice(0, 10)} → {row.after.slice(0, 10)}</>}
          {row.planned_payload_bytes != null && <> · 필수 원본 예상 {row.planned_payload_bytes.toLocaleString()} B</>}
          {row.planned_payload_bytes == null && !!row.known_required_payload_bytes
            && <> · 크기 확인분 {row.known_required_payload_bytes.toLocaleString()} B</>}
          {!!row.unsized_required_assets?.length && <> · 크기 미확인 {row.unsized_required_assets.join(', ')}</>}
        </li>)}</ul>
        <p><button type="button" aria-label="생성한 수집계획 상태 조회" disabled={busy}
          onClick={() => void loadStatus(plan.plan_id)}>계획 상태 조회</button> <code style={{overflowWrap: 'anywhere'}}>{plan.plan_id}</code></p>
      </div>}
      <form className="dc-filter-three" onSubmit={event => { event.preventDefault(); setPlan(undefined); void loadStatus(lookup.trim()); }}>
        <label>기존 수집계획 ID<input value={lookup} onChange={event => setLookup(event.target.value)} disabled={busy} spellCheck={false}/></label>
        <button disabled={busy || !/^[a-f0-9]{64}$/.test(lookup.trim())}>수집·품질 상태 조회</button>
      </form>
      {receipt && <div aria-live="polite">
        <p><strong>{label(receipt.status)}</strong> · 현재 단계 {label(receipt.stage)}</p>
        {receipt.approval_scope === 'SENTINEL1_NATIVE_ACQUISITION_ONLY' && <section aria-label="Sentinel-1 표본 원본 승인">
          <p>표본 1건 원본 승인 · {receipt.approved_bytes?.toLocaleString()} B</p>
          <p>{receipt.item_id}</p>
          <p>확보한 원본 {receipt.received_payload_bytes?.toLocaleString() ?? '0'} B</p>
          {receipt.s3_head_verified_count != null && <p>인증된 원본 확인 {receipt.s3_head_verified_count}개</p>}
          {receipt.unsigned_manifest_head_http != null && <p>비인증 S3 응답 HTTP {receipt.unsigned_manifest_head_http}</p>}
        </section>}
        {receipt.stages && <p>{receipt.stages.map(label).join(' → ')}</p>}
        {receipt.qc && <p>품질검사 · {label(receipt.qc.status)} {receipt.qc.inside_aoi_features === undefined ? '' : ' · 경계 내 객체 ' + receipt.qc.inside_aoi_features + '건'}</p>}
        {receipt.transferred_bytes !== undefined && <p>{receipt.transfer_scope === 'BOUNDED_COG_SOURCE_RANGES'
          ? '확보한 원본 COG 구간 및 STAC' : '확보 원본'} · {receipt.transferred_bytes.toLocaleString()} B</p>}
        {receipt.qc?.technical_profile === 'earth-engine-native-sample/1' && <p>
          원천 격자 표본 {receipt.qc.scene_count}건 · 밴드 {receipt.qc.bands}개 ·
          공급자 유효 마스크 {receipt.qc.source_masks_verified ? '확인' : '확인 필요'}
        </p>}
        {receipt.qc?.technical_profile === 'earth-engine-optical-gap-priority/1' && <section aria-label="반텐 광학 공백 보완 QC">
          <h4>반텐 광학 공백 보완 QC</h4>
          <p>One Map 반텐 경계 · 기존 동년 합성의 100m 검증 격자</p>
          <p>품질 적격 공백 {receipt.qc.eligible_recovery_pixels?.toLocaleString()}셀 · 장면 미확보 {receipt.qc.physical_gap_recovery_pixels?.toLocaleString()}셀 · 품질 공백 {receipt.qc.qa_gap_recovery_pixels?.toLocaleString()}셀</p>
          <p>적용 QA {receipt.qc.qa_policy}</p>
        </section>}
        {receipt.qc?.technical_profile === 'landsat-c2-l2sp-st-window/1' && <section aria-label="Landsat ST 표본 QC">
          <h4>Landsat ST 표본 QC</h4>
          <p>{receipt.qc.scene} · {receipt.qc.acquired?.slice(0, 10)} · {receipt.qc.resolution_m}m 제품 격자</p>
          <p>유효 픽셀 {receipt.qc.valid_pixels?.toLocaleString()} / {receipt.qc.aoi_pixels?.toLocaleString()}
            {' · '}{((receipt.qc.valid_fraction ?? 0) * 100).toFixed(2)}%</p>
          <p>지표온도 중앙값 {receipt.qc.temperature_c ? receipt.qc.temperature_c.median.toFixed(2) + ' °C' : '미확인'}
            {' · '}불확실성 95백분위 {receipt.qc.uncertainty_k ? receipt.qc.uncertainty_k.p95.toFixed(2) + ' K' : '미확인'}</p>
        </section>}
        {receipt.qc?.technical_profile === 'sentinel1-grd-sigma0-30m/1' && <section aria-label="Sentinel-1 표본 QC">
          <h4>Sentinel-1 선형 Sigma0 VV/VH · {receipt.qc.resolution_m}m</h4>
          <p>유효 픽셀 {receipt.qc.valid_pixels?.toLocaleString()} / 반텐 {receipt.qc.aoi_pixels?.toLocaleString()}
            {' · '}{((receipt.qc.valid_fraction ?? 0) * 100).toFixed(2)}%</p>
          <p>장면 교차 범위 내 유효 피복률 {((receipt.qc.valid_fraction_in_footprint ?? 0) * 100).toFixed(2)}%
            {' · '}레이오버·그림자 {receipt.qc.layover_shadow_pixels?.toLocaleString()} 픽셀</p>
          <p>독립 정확도 미측정</p>
        </section>}
        {receipt.dataset_id && <p>등록 ID · <code style={{overflowWrap: 'anywhere'}}>{receipt.dataset_id}</code></p>}
        {receipt.model && <p>분석 입력 상태 · {label(receipt.model.status)}</p>}
        {receipt.blockers.map(reason => <p key={reason}>{receipt.approval_scope === 'SENTINEL1_NATIVE_ACQUISITION_ONLY'
          && reason === 'SAR_NORMALIZATION_UNVERIFIED' ? '방사·지형 보정 및 실제 품질검사 대기' : label(reason)}</p>)}
      </div>}
      {activePlan && receipt && <CollectionJobControls key={activePlan} api={request} planId={activePlan}
        receiptStatus={receipt.status} onReceipt={() => refresh(activePlan)}/>}
      <button type="button" onClick={() => void auditOptical()}>반텐 연차 광학 품질 조회</button>
      {opticalError && <p role="status">{opticalError}</p>}
      {optical && <div aria-live="polite">
        <p>One Map 반텐 전역 · {optical.resolution_m}m 검사 격자</p>
        <div className="dc-table-scroll"><table>
          <thead><tr><th>센서</th><th>연도</th><th>장면</th><th>물리 피복</th><th>QA 유효 피복</th><th>Data Lake</th><th>학습 검수</th></tr></thead>
          <tbody>{optical.rows.map(row => <tr key={row.sensor + row.year}>
            <td>{row.sensor === 'sentinel-2' ? 'Sentinel-2' : 'Landsat'}</td><td>{row.year}</td>
            <td>{row.scene_count}{row.sensor === 'landsat' && ' · 포화 QA ' + row.radsat_scenes}</td>
            <td>{(row.physical_fraction * 100).toFixed(2)}%</td><td>{(row.clear_fraction * 100).toFixed(2)}%</td>
            <td>{row.registration === 'REGISTERED_PRIVATE' ? '기관 비공개 등록' : '등록 대기'}</td>
            <td>{row.training_gate === 'QUALITY_BLOCKED' ? 'QA 기준 미달' : row.candidate_status === 'WEAK_REFERENCE_CANDIDATE' ? '약한 참조 후보' : '참조 검토 대기'}</td>
          </tr>)}</tbody>
        </table></div>
      </div>}
      <SentinelGapPanel api={getJson} base={base}/>
    </div>
  </ReferencePanel>;
}
