import {useEffect, useState} from 'react';

type Api = <T>(path: string, init?: RequestInit) => Promise<T>;
type Job = {state: string; max_bytes: number; failure?: string; events: {state: string; actor: string; at: string}[]};
type Action = 'approve' | 'start' | 'pause' | 'resume' | 'register';
const jobLabels: Record<string, string> = {
  APPROVED: '승인됨', QUEUED: '실행 대기', RUNNING: '수집·검사 중', PAUSE_REQUESTED: '중단 요청됨',
  PAUSED: '중단됨', INTERRUPTED: '중단된 실행 확인', QC_READY: 'QC 통과 · 검토 대기',
  REGISTER_QUEUED: '등록 대기', REGISTERING: '등록 중', REGISTERED_PRIVATE: '기관 비공개 등록 완료',
  BLOCKED: '차단',
};
const actionLabels = {approve: '수집 승인', start: '수집 실행', pause: '수집 중단',
  resume: '수집 재개', register: 'QC 승인 및 등록'};
const activeStates = new Set(['QUEUED', 'RUNNING', 'PAUSE_REQUESTED', 'REGISTER_QUEUED', 'REGISTERING']);

function errorText(error: unknown) {
  return error instanceof Error ? error.message : 'COLLECTION_API_FAILED';
}

