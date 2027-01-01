import {useEffect,useRef,useState} from 'react';
import {API_BASE} from './api';
import {toolboxModels} from './toolboxAdapter';
import './banten-data-handoff.css';
import './gee-input-readiness.css';

type Requirement = {
  id: string; label: string; required: boolean; independent: boolean;
  status: 'ELIGIBLE'|'MISSING'|'BLOCKED'; blockers: string[]; dataset_ids: string[];
  eligible_count: number; candidate_count: number;
};
type Specialty = {id: string; label: string; inputs: string[]; status: 'BLOCKED'; execution_allowed: false};
type Readiness = {
  schema: 'sdss-toolbox-input-readiness/1'; model_id: string; status: 'READY'|'BLOCKED';
  required_met: number; required_total: number; requirements: Requirement[];
  signature: {id: string; version: string; sha256: string}|null;
  independent_validation: {reference_ready: boolean; accuracy: null};
  deployment: {allowed: false; status: 'BLOCKED'}; specialties: Specialty[]; execution_started: false;
};
type Result = {data: Readiness}|{error: string};

export type GeeInputReadinessProps = {
  readAuthorization: () => string;
  datasetId?: string; modelId?: string; region?: string; start?: string; end?: string;
  onOpenDataset?: (id: string) => void;
};
const labels: Record<string,string> = {
  VALIDATED_FEATURE_REQUIRED:'검수된 가공 피처 필요',
  SAMPLE_OR_GAP_SUPPORT_ONLY:'표본 또는 공백 보완 자료',
  REAL_FEATURE_QC_REQUIRED:'실자료 피처 QC 근거 필요',
  ANALYSIS_RIGHTS_REQUIRED:'분석 사용 승인 필요',
  VERSIONED_FEATURE_PINS_REQUIRED:'피처 버전·레시피·파일 해시 필요',
  AUTHORIZED_SOURCE_LINEAGE_REQUIRED:'접근 가능한 원천 자료의 계보와 해시 필요',
  PROVINCE_COVERAGE_EVIDENCE_REQUIRED:'고정 경계 기준 피복률과 유효 픽셀 비율 검증 필요',
  NATIVE_GRID_REQUIRED:'원천 격자와 실제 해상도 필요',
  FEATURE_REPRESENTATION_REQUIRED:'등록 피처의 형식 근거 필요',
  EXPECTED_INPUT_UNIT_REQUIRED:'요구 단위 확인 필요',
  TIME_KIND_MISMATCH:'관측·정적 기준·미래 전망 구분 확인 필요',
  REQUESTED_PERIOD_NOT_COVERED:'지정 기간 전체의 피처 확보 근거 필요',
  INDEPENDENT_REFERENCE_REQUIRED:'동년 독립 참조 필요',
  INDEPENDENT_REFERENCE_OVERLAPS_TRAINING_SOURCE:'학습 라벨과 독립 참조가 같은 자료를 공유함',
  MODEL_AND_SCENARIO_REQUIRED:'기후 모델과 SSP 필요',
  MATCHED_EVENT_SAR_PAIR_REQUIRED:'같은 궤도의 사건 전후 영상 필요',
  REGISTERED_FEATURE_MISSING:'기관 등록부에서 대응 자료 미확인',
};

function checkedResponse(value: unknown, id: string): Readiness {
  const data = value as Partial<Readiness>|null;
  if (!data || data.schema !== 'sdss-toolbox-input-readiness/1' || data.model_id !== id
    || !['READY','BLOCKED'].includes(data.status || '') || data.execution_started !== false
    || data.deployment?.allowed !== false || data.independent_validation?.accuracy !== null
    || !Array.isArray(data.requirements) || !Array.isArray(data.specialties)
    || !data.requirements.every(row => row && typeof row.label === 'string' && typeof row.required === 'boolean'
      && Array.isArray(row.blockers) && Array.isArray(row.dataset_ids))
    || data.required_total !== data.requirements.filter(row => row.required).length
    || data.required_met !== data.requirements.filter(row => row.required && row.status === 'ELIGIBLE').length
    || (data.status === 'READY') !== (data.required_met === data.required_total)) {
    throw new Error('모델 입력 준비도 응답을 확인할 수 없습니다.');
  }
  return data as Readiness;
}

