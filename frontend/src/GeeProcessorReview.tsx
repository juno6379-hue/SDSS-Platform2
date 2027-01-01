import {useEffect, useRef, useState} from 'react';

type Plan = {
  dataset_id: string; plan_id: string; result_id: string; native_crs: string; analysis_grid_m: number;
  registered_input_bytes: number; eligible_gap_cells_100m: number; execution_started: boolean;
  recipe: {id: string; version: string; analysis_crs: string};
};
type Result = {
  result_id: string; dataset_id: string; job_id: string; qc_status: string; publication_state: string;
  support: {inside_cells: number; physical_cells: number; valid_cells: number; valid_cells_in_prior_gap: number};
  artifacts: Array<{purpose: string; sha256: string; bytes: number}>;
};

async function readJson<T>(url: string, credential: string, signal: AbortSignal, body?: unknown): Promise<T> {
  const response = await fetch(url, {
    method: body ? 'POST' : 'GET', signal: AbortSignal.any([signal, AbortSignal.timeout(20000)]), cache: 'no-store',
    headers: {Authorization: credential, ...(body ? {'Content-Type': 'application/json'} : {})},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    if (response.status === 404) throw new Error('NOT_FOUND');
    if ([401,403].includes(response.status)) throw new Error('기관 조회 권한을 확인하세요.');
    if (response.status === 409) throw new Error('등록 원본과 처리 범위의 품질 근거를 확인하세요.');
    throw new Error('전처리 API 연결을 확인하세요.');
  }
  return response.json() as Promise<T>;
}

export default function GeeProcessorReview({datasetId, readAuthorization}: {
  datasetId: string; readAuthorization: () => string;
}) {
  const [grid,setGrid]=useState(30);
  const [plan,setPlan]=useState<Plan>();
  const [result,setResult]=useState<Result>();
  const [issue,setIssue]=useState('');
  const [busy,setBusy]=useState(false);
  const active=useRef<AbortController|null>(null);
  useEffect(()=>()=>active.current?.abort(),[]);

  function changeGrid(resolution: number) {
    active.current?.abort();
    setGrid(resolution);setPlan(undefined);setResult(undefined);setIssue('');setBusy(false);
  }

  async function preview() {
    const credential=readAuthorization();
    if (!credential) {setIssue('기관 조회 권한을 확인하세요.');return;}
    active.current?.abort();
    const controller=new AbortController();
    active.current=controller;
    const current=()=>!controller.signal.aborted&&credential===readAuthorization();
    setBusy(true);setIssue('');setPlan(undefined);setResult(undefined);
    try {
      const data=await readJson<Plan>('/api/v1/datahub/gee/processor/plans',credential,controller.signal,
        {dataset_id:datasetId,resolution_m:grid});
      if (!current()) return;
      if (data.dataset_id!==datasetId||data.analysis_grid_m!==grid||data.execution_started) {
        throw new Error('요청한 자료와 처리 계획이 일치하지 않습니다.');
      }
      setPlan(data);
      try {
        const evidence=await readJson<Result>('/api/v1/datahub/gee/processor/results/'+encodeURIComponent(data.result_id),
          credential,controller.signal);
        if (!current()) return;
        if(evidence.result_id!==data.result_id||evidence.dataset_id!==datasetId) throw new Error('결과 계보를 확인하세요.');
        setResult(evidence);
      } catch (err) {
        if(current()) setIssue(err instanceof Error&&err.message==='NOT_FOUND'
          ? '이 격자의 검토용 결과가 아직 등록되지 않았습니다.' : err instanceof Error?err.message:'결과 조회 실패');
      }
    } catch (err) {
      if(current()) setIssue(err instanceof Error&&err.message==='NOT_FOUND'
        ? '기관에 등록된 자료를 찾을 수 없습니다.' : err instanceof Error?err.message:'계획 조회 실패');
    } finally {
      if(current()) setBusy(false);
    }
  }

  return <section className="bh-processor" aria-label="광학 Processor 검토">
    <h4>전처리 계획 및 검토용 결과</h4>
    <label>분석·검증 격자 <select value={grid} onChange={e=>changeGrid(Number(e.target.value))}>
      <option value={30}>30m 분석 격자</option><option value={100}>100m 검증 격자</option>
    </select></label>
    <button type="button" onClick={()=>void preview()} disabled={busy}>{busy?'계획 조회 중':'전처리 계획 확인'}</button>
    {plan&&<div aria-live="polite">
      <p>{plan.recipe.id} {plan.recipe.version} · {plan.native_crs || '원천 CRS 미확인'} → {plan.recipe.analysis_crs} · {plan.analysis_grid_m}m</p>
      <p>등록 입력 {plan.registered_input_bytes.toLocaleString()} B · 기존 100m 적격 공백 {plan.eligible_gap_cells_100m.toLocaleString()}셀</p>
      <p>계획 ID <code>{plan.plan_id}</code></p>
    </div>}
    {result&&<div aria-live="polite">
      <p>검토용 결과 · {result.qc_status} · 파일 {result.artifacts.length}개 · 기관 비공개</p>
      <p>검토 구간 유효 {result.support.valid_cells.toLocaleString()} / {result.support.inside_cells.toLocaleString()}셀
        {' · '}물리 피복 {result.support.physical_cells.toLocaleString()}셀</p>
      <p>Job ID <code>{result.job_id}</code></p><p>Result ID <code>{result.result_id}</code></p>
    </div>}
    {issue&&<p role="status">{issue}</p>}
  </section>;
}
