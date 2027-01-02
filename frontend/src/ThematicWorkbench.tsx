import {useEffect, useState} from 'react';
import type {Feature, Geometry} from 'geojson';
import WebGISMap, {type Picture} from './WebGISMap';
import './thematic-workbench.css';

const root = '/api/v1/toolbox';
const units = new Intl.NumberFormat('ko-KR', {maximumFractionDigits: 4});

type Ref = {result_id: string; title: string; usage: string};
type Card = {id: string; title: string; model_status: string; missing: string[]; parent_models?: string[]; results: Ref[]};
type Workspace = {schema: string; region: string; registered: number; themes: Card[]; specialties: Card[]};
type Result = {
  schema: string; result_id: string; job_id: string; title: string; evidence_level: string; usage: string;
  limitation: string; deployment: string; independent_accuracy: null; recipe: string;
  metrics: {label: string; value: number; unit: string}[];
  provenance: {dataset_id: string; product: string; source_url: string | null; version: string;
    period: string; observed_at?: string; observed_end?: string; boundary_sha256: string};
  native_grid: {crs: string; pixel_size?: number[]; pixel_unit?: string};
  layout: {bounds: Picture['bounds']; legend: {color: string; label: string}[]};
  artifacts: Record<string, {sha256: string; byte_count: number}>;
};
type DisplayMap = {kind: 'image'; url: string} | {kind: 'line'; feature: Feature<Geometry>};
export type ThematicLayer = {title: string; map: DisplayMap; bounds: Picture['bounds']; legend: Result['layout']['legend']};
type Props = {
  authorization: string; selectedId: string; onSelect: (id: string) => void;
  onNavigate: (step: number, id?: string) => void; onDataset: (id: string) => void;
  compact?: boolean; onMap?: (layer: ThematicLayer | undefined) => void; onOpenModel?: (id: string) => void;
};

function request(url: string, authorization: string, controller: AbortController) {
  return fetch(root + url, {
    cache: 'no-store', headers: {Authorization: authorization},
    signal: AbortSignal.any([controller.signal, AbortSignal.timeout(24000)]),
  });
}

function titleFor(step: number) {
  return step === 14 ? 'WebGIS에서 보기' : step === 19 ? 'Reports 근거' : step === 20 ? 'RDTR 근거' : 'GeoLLM 근거';
}

