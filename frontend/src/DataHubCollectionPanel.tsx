import {useCallback, useEffect, useRef, useState} from 'react';
import {ReferencePanel} from './DashboardReference';
import {firstGroupProvinces} from './provinces';
import {CollectionJobControls, SentinelGapPanel} from './DataHubCollectionActions';

const base = '/api/v1/datahub/collection';
type Source = {id: string; name: string; protocol: string; endpoint: string | null; blocker: string | null};
type Candidate = {id: string | number; acquired?: string; missing_assets?: string[]};
type Plan = {plan_id: string; status: string; selected: Candidate[]; additional_candidates_possible: boolean; source: Source};
type Receipt = {status: string; stage: string; stages?: string[]; blockers: string[]; dataset_id?: string; transferred_bytes?: number; qc?: {status: string; inside_aoi_features?: number}; model?: {status: string}};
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
  NO_CANDIDATES: '이번 검색 범위에서 후보 미확인',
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
  const dated = current?.protocol === 'STAC';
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
        body: JSON.stringify({source, region, start, end, limit: dated ? 1 : 8}),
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
      <form className="dc-filter-three" onSubmit={event => { event.preventDefault(); void search(); }}>
        <label>제품·기관
          <select value={source} disabled={busy} onChange={event => setSource(event.target.value)}>
            {sources.map(row => <option key={row.id} value={row.id}>{row.name} · {row.protocol}</option>)}
          </select>
        </label>
        <label>One Map 지역
          <select value={region} disabled={busy} onChange={event => setRegion(event.target.value)}>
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
      {current?.endpoint && <p><a href={current.endpoint} target="_blank" rel="noreferrer">공급기관 서비스</a></p>}
      {current?.blocker && <p>현재 실행 조건 · {current.blocker}</p>}
      {error && <p className="dc-error" role="alert">자료 확인 실패 · {label(error)}</p>}
      {plan && <div aria-live="polite">
        <p><strong>{plan.source.name}</strong> · {label(receipt?.status ?? plan.status)} · 후보 {plan.selected.length}건
          {plan.additional_candidates_possible ? ' · 추가 후보 확인 필요' : ''}</p>
        <ul>{plan.selected.map(row => <li key={row.id}>
          {row.id} {row.acquired?.slice(0, 10)} {row.missing_assets?.length ? ' · 미확인 ' + row.missing_assets.join(', ') : ''}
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
        {receipt.stages && <p>{receipt.stages.map(label).join(' → ')}</p>}
        {receipt.qc && <p>품질검사 · {label(receipt.qc.status)} {receipt.qc.inside_aoi_features === undefined ? '' : ' · 경계 내 객체 ' + receipt.qc.inside_aoi_features + '건'}</p>}
        {receipt.transferred_bytes !== undefined && <p>확보 원본 · {receipt.transferred_bytes.toLocaleString()} B</p>}
        {receipt.dataset_id && <p>등록 ID · <code style={{overflowWrap: 'anywhere'}}>{receipt.dataset_id}</code></p>}
        {receipt.model && <p>분석 입력 상태 · {label(receipt.model.status)}</p>}
        {receipt.blockers.map(reason => <p key={reason}>{label(reason)}</p>)}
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