export function CollectionJobControls({api, planId, onReceipt, receiptStatus}: {
  api: Api; planId: string; onReceipt: () => Promise<void>; receiptStatus: string;
}) {
  const [job, setJob] = useState<Job | null>();
  const [operator, setOperator] = useState('');
  const [reviewer, setReviewer] = useState('');
  const [budget, setBudget] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const route = '/jobs/' + planId;
  const state = job?.state;
  const legacy = !job && ['BLOCKED', 'REGISTERED_PRIVATE'].includes(receiptStatus);
  const recoverable = state === 'BLOCKED' && ['OSError', 'COLLECTION_WORKSPACE_IO_FAILED', 'PROVIDER_HTTP_429']
    .includes(job?.failure ?? '');
  const reviewable = state && (['QC_READY', 'REGISTER_QUEUED', 'REGISTERING'].includes(state)
    || (recoverable && ['STAGING_VALIDATED', 'REGISTERED_PRIVATE'].includes(receiptStatus)));

  useEffect(() => {
    const controller = new AbortController();
    const read = () => api<{job: Job | null}>(route, {signal: controller.signal})
      .then(data => { if (!controller.signal.aborted) setJob(data.job); })
      .catch(reason => { if (!controller.signal.aborted) setError(errorText(reason)); });
    void read();
    const interval = state && activeStates.has(state) ? window.setInterval(read, 350) : undefined;
    return () => { controller.abort(); window.clearInterval(interval); };
  }, [api, route, state]);

  useEffect(() => {
    if (state && ['PAUSED', 'QC_READY', 'REGISTERED_PRIVATE', 'BLOCKED'].includes(state)) {
      void onReceipt().catch(reason => setError(errorText(reason)));
    }
  // The plan is fixed for this component instance.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state]);

  async function submit(action: Action) {
    setBusy(true);
    setError('');
    const credential = action === 'register' ? reviewer : operator;
    try {
      const data = await api<{job: Job}>(route + '/' + action, {
        method: 'POST', headers: {Authorization: 'Bearer ' + credential, 'Content-Type': 'application/json'},
        body: action === 'approve' ? JSON.stringify({max_bytes: Number(budget)}) : undefined,
      });
      setJob(data.job);
      if (action === 'register') setReviewer('');
    } catch (reason) { setError(errorText(reason)); }
    finally { setBusy(false); }
  }
  const button = (action: Action, disabled: boolean) => <button type="button" disabled={busy || disabled}
    onClick={() => void submit(action)}>{actionLabels[action]}</button>;

  return <section aria-label="수집 운영 및 검토">
    {(job || !legacy) && <>
      <h4>수집 운영 및 검토</h4>
      {state && <p role="status" data-testid="collection-job-state">{jobLabels[state] ?? state}</p>}
      {job && <p>승인 상한 {job.max_bytes.toLocaleString()} B {job.failure && ' · ' + job.failure}</p>}
      {!legacy && (state !== 'BLOCKED' || recoverable) && state !== 'REGISTERED_PRIVATE' && <div className="dc-filter-three">
        {job !== undefined && !job && <label>승인 전송 한도 (B)<input type="number" min="1" max="2000000000"
          value={budget} onChange={event => setBudget(event.target.value)}/></label>}
        {job !== undefined && !reviewable && <label>수집 운영 토큰<input type="password" autoComplete="off"
          value={operator} onChange={event => setOperator(event.target.value)}/></label>}
        {job === null && button('approve', !operator || !Number.isSafeInteger(Number(budget)) || Number(budget) < 1)}
        {state === 'APPROVED' && button('start', !operator)}
        {state && ['APPROVED', 'QUEUED', 'RUNNING'].includes(state) && button('pause', !operator)}
        {state && (['PAUSED', 'QUEUED', 'RUNNING', 'PAUSE_REQUESTED'].includes(state)
          || (recoverable && !reviewable)) && button('resume', !operator)}
        {reviewable && <>
          <label>QC 검토 토큰<input type="password" autoComplete="off" value={reviewer}
            onChange={event => setReviewer(event.target.value)}/></label>
          {button('register', !reviewer)}
        </>}
      </div>}
      {job && <details><summary>승인·실행 이력</summary>
        <ol>{job.events.map((item, index) => <li key={index}>
          {jobLabels[item.state] ?? item.state} · {item.actor} · {item.at}
        </li>)}</ol></details>}
    </>}
    {error && <p className="dc-error" role="alert">수집 요청 실패 · {error}</p>}
  </section>;
}

type Gap = {
  year: number; analysis_grid_m: number; aoi_pixels: number; clear_pixels: number;
  qa_gap_pixels: number; no_source_pixels: number; shortlist: {id: string}[];
  threshold_additional_clear_pixels: number; threshold_full_cog_bytes: number | null;
  threshold_shortlist_scenes: number | null; shortlist_full_cog_bytes: number | null;
  footprint_covered_gap_pixels: number;
};

export function SentinelGapPanel({api, base}: {api: Api; base: string}) {
  const [series, setSeries] = useState<{rows: Gap[]; checked_at: string}>();
  const [year, setYear] = useState(2021);
  const [error, setError] = useState('');
  const row = series?.rows.find(item => item.year === year);
  const href = base + '/banten-sentinel-gaps/' + year;
  const gb = (bytes: number | null) => bytes === null ? '산정 불가' : (bytes / 1e9).toFixed(2) + ' GB';
  const load = () => api<{rows: Gap[]; checked_at: string}>('/banten-sentinel-gaps')
    .then(data => setSeries(data)).catch(reason => setError(errorText(reason)));

  return <section aria-label="반텐 Sentinel-2 공백 지도">
    <button type="button" onClick={() => { setError(''); void load(); }}>반텐 Sentinel-2 공백 지도 조회</button>
    {error && <p role="alert">{error}</p>}
    {row && <div>
      <label>공백 지도 연도 <select value={year} onChange={event => setYear(Number(event.target.value))}>
        {series?.rows.map(item => <option key={item.year}>{item.year}</option>)}
      </select></label>
      <p>One Map 반텐 전역 · 동일 연도 원본 · {row.analysis_grid_m}m 격자 · {series?.checked_at.slice(0, 10)}</p>
      <figure style={{margin: 0, maxWidth: 525}}>
        <img key={year} src={href + '/png'} alt={year + '년 반텐 Sentinel-2 유효 피복과 공백'}
          style={{display: 'block', width: '100%', maxHeight: 360, objectFit: 'contain'}}/>
        <figcaption>청록 유효 · 주황 QA 공백 · 빨강 원본 피복 공백</figcaption>
      </figure>
      <div className="dc-table-scroll"><table>
        <thead><tr><th>유효 피복</th><th>원본 피복 공백</th><th>QA 공백</th><th>80% 목표 후보</th><th>공백 전역 후보</th></tr></thead>
        <tbody><tr><td>{(row.clear_pixels / row.aoi_pixels * 100).toFixed(2)}%</td>
          <td>{(row.no_source_pixels / 100).toFixed(2)} km²</td><td>{(row.qa_gap_pixels / 100).toFixed(2)} km²</td>
          <td>{row.threshold_shortlist_scenes ?? '—'}장 · {gb(row.threshold_full_cog_bytes)}</td>
          <td>{row.shortlist.length}장 · {gb(row.shortlist_full_cog_bytes)}</td></tr></tbody>
      </table></div>
      <p>동년 6~10월 고정 STAC 검색 첫 페이지 기준입니다. 공백과 겹치는 장면의 6밴드+SCL 원본 COG 전송량을 추정했습니다.
        실제 유효 피복은 수집 후 픽셀 QA에서 확정합니다.</p>
      <a href={href + '/tif'}>공백 지도 GeoTIFF 다운로드</a>
    </div>}
  </section>;
}