export default function GeeInputReadiness({
  readAuthorization, datasetId, modelId, region='banten', start, end, onOpenDataset,
}: GeeInputReadinessProps) {
  const [selected,setSelected] = useState<string>(toolboxModels[0].id);
  const [period,setPeriod] = useState({start:'',end:''});
  const [draft,setDraft] = useState({start:'',end:''});
  const [retry,setRetry] = useState(0);
  const [results,setResults] = useState<Record<string,Result>>({});
  const request = useRef<{credential:string;key:string}|null>(null);
  const models = modelId ? toolboxModels.filter(row => row.id === modelId) : toolboxModels;
  const ids = models.map(row => row.id).join(',');
  const active = modelId || selected;
  const credential = readAuthorization();
  const query = new URLSearchParams({region});
  const queryStart = start ?? period.start;
  const queryEnd = end ?? period.end;
  if (queryStart && queryEnd) {query.set('start',queryStart);query.set('end',queryEnd);}
  const queryText = query.toString();
  const key = [ids, queryText, retry].join('|');
  const visible = request.current?.credential === credential && request.current?.key === key ? results : {};
  const detail = visible[active];
  const invalidPeriod = draft.start && draft.end && draft.start > draft.end;

  useEffect(() => {
    setResults({});
    if (!credential || !ids) { request.current=null; return; }
    const current={credential,key};
    request.current=current;
    const controller=new AbortController();
    async function load(id:string) {
      let result:Result;
      try {
        const reply=await fetch(API_BASE + '/v1/toolbox/models/' + encodeURIComponent(id) + '/input-readiness?' + queryText,{
          cache:'no-store',signal:AbortSignal.any([controller.signal,AbortSignal.timeout(20000)]),
          headers:{Authorization:credential},
        });
        if (reply.status===401 || reply.status===403) throw new Error('기관 입력자료 조회 권한을 확인하세요.');
        if (!reply.ok) throw new Error('입력 준비도를 조회할 수 없습니다.');
        result={data:checkedResponse(await reply.json(),id)};
      } catch (error) {
        if (controller.signal.aborted) return;
        result={error:error instanceof Error ? error.message : '입력 준비도 조회에 실패했습니다.'};
      }
      if (!controller.signal.aborted && request.current===current && readAuthorization()===credential) {
        setResults(previous=>({...previous,[id]:result}));
      }
    }
    ids.split(',').forEach(id => {void load(id);});
    return ()=>{controller.abort(); if (request.current===current) request.current=null;};
  },[credential,ids,key,queryText,readAuthorization]);

  return <section className="banten-handoff gir-panel" aria-label="GeoAI 모델 입력 준비도">
    <h2>GeoAI 모델 입력 준비도</h2>
    {!credential ? <p role="status">기관 카탈로그 연결 후 입력 증거를 확인할 수 있습니다.</p> : !ids ? (
      <p role="status">지원하는 GeoAI 모델을 선택하세요.</p>
    ) : <>
      {start === undefined && end === undefined && <form className="gir-period" onSubmit={event=>{
        event.preventDefault();
        if(draft.start&&draft.end&&!invalidPeriod)setPeriod(draft);
      }}>
        <label>평가 시작일 <input type="date" value={draft.start} onChange={event=>setDraft({...draft,start:event.target.value})}/></label>
        <label>평가 종료일 <input type="date" value={draft.end} onChange={event=>setDraft({...draft,end:event.target.value})}/></label>
        <button type="submit" disabled={!draft.start||!draft.end||Boolean(invalidPeriod)}>기간 적용</button>
        {invalidPeriod && <span role="alert">평가 종료일은 시작일 이후여야 합니다.</span>}
      </form>}
      {models.length>1&&<div role="group" aria-label="입력 준비도 모델 선택" className="bh-actions">
        {models.map(model=>{
          const result=visible[model.id];
          return <button key={model.id} type="button" aria-pressed={active===model.id} onClick={()=>setSelected(model.id)}>
            {model.ko} <small>{result && 'data' in result ? result.data.required_met + '/' + result.data.required_total : '—'}</small>
          </button>;
        })}
      </div>}
      {!detail ? <p role="status">기관 입력 증거 조회 중</p> : 'error' in detail ? (
        <div className="bh-unavailable"><p role="alert">{detail.error}</p>
          <button type="button" onClick={()=>setRetry(value=>value+1)}>다시 조회</button></div>
      ) : <>
        <p>
          <strong>필수 입력 {detail.data.required_met}/{detail.data.required_total} 적격</strong>
          {' · '}{detail.data.status==='READY'?'입력 준비 완료':'입력 보완 필요'}
          {queryStart&&queryEnd ? ' · '+queryStart+' ~ '+queryEnd : ' · 평가 기간 미선택'}
        </p>
        {detail.data.signature && <p>입력 계약 {detail.data.signature.id} · {detail.data.signature.version}</p>}
        <ul className="gir-checklist">
          {detail.data.requirements.map(row=><li key={row.id} data-readiness={row.status}>
            <strong>{row.label}</strong>
            <span>{row.required?'필수':'선택'} · {row.independent?'독립 참조 · ':''}{row.status==='ELIGIBLE'?'적격':row.status==='BLOCKED'?'보완 필요':'미확보'}</span>
            {row.blockers.length>0&&<ul>{row.blockers.map(code=><li key={code}>{labels[code] ?? code}</li>)}</ul>}
            {row.dataset_ids.length>0&&<details open={Boolean(datasetId && row.dataset_ids.includes(datasetId))}>
              <summary>등록 근거 {row.candidate_count}건</summary>
              <ul>{row.dataset_ids.map(id=><li key={id}>
                {id===datasetId&&<strong>현재 선택 · </strong>}
                {onOpenDataset?<button type="button" onClick={()=>onOpenDataset(id)}>{id}</button>:<code>{id}</code>}
              </li>)}</ul>
            </details>}
          </li>)}
        </ul>
        <p>독립 참조 {detail.data.independent_validation.reference_ready?'적격':'미확보'} · 독립 정확도 미측정 · 운영 배포 차단</p>
        {detail.data.specialties.length>0&&<details>
          <summary>관련 특화분석 입력과 검증 요구</summary>
          <ul>{detail.data.specialties.map(item=><li key={item.id}>
            <strong>{item.label}</strong> · 실행 근거 검토 대기 · {item.inputs.join(' · ')}
          </li>)}</ul>
        </details>}
      </>}
    </>}
  </section>;
}