export default function ThematicWorkbench({authorization, selectedId, onSelect, onNavigate, onDataset, compact = false, onMap, onOpenModel}: Props) {
  const [mode, setMode] = useState<'themes' | 'specialties'>('themes');
  const [activeCard, setActiveCard] = useState('');
  const [inventory, setInventory] = useState<{authorization: string; data: Workspace}>();
  const [item, setItem] = useState<{authorization: string; data: Result}>();
  const [display, setDisplay] = useState<{key: string; map: DisplayMap}>();
  const [error, setError] = useState('');
  const [mapError, setMapError] = useState('');
  const data = authorization && inventory?.authorization === authorization ? inventory.data : undefined;
  const result = authorization && item?.authorization === authorization && item.data.result_id === selectedId ? item.data : undefined;
  const map = display?.key === result?.result_id ? display?.map : undefined;
  const cards = data?.[mode] || [];
  const selected = cards.find(card => card.id === activeCard)
    ?? cards.find(card => card.results.some(row => row.result_id === selectedId)) ?? cards[0];

  useEffect(() => {
    if (!authorization || compact) return;
    const controller = new AbortController();
    request('/thematic-workbench', authorization, controller).then(async response => {
      if (!response.ok) throw new Error();
      const value: Workspace = await response.json();
      if (value.schema !== 'sdss-thematic-workspace/1' || value.region !== 'banten') throw new Error();
      if (!controller.signal.aborted) setInventory({authorization, data: value});
    }).catch(() => {if (!controller.signal.aborted) setError('기관 주제도 목록을 조회할 수 없습니다.');});
    return () => controller.abort();
  }, [authorization, compact]);

  useEffect(() => {
    setItem(undefined);
    if (!authorization || !/^thematic-result-[a-f0-9]{64}$/.test(selectedId)) return;
    const controller = new AbortController();
    request('/thematic-results/' + selectedId, authorization, controller).then(async response => {
      if (!response.ok) throw new Error();
      const value: Result = await response.json();
      if (value.schema !== 'sdss-thematic-result/1' || value.result_id !== selectedId) throw new Error();
      if (!controller.signal.aborted) setItem({authorization, data: value});
    }).catch(() => {if (!controller.signal.aborted) setError('등록 결과를 조회할 수 없습니다.');});
    return () => controller.abort();
  }, [authorization, selectedId]);

  useEffect(() => {
    setDisplay(undefined);
    setMapError('');
    if (!result || !authorization) return;
    const controller = new AbortController();
    const role = result.artifacts.preview ? 'preview' : 'geometry';
    let url = '';
    request('/thematic-results/' + result.result_id + '/artifacts/' + role, authorization, controller).then(async response => {
      if (!response.ok || response.headers.get('X-Content-SHA256') !== result.artifacts[role]?.sha256) throw new Error();
      if (role === 'geometry') {
        const feature: Feature<Geometry> = await response.json();
        if (feature.type !== 'Feature' || !feature.geometry) throw new Error();
        if (!controller.signal.aborted) setDisplay({key: result.result_id, map: {kind: 'line', feature}});
      } else {
        const blob = await response.blob();
        if (controller.signal.aborted) return;
        url = URL.createObjectURL(blob);
        setDisplay({key: result.result_id, map: {kind: 'image', url}});
      }
    }).catch(() => {if (!controller.signal.aborted) setMapError('등록 지도 자산을 불러올 수 없습니다.');});
    return () => {controller.abort(); if (url) URL.revokeObjectURL(url);};
  }, [authorization, result]);

  useEffect(() => {
    if (!onMap) return;
    onMap(result && map ? {title: result.title, map, bounds: result.layout.bounds, legend: result.layout.legend} : undefined);
    return () => onMap(undefined);
  }, [result, map, onMap]);

  function selectCard(card: Card) {
    setError('');
    setActiveCard(card.id);
    onSelect(card.results[0]?.result_id || '');
  }

  async function download() {
    if (!result || !authorization) return;
    try {
      const response = await request('/thematic-results/' + result.result_id + '/artifacts/report', authorization, new AbortController());
      if (!response.ok || response.headers.get('X-Content-SHA256') !== result.artifacts.report.sha256) throw new Error();
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = url;
      link.download = result.result_id + '.json';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    } catch {
      setError('검증 결과 파일을 내려받을 수 없습니다.');
    }
  }

  if (!authorization && compact) return null;
  return <section className="panel thematic-workbench" aria-label={compact ? '등록 주제도 근거' : '6대 주제도·특화모델'}>
    <h2>{compact ? '등록 주제도 근거' : '6대 주제도·특화모델'}</h2>
    {!authorization && <p>기관 카탈로그에 연결하면 비공개 검토 지도와 출처를 볼 수 있습니다. <button className="secondary" onClick={() => onNavigate(1)}>데이터 카탈로그</button></p>}
    {authorization && !compact && !data && !error && <p role="status">등록 주제도를 조회하고 있습니다.</p>}
    {!compact && data && <>
      <div className="button-row" aria-label="주제도 구분">
        {(['themes','specialties'] as const).map(value => <button key={value} type="button" className="secondary" aria-pressed={mode === value}
          onClick={() => {setMode(value); setActiveCard(''); setError(''); onSelect('');}}>
          {value === 'themes' ? '6대 주제' : '특화모델 10개'}</button>)}
        <span>반텐 · 등록 주제도 {data.registered}건</span>
      </div>
      <div className="thematic-cards" aria-label={mode === 'themes' ? '6대 주제 목록' : '특화모델 목록'}>
        {cards.map(card => <button className="secondary" key={card.id} aria-pressed={selected?.id === card.id} onClick={() => selectCard(card)}>
          <strong>{card.title}</strong><span>{card.results.length ? '검토 지도 ' + card.results.length + '건' : '등록 지도 대기'}</span>
        </button>)}
      </div>
      {selected && <div className="thematic-selection">
        <h3>{selected.title}</h3>
        {onOpenModel && <div className="button-row">{(selected.parent_models ?? [selected.id]).map(id => <button type="button"
          className="secondary" key={id} onClick={() => onOpenModel(id)}>{data.themes.find(theme => theme.id === id)?.title ?? id} 모델 검토</button>)}</div>}
        <p><strong>모델 운영 대기</strong> · {selected.missing.join(' · ')}</p>
        {selected.results.length > 0 && <label>등록 지도 <select value={selected.results.some(row => row.result_id === selectedId) ? selectedId : ''}
          onChange={event => {setError(''); onSelect(event.target.value);}}>
          <option value="">지도 선택</option>{selected.results.map(row => <option key={row.result_id} value={row.result_id}>{row.title}</option>)}
        </select></label>}
      </div>}
    </>}
    {error && <p role="alert">{error}</p>}
    {authorization && selectedId && !result && !error && <p role="status">검증 자산을 확인하고 있습니다.</p>}
    {result && <>
      <h3>{result.title}</h3>
      <p>기관 비공개 검토 · {result.provenance.period} {result.provenance.observed_at && ' · ' + result.provenance.observed_at.slice(0, 10)}{result.provenance.observed_end && result.provenance.observed_end !== result.provenance.observed_at && ' ~ ' + result.provenance.observed_end.slice(0, 10)}</p>
      <div className={onMap ? 'thematic-result thematic-result-inline' : 'thematic-result'}>
        {!onMap && <div className="thematic-map">
          {map && <WebGISMap overlays={map.kind === 'line' ? [{id: result.result_id, color: '#efaf35', feature: map.feature}] : []}
            primary={map.kind === 'image' ? {url: map.url, bounds: result.layout.bounds} : undefined} opacity={0.84} split={50}
            boundaries onIdentify={() => undefined} focusBounds={result.layout.bounds}/>}
          {!map && <p role={mapError ? 'alert' : 'status'}>{mapError || '등재된 지도 이미지를 불러오고 있습니다.'}</p>}
          <ul className="wg-legend" aria-label="주제도 범례">{result.layout.legend.map(row => <li key={row.label}>
            <i style={{background: row.color}}/>{row.label}</li>)}</ul>
        </div>}
        <div className="thematic-metrics">
          <table aria-label="등록 주제도 지표"><thead><tr><th>지표</th><th>값</th></tr></thead>
            <tbody>{result.metrics.map(row => <tr key={row.label}><th scope="row">{row.label}</th>
              <td>{units.format(row.value)} {row.unit}</td></tr>)}</tbody>
          </table>
          <p>{result.limitation}</p>
          <p>독립 정확도 미산정 · 기관 공개 승인 대기</p>
        </div>
      </div>
      <details className="thematic-details"><summary>출처·버전·계보</summary>
        <dl><dt>출처</dt><dd>{result.provenance.product}{result.provenance.source_url &&
          <> · <a href={result.provenance.source_url} target="_blank" rel="noreferrer">공급자 자료</a></>}</dd>
          <dt>자료 버전</dt><dd>{result.provenance.version}</dd><dt>처리 규격</dt><dd>{result.recipe}</dd>
          <dt>원천 격자</dt><dd>{result.native_grid.crs}{result.native_grid.pixel_size &&
            ' · ' + result.native_grid.pixel_size.map(v => v.toPrecision(4)).join(' × ') + ' ' + result.native_grid.pixel_unit}</dd>
          <dt>결과 ID</dt><dd><code>{result.result_id}</code></dd><dt>처리 ID</dt><dd><code>{result.job_id}</code></dd>
          <dt>One Map SHA-256</dt><dd><code>{result.provenance.boundary_sha256}</code></dd>
        </dl>
        <button className="secondary" onClick={() => onDataset(result.provenance.dataset_id)}>근거 Dataset</button>
      </details>
      <div className="button-row thematic-links">
        {compact ? <button className="secondary" onClick={() => onNavigate(12, result.result_id)}>툴박스에서 다른 주제도 보기</button>
          : [14,7,19,20].map(step => <button className="secondary" key={step}
            onClick={() => onNavigate(step, result.result_id)}>{titleFor(step)}</button>)}
        <button className="secondary" onClick={() => void download()}>검토 결과 JSON</button>
      </div>
    </>}
  </section>;
}
