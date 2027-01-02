import {useEffect, useState} from 'react';
import {DashboardIcon, DashboardSidebar} from './DashboardReference';
import BantenCoverageAudit from './BantenCoverageAudit';
import DataHubCollectionPanel from './DataHubCollectionPanel';
import GeeProcessorReview from './GeeProcessorReview';
import {bantenCollectorDataset} from './BantenDataHandoff';
import type {CatalogRegistry} from './catalogRegistry';
import './gee-collection-workspace.css';

const root = '/api/v1/datahub/gee/workspace';
const tabs = ['수집원', '검색·AOI', '처리 규격', '승인·전송 한도', '작업 모니터', '품질·영수증', '등록·활용'] as const;
const fmt = new Intl.NumberFormat('ko-KR');
const quantity = (value: number | null) => value == null ? '미확인' : fmt.format(value);
type Mark = {id: string; title: string; status: string; detail: string; evidence?: string[]};
type Source = Mark & {category: string; provider: string; asset_ids: string[]; bands: string[]; temporal: string; resolution_m?: number[] | null; blocker?: string; docs_url?: string; searchable?: boolean};
type Dataset = {id: string; title: string; product_id: string; quality_status: string; access: string; version: string; sha256: string; receipt_id: string};
type Workload = {status: string; checked_at?: string; blockers: string[]; windows: number | null; tasks: number | null; max_bytes: number | null; submitted: number | null; received_bytes: number | null};
type NativeQc = {status: string; product_count: number; sample_count: number; products: {source_id: string; title: string; samples: {observed_at: string; version: string; status: string; metrics: {id: string; unit: string; pixels: number}[]}[]}[]};
type LandsatAudit = {scene: string; observed_at: string; native_pixels: number; common_clear_pixels: number; qa_pixel_match: number; qa_radsat_match: number; metadata_limitation?: string};
type ReferenceAudit = {worldcover_2021?: {weak_agreement_pct: number; mapped_ha: number}; mapbiomas_2024?: {common_thematic_ha: number; missing_native_years: number[]}; dynamic_world_status?: string; klhk_status?: string};
type Workspace = {schema: string; sources: Source[]; boundary: {crs?: string; sha256?: string; bbox?: number[] | null}; recipes: Record<string, unknown>[]; workload: Workload; stages: Mark[]; checks: Mark[]; datasets: Dataset[]; results?: {native_qc?: NativeQc; b3_landsat?: LandsatAudit; b5?: ReferenceAudit}};
type Search = {status: string; blocker?: string; plan_id?: string; candidates: {id: string; observed_at?: string; version?: string; cloud_cover?: number}[]; excluded?: {id: string; reason: string}[]; truncated?: boolean};

