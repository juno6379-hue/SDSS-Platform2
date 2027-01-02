import {useEffect, useState} from 'react';

const root = '/api/v1/dashboard';
const stageTitle = {collection: '수집', preprocessing: '전처리', training: '학습'} as const;
const sourceTitle: Record<string,string> = {
  DATAHUB_COLLECTION_JOURNAL: 'DataHub 작업 원장',
  NATIVE_COLLECTION_RECEIPT: '원본 수집 영수증',
  REGIONAL_INTAKE_REPORT: '자동 입고 처리 기록',
  VERIFIED_TRAINING_REPORT: '모델 등록 학습 기록',
  'sdss-banten-same-scene-job/1': 'GEE·STAC 동일 장면 비교',
  'sdss-banten-sentinel-coverage-job/1': 'Sentinel-2 공백 검증',
  'sdss-gee-staging-process-job/1': 'GEE Processor',
};

type Candidate = {
  id: string; model_id: string; version: string; sensor: string | null; year: number | null;
  region_scope: string[]; state: string; active: boolean; kind: 'lineage' | 'lifecycle';
  independent_validation: boolean;
};
type CandidateDetail = Candidate & {
  training: {
    datasets: {id: string; sha256: string; catalog_link: boolean}[];
    samples?: number | null; run_id?: string; report_sha256?: string;
  };
  validation: {
    axis: string; reference_kind: string; reference_sha256?: string; split_sha256?: string;
    source?: string; sample_count?: number; independent_accuracy_measured: boolean;
  }[];
  blockers: string[];
};
type Job = {
  id: string; stage: keyof typeof stageTitle; region?: string; year?: number; product?: string;
  status: string; source: string; at: string; candidate_id?: string; failure?: string;
};
type Result = {result_id: string; title: string; usage: string; registered_at: string};
export type Portfolio = {
  schema: string; candidates: Candidate[]; candidates_has_more: boolean; experiments: Candidate[];
  jobs: Job[]; results: Result[]; collection_journal: string; regional_intake: string;
};

function get(path: string, authorization: string, signal: AbortSignal) {
  return fetch(root + path, {
    headers: {Authorization: authorization}, cache: 'no-store',
    signal: AbortSignal.any([signal, AbortSignal.timeout(28000)]),
  }).then(response => {
    if (!response.ok) throw new Error();
    return response.json();
  });
}

export function useDashboardPortfolio(authorization: string, revision: number) {
  const [state, setState] = useState<{authorization: string; data?: Portfolio; error?: boolean}>();
  useEffect(() => {
    setState(undefined);
    if (!authorization) return;
    const controller = new AbortController();
    get('/portfolio', authorization, controller.signal).then(value => {
      if (value.schema !== 'sdss-dashboard-portfolio/1' || ![value.candidates,value.experiments,value.jobs,value.results].every(Array.isArray)) throw new Error();
      if (!controller.signal.aborted) setState({authorization, data: value});
    }).catch(() => {
      if (!controller.signal.aborted) setState({authorization, error: true});
    });
    return () => controller.abort();
  }, [authorization, revision]);
  return authorization && state?.authorization === authorization ? state : undefined;
}

function candidateLabel(row: Candidate) {
  const region = row.region_scope.map(value => value === 'banten' ? '반텐' : value === 'west-java' ? '서자바' : value).join('·');
  return [region, row.sensor, row.year, row.kind === 'lineage' ? 'RF 시험' : row.version].filter(Boolean).join(' · ');
}

function dateLabel(stamp: string) {
  const date = new Date(stamp);
  return Number.isFinite(date.getTime()) ? date.toLocaleString('ko-KR', {timeZone: 'Asia/Seoul'}) : stamp;
}

function ReferenceDetails({item, onDataset}:{item: CandidateDetail; onDataset:(id:string)=>void}) {
  const training = item.training;
  return <div className="db-portfolio-evidence">
    <p>후보 ID <code>{item.id}</code></p>
    <h4>학습 데이터셋</h4>
    {training.datasets.length ? <ul>{training.datasets.map(row => <li key={row.id}>
      {row.catalog_link ? <button type="button" className="db-text-action" onClick={() => onDataset(row.id)}>{row.id}</button> : <code>{row.id}</code>}
      <small>SHA-256 <code>{row.sha256}</code></small>
    </li>)}</ul> : <p>등록된 학습 Dataset 계보 미확인</p>}
    {training.samples != null && <p>학습 표본 {training.samples.toLocaleString('ko-KR')}개</p>}
    {training.run_id && <p>학습 Job <code>{training.run_id}</code></p>}
    <h4>검증 데이터셋·표본</h4>
    {item.validation.length ? <ul>{item.validation.map(row => <li key={row.axis}>
      <strong>{row.independent_accuracy_measured ? '독립 검증' : row.reference_kind === 'product_agreement' ? '제품 교차 비교' : '약한 참조 검증'}</strong>
      {row.source && ' · ' + row.source}{row.sample_count != null && ' · ' + row.sample_count.toLocaleString('ko-KR') + '개'}
      {row.reference_sha256 && <small>검증 참조 SHA-256 <code>{row.reference_sha256}</code></small>}
      {row.split_sha256 && <small>검증 분할 SHA-256 <code>{row.split_sha256}</code></small>}
    </li>)}</ul> : <p>등록된 검증 자료 없음</p>}
    <p>{item.independent_validation ? '독립 검증 기록 있음' : '독립 정확도 미산정'} · {item.active ? '활성' : '운영 미활성'}</p>
  </div>;
}