function display(value: unknown) {
  if (value == null || value === '') return '미확인';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

function MarkTable({items}: {items: Mark[]}) {
  return <div className="gee-overflow"><table><thead><tr><th>단계</th><th>상태</th><th>판정 근거</th></tr></thead>
    <tbody>{items.map(item => <tr key={item.id}><th scope="row">{item.id} {item.title}</th><td>{item.status}</td><td>{item.detail}{item.evidence?.map(ref => <small key={ref}>{ref}</small>)}</td></tr>)}</tbody>
  </table></div>;
}

export function GeeWorkspaceLink({onOpen}: {onOpen: () => void}) {
  return <button type="button" className="secondary" onClick={onOpen}>GEE 수집·처리 작업공간 →</button>;
}

export default function GeeCollectionWorkspace({registry, onNavigate, onDataset}: {
  registry: CatalogRegistry; onNavigate: (step: number) => void; onDataset: (step: number, id: string) => void;
}) {
  const authorization = registry.scope === 'organization' && registry.registered ? registry.authorization() : '';
  const [view, setView] = useState<{authorization: string; data: Workspace}>();
  const [error, setError] = useState('');
  const [tab, setTab] = useState(0);
  const [processorInput, setProcessorInput] = useState('');
  const [collectionOpen, setCollectionOpen] = useState(false);
  const [revision, refresh] = useState(0);
  const [sourceId, setSource] = useState('gee-sentinel-2-l2a');
  const [filter, setFilter] = useState('');
  const [start, setStart] = useState('2022-08-01');
  const [end, setEnd] = useState('2022-09-01');
  const [searchRequest, setSearchRequest] = useState<{source: string; start: string; end: string}>();
  const [searchView, setSearchView] = useState<{authorization: string; result: Search}>();
  const [searchError, setSearchError] = useState('');
  const data = authorization && view?.authorization === authorization ? view.data : undefined;
  const search = authorization && searchView?.authorization === authorization ? searchView.result : undefined;
  const source = data?.sources.find(row => row.id === sourceId) ?? data?.sources[0];
  const eligibleInputs = authorization ? registry.rows.filter(row => bantenCollectorDataset(row) && row.gapEligible !== '' && row.quality === 'PASS') : [];
  const input = eligibleInputs.find(row => row.id === processorInput);

  useEffect(() => {
    setError('');
    setView(undefined);
    if (!authorization) return;
    const controller = new AbortController();
    fetch(root, {headers: {Authorization: authorization}, cache: 'no-store', signal: controller.signal})
      .then(async response => {
        if (!response.ok) throw new Error();
        const payload: Workspace = await response.json();
        if (payload.schema !== 'sdss-gee-workspace/1' || !Array.isArray(payload.sources)) throw new Error();
        if (!controller.signal.aborted) setView({authorization, data: payload});
      }).catch(() => {
        if (!controller.signal.aborted) setError('기관 권한 또는 작업공간 조회 연결을 확인해 주세요.');
      });
    return () => controller.abort();
  }, [authorization, revision]);

  useEffect(() => {
    setSearchView(undefined);
    setSearchError('');
    if (!authorization || !searchRequest) return;
    const controller = new AbortController();
    fetch(root + '/search', {
      method: 'POST', headers: {Authorization: authorization, 'Content-Type': 'application/json'}, cache: 'no-store',
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(45000)]),
      body: JSON.stringify({source_id: searchRequest.source, start: searchRequest.start, end: searchRequest.end, region: 'banten', limit: 8}),
    }).then(async response => {
      if (!response.ok) throw new Error();
      const result: Search = await response.json();
      if (!controller.signal.aborted) setSearchView({authorization, result});
    }).catch(() => {
      if (!controller.signal.aborted) setSearchError('검색에 실패했습니다. 날짜와 기관 연결을 확인해 주세요.');
    });
    return () => controller.abort();
  }, [authorization, searchRequest]);

  return <div className="db-shell gee-shell">
    <DashboardSidebar active={1} onNavigate={onNavigate}/>
    <main className="gee-main">
      <header className="gee-heading"><div><h1><DashboardIcon name="data" size={24}/> GEE 수집·처리 작업공간</h1><p>반텐 · One Map 경계 · 기관 Data Lake</p></div>
        <div className="button-row"><button type="button" className="secondary" onClick={() => onNavigate(1)}>데이터 카탈로그</button>
          {authorization && <button type="button" onClick={() => refresh(revision + 1)}>새로고침</button>}</div></header>
      {!authorization && <section className="db-panel"><h2>기관 카탈로그 연결</h2><p>데이터 카탈로그에서 기관 인증을 완료하면 등록 자료와 실증 결과를 조회할 수 있습니다.</p></section>}
      {authorization && !data && <p role={error ? 'alert' : 'status'}>{error || '기관 작업공간을 불러오는 중입니다.'}</p>}
      {data && <>
        <nav className="gee-tabs" aria-label="GEE 작업공간 세부 기능">{tabs.map((label, index) => <button type="button" key={label} aria-current={tab === index ? 'page' : undefined} onClick={() => setTab(index)}>{label}</button>)}</nav>
        <section className="db-panel gee-panel" aria-label={tabs[tab]}>
          <h2>{tabs[tab]}</h2>
          {tab === 0 && <><label>수집원 검색 <input value={filter} onChange={event => setFilter(event.target.value)} placeholder="예: Sentinel, CHIRPS"/></label>
            <div className="gee-overflow"><table><thead><tr><th>제품</th><th>제공기관</th><th>해상도</th><th>상태·근거</th><th>선택</th></tr></thead>
              <tbody>{data.sources.filter(row => (row.title + ' ' + row.id + ' ' + row.provider).toLowerCase().includes(filter.trim().toLowerCase())).map(row => <tr key={row.id}><th scope="row">{row.title}</th><td>{row.provider}</td><td>{row.resolution_m ? row.resolution_m.join(' / ') + ' m' : '제품별'}</td><td>{row.status} {row.blocker}</td><td><button type="button" onClick={() => {setSource(row.id); setSearchRequest(undefined); setTab(1);}}>검색 조건</button></td></tr>)}</tbody>
            </table></div></>}
          {tab === 1 && <><dl className="gee-meta"><dt>경계와 좌표계</dt><dd>One Map 반텐 · {display(data.boundary.crs)}</dd><dt>범위</dt><dd>{data.boundary.bbox?.map(n => n.toFixed(5)).join(', ') || '미확인'}</dd><dt>경계 SHA-256</dt><dd>{display(data.boundary.sha256)}</dd></dl>
            <form className="gee-form" onSubmit={event => {event.preventDefault(); if (source?.searchable && start <= end) setSearchRequest({source: source.id, start, end});}}>
              <label>제품 <select value={source?.id ?? ''} onChange={event => {setSource(event.target.value); setSearchRequest(undefined);}}>{data.sources.map(row => <option key={row.id} value={row.id}>{row.title}</option>)}</select></label>
              <label>시작일 <input type="date" required value={start} onChange={event => {setStart(event.target.value); setSearchRequest(undefined);}}/></label>
              <label>종료일 <input type="date" required value={end} onChange={event => {setEnd(event.target.value); setSearchRequest(undefined);}}/></label>
              <button disabled={!source?.searchable || !start || !end || start > end}>장면 후보 검색</button>
            </form>
            {source && <p>{source.asset_ids.join(' · ')} · {display(source.temporal)} · {source.bands.join(', ')}{source.docs_url && <> · <a href={source.docs_url} target="_blank" rel="noreferrer">제품 문서</a></>}</p>}
            {searchRequest && !search && !searchError && <p role="status">GEE 장면 메타데이터를 검색하는 중입니다.</p>}
            {searchError && <p role="alert">{searchError}</p>}
            {search && <div aria-live="polite"><p>{search.status} · 후보 {fmt.format(search.candidates.length)}건 {search.truncated && '· 표본 상한 적용'}{search.blocker && ' · ' + search.blocker}</p>
              {search.plan_id && <p>검색 식별자 <code>{search.plan_id}</code></p>}
              {search.candidates.length > 0 && <ul>{search.candidates.map(row => <li key={row.id}>{row.id} · {display(row.observed_at)} · {display(row.version)}{typeof row.cloud_cover === 'number' ? ' · 구름 ' + row.cloud_cover + '%' : ''}</li>)}</ul>}
              {!!search.excluded?.length && <details><summary>제외된 후보</summary><ul>{search.excluded.map(row => <li key={row.id}>{row.id} · {row.reason}</li>)}</ul></details>}
            </div>}</>}
          {tab === 2 && <>{data.recipes.map((recipe, index) => <details key={String(recipe.id ?? recipe.recipe_id ?? index)}><summary>{display(recipe.title ?? recipe.id ?? recipe.recipe_id ?? recipe.product_id)}</summary>
            <dl className="gee-meta">{Object.entries(recipe).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{display(value)}</dd></div>)}</dl></details>)}
            <label>검수된 Processor 입력 <select value={input?.id ?? ''} onChange={event => setProcessorInput(event.target.value)}>
              <option value="">자료 선택</option>{eligibleInputs.map(row => <option key={row.id} value={row.id}>{row.name} · {row.from}</option>)}
            </select></label>
            {input && <GeeProcessorReview key={input.id} datasetId={input.id} readAuthorization={registry.authorization}/>}
          </>}
          {tab === 3 && <><dl className="gee-meta"><dt>승인 범위</dt><dd>반텐 2022 · {quantity(data.workload.windows)}개 창 · {quantity(data.workload.tasks)}개 작업</dd><dt>전송 상한</dt><dd>{quantity(data.workload.max_bytes)} B</dd><dt>현장 확인 시각</dt><dd>{display(data.workload.checked_at)}</dd></dl>
            <p role="status">{data.workload.status}</p><ul>{data.workload.blockers.map(reason => <li key={reason}>{reason === 'BLOCKED_WORKER_GCS_OBJECT_PERMISSIONS' ? '작업 계정의 GCS 객체 권한이 확인되지 않았습니다. 승인 경로 목록 조회 HTTP 403.' : reason}</li>)}</ul>
            <button type="button" aria-expanded={collectionOpen} className="secondary" onClick={() => setCollectionOpen(!collectionOpen)}>수집 승인·작업 관리</button>
            {collectionOpen && <DataHubCollectionPanel onRegistered={() => {registry.refresh(); refresh(revision + 1);}} readAuthorization={registry.authorization}/>}
          </>}
          {tab === 4 && <dl className="gee-meta"><dt>상태</dt><dd>{data.workload.status}</dd><dt>제출 확인</dt><dd>{quantity(data.workload.submitted)}개</dd>
            <dt>수신 확인</dt><dd>{quantity(data.workload.received_bytes)} B</dd><dt>증거 확인 시각</dt><dd>{display(data.workload.checked_at)}</dd></dl>}
          {tab === 5 && <><BantenCoverageAudit authorization={authorization}/>
            {data.results?.b3_landsat && <details><summary>2022 Landsat 동일 장면 GEE·STAC 표본 검증</summary>
              <p>{data.results.b3_landsat.scene} · {data.results.b3_landsat.observed_at}</p>
              <p>원천 격자 {quantity(data.results.b3_landsat.native_pixels)}픽셀 · 공통 유효 {quantity(data.results.b3_landsat.common_clear_pixels)}픽셀 · QA_PIXEL {display(data.results.b3_landsat.qa_pixel_match)} · QA_RADSAT {display(data.results.b3_landsat.qa_radsat_match)}</p>
              <p>{data.results.b3_landsat.metadata_limitation}</p>
            </details>}
            {data.results?.b5 && <details><summary>외부 토지피복 참조 · 반텐</summary>
              {data.results.b5.worldcover_2021 && <p>동년 Esri–WorldCover 2021 약한 참조 일치도 {data.results.b5.worldcover_2021.weak_agreement_pct.toFixed(2)}% · 비교 면적 {fmt.format(data.results.b5.worldcover_2021.mapped_ha)} ha</p>}
              {data.results.b5.mapbiomas_2024 && <p>동년 MapBiomas–Esri 2024 공통 유효 면적 {fmt.format(data.results.b5.mapbiomas_2024.common_thematic_ha)} ha · MapBiomas 원본 미확보 연도 {data.results.b5.mapbiomas_2024.missing_native_years.join(', ')}</p>}
              <p>KLHK {display(data.results.b5.klhk_status)} · Dynamic World {display(data.results.b5.dynamic_world_status)} · 독립 정확도 미산정</p>
            </details>}
            {data.results?.native_qc && <details><summary>원천 자료 QC · {data.results.native_qc.product_count}개 제품 / {data.results.native_qc.sample_count}개 장면</summary>
              <MarkTable items={data.results.native_qc.products.flatMap(product => product.samples.map(sample => ({
                id: product.source_id + ' ' + sample.observed_at, title: product.title, status: sample.status,
                detail: sample.version + ' · ' + sample.metrics.map(metric => metric.id + ' (' + metric.unit + ', ' + fmt.format(metric.pixels) + ' 픽셀)').join(' · '),
              })))}/><p>QC 범위는 기존 승인에 포함된 표본입니다. 독립 과학 검증은 미산정입니다.</p>
            </details>}
          </>}
          {tab === 6 && <><nav className="gee-actions" aria-label="등록 결과 활용"><button onClick={() => onNavigate(12)}>GeoAI Toolbox</button><button onClick={() => onNavigate(14)}>WebGIS Analysis</button><button onClick={() => onNavigate(7)}>GeoLLM Assistant</button><button onClick={() => onNavigate(6)}>Model &amp; MLOps</button><button onClick={() => onNavigate(19)}>Reports</button><button onClick={() => onNavigate(20)}>RDTR</button></nav>
            <div className="gee-overflow"><table><thead><tr><th>등록 자료</th><th>버전</th><th>품질·접근</th><th>영수증</th></tr></thead>
              <tbody>{data.datasets.map(row => <tr key={row.id}><th scope="row"><button onClick={() => onDataset(1, row.id)}>{row.title}</button><small>{row.product_id}</small></th><td>{display(row.version)}</td><td>{row.quality_status} · {row.access}</td><td>{display(row.receipt_id)}</td></tr>)}</tbody>
            </table></div></>}
        </section>
        <details className="db-panel gee-panel"><summary>실증 단계 B0–B8</summary><MarkTable items={data.stages}/></details>
        <details className="db-panel gee-panel"><summary>수용시험 GEE-01–30</summary><MarkTable items={data.checks}/></details>
      </>}
    </main>
  </div>;
}