export function DashboardCandidates({data, authorization, onDataset, selected, onSelect}:
  {data:Portfolio; authorization:string; onDataset:(id:string)=>void; selected:string; onSelect:(id:string)=>void}) {
  const [detail, setDetail] = useState<{authorization:string; item?:CandidateDetail; error?:boolean}>();
  const current = detail?.authorization === authorization ? detail : undefined;
  const candidates = [...data.candidates, ...data.experiments];
  useEffect(() => {
    setDetail(undefined);
    if (!selected || !authorization) return;
    const controller = new AbortController();
    get('/candidates/' + encodeURIComponent(selected), authorization, controller.signal).then(value => {
      if (value.id !== selected || !Array.isArray(value.training?.datasets) || !Array.isArray(value.validation)) throw new Error();
      if (!controller.signal.aborted) setDetail({authorization, item: value});
    }).catch(() => {
      if (!controller.signal.aborted) setDetail({authorization, error: true});
    });
    return () => controller.abort();
  }, [authorization, selected]);
  return <details className="db-portfolio-section" open={selected ? true : undefined}>
    <summary>후보별 학습·검증 데이터셋 · {candidates.length}건</summary>
    <p>모델 이력 {data.candidates.length}{data.candidates_has_more ? '+' : ''}건 · 기관 비공개 RF 실험 {data.experiments.length}건</p>
    <label>모델 후보 <select value={selected} onChange={event => onSelect(event.target.value)}>
      <option value="">후보 선택</option>
      {candidates.map(row => <option key={row.id} value={row.id}>{candidateLabel(row)}</option>)}
    </select></label>
    {selected && current?.item?.id === selected && <ReferenceDetails item={current.item} onDataset={onDataset}/>}
    {selected && current?.error && <p role="alert">후보 데이터셋 계보를 조회할 수 없습니다.</p>}
    {selected && !current && <p role="status">학습·검증 근거를 조회하고 있습니다.</p>}
  </details>;
}

export function DashboardJobs({data, onCandidate}:{data:Portfolio; onCandidate:(id:string)=>void}) {
  return <div className="db-portfolio-section" aria-label="수집·전처리·학습 Job">
    {data.collection_journal === 'UNAVAILABLE' && <p role="alert">DataHub 수집 원장 조회 실패</p>}
    {data.regional_intake !== 'AVAILABLE' && <p>서자바 자동 입고 기록 미확인</p>}
    {(Object.keys(stageTitle) as (keyof typeof stageTitle)[]).map(stage => {
      const rows = data.jobs.filter(row => row.stage === stage);
      return <details key={stage}><summary>{stageTitle[stage]} Job · {rows.length}건</summary>
        {rows.length ? <ul>{rows.map(row => <li key={row.source + ':' + row.id}>
          <strong>{[row.region,row.product,row.year].filter(Boolean).join(' · ') || sourceTitle[row.source] || row.source}</strong>
          <small>{row.status} · {sourceTitle[row.source] || row.source} · {dateLabel(row.at)}</small>
          <small>Job ID <code>{row.id}</code></small>
          {row.failure && <small>차단 사유 {row.failure}</small>}
          {row.candidate_id && <button className="db-text-action" onClick={() => onCandidate(row.candidate_id!)}>학습 후보 보기</button>}
        </li>)}</ul> : <p>기록 없음</p>}
      </details>;
    })}
  </div>;
}

export function DashboardResults({data, onResult}:{data:Portfolio; onResult:(id:string)=>void}) {
  return <details className="db-portfolio-section">
    <summary>Data Lake 등록 주제도 · {data.results.length}건</summary>
    <ul aria-label="등록 주제도 결과">{data.results.map(result => <li key={result.result_id}>
      <button type="button" className="db-text-action" aria-label={result.title + ' 결과 열기'}
        data-result-id={result.result_id} onClick={() => onResult(result.result_id)}>{result.title}</button>
      <small>결과 ID <code>{result.result_id}</code></small>
    </li>)}</ul>
  </details>;
}
