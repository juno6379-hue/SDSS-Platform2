import {useEffect, useState} from 'react';
import './banten-coverage-audit.css';

const root = '/api/v1/datahub/gee/banten/sentinel-2';
const years = [2022, 2021, 2025] as const;
type Year = typeof years[number];
type Stage = 'before' | 'after';
type Counts = {
  valid_cells: number; physical_cells: number; gap_cells: number;
  qa_gap_cells: number; no_physical_cells: number;
};
type Audit = {
  year: Year; before: Counts; after: Counts; aoi_cells: number; target_clear_cells: number;
  boundary_sha256: string; grid: {crs: string; meters: number};
  result_id: string; job_id: string; baseline_dataset_id: string;
  new_clear_cells: number; shortfall_cells: number; coverage_status: string;
  publication_state: string; artifacts: Record<string, {sha256: string; bytes: number}>;
};
type SameScene = {
  identity: {product_id: string; stac_item: string; observed_at: string};
  inside_cells: number; joint_clear_cells: number; joint_scl_exact_cells: number;
  reflectance_100m: Record<string, {rmse: number; bias_gee_minus_stac: number}>;
  result_id: string;
};
type State = {status: 'loading' | 'missing' | 'error'} | {status: 'ready'; audit: Audit};
const cells = new Intl.NumberFormat('ko-KR');

function headers(authorization: string) {
  return {Authorization: authorization};
}

function artifactPath(audit: Audit, artifact: string) {
  return root + '/audits/' + encodeURIComponent(audit.result_id) + '/artifacts/' + artifact;
}

export default function BantenCoverageAudit({authorization, initialYear = 2022, expectedResultId}: {authorization: string; initialYear?: Year; expectedResultId?: string}) {
  const [year, selectYear] = useState<Year>(initialYear);
  const [stage, selectStage] = useState<Stage>('before');
  const [state, setState] = useState<State>({status: 'loading'});
  const [map, setMap] = useState('');
  const [mapError, setMapError] = useState(false);
  const [downloadError, setDownloadError] = useState(false);
  const [sameScene, setSameScene] = useState<SameScene>();
  const audit = state.status === 'ready' && state.audit.year === year ? state.audit : undefined;

  useEffect(() => {
    const controller = new AbortController();
    setSameScene(undefined);
    fetch(root + '/same-scene', {headers: headers(authorization), signal: controller.signal, cache: 'no-store'})
      .then(async response => {
        if (!response.ok) return;
        const value: SameScene = await response.json();
        if (!controller.signal.aborted) setSameScene(value);
      }).catch(() => {});
    return () => controller.abort();
  }, [authorization]);

  useEffect(() => {
    const controller = new AbortController();
    setState({status: 'loading'});
    fetch(root + '/coverage/' + year, {headers: headers(authorization), signal: controller.signal, cache: 'no-store'})
      .then(async response => {
        if (response.status === 404) {setState({status: 'missing'}); return;}
        if (!response.ok) throw new Error();
        const value: Audit = await response.json();
        if (value.year !== year || value.grid.meters !== 100
            || (expectedResultId && value.result_id !== expectedResultId)
            || !/^gee-gap-result-[a-f0-9]{64}$/.test(value.result_id)) throw new Error();
        if (!controller.signal.aborted) setState({status: 'ready', audit: value});
      }).catch(() => {if (!controller.signal.aborted) setState({status: 'error'});});
    return () => controller.abort();
  }, [year, authorization, expectedResultId]);

  useEffect(() => {
    const controller = new AbortController();
    let objectUrl = '';
    setMap('');
    setMapError(false);
    if (!audit) return;
    fetch(artifactPath(audit, stage), {headers: headers(authorization), signal: controller.signal, cache: 'no-store'})
      .then(async response => {
        if (!response.ok || response.headers.get('x-content-sha256') !== audit.artifacts[stage].sha256) throw new Error();
        const image = await response.blob();
        if (controller.signal.aborted) return;
        objectUrl = URL.createObjectURL(image);
        setMap(objectUrl);
      }).catch(() => {if (!controller.signal.aborted) setMapError(true);});
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [audit, stage, authorization]);

  async function download() {
    if (!audit) return;
    setDownloadError(false);
    try {
      const response = await fetch(artifactPath(audit, 'coverage-transitions'),
        {headers: headers(authorization), cache: 'no-store', signal: AbortSignal.timeout(20000)});
      if (!response.ok || response.headers.get('x-content-sha256') !== audit.artifacts['coverage-transitions'].sha256) {
        throw new Error();
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = url;
      link.download = 'banten-sentinel2-' + year + '-coverage-100m.tif';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 3000);
    } catch {
      setDownloadError(true);
    }
  }

  return <section className="banten-coverage-audit" aria-label="반텐 Sentinel-2 전역 공백 검증">
    <div className="bca-heading">
      <h3>반텐 Sentinel-2 전역 공백 검증</h3>
      {expectedResultId ? <span>{year}년</span> : <label>검증 연도 <select value={year} onChange={event => {
        selectYear(Number(event.target.value) as Year); selectStage('before'); setDownloadError(false);
      }}>{years.map(item => <option key={item}>{item}</option>)}</select></label>}
    </div>
    {!audit && <p role="status">{state.status === 'missing' ? '이 연도에 등록된 100m 검증 결과가 없습니다.'
      : state.status === 'error' ? '기관 권한과 검증 저장소 연결을 확인하세요.' : '등록된 검증 결과를 확인하고 있습니다.'}</p>}
    {audit && <>
      <p>One Map 반텐 전역 · {audit.grid.crs} · {audit.grid.meters}m 격자 · 전체 {cells.format(audit.aoi_cells)}셀</p>
      <div className="bca-content">
        <div className="bca-map-panel">
          <div className="bca-map-control" role="group" aria-label="공백 지도 비교">
            {(['before', 'after'] as const).map(value => <button key={value} type="button"
              aria-pressed={stage === value} onClick={() => selectStage(value)}>
              {value === 'before' ? '보완 전 지도' : '보완 후 지도'}
            </button>)}
          </div>
          <div className="bca-map">
            {map ? <img src={map} alt={year + '년 반텐 공백 ' + (stage === 'before' ? '보완 전' : '보완 후')}/>
              : <p role="status">{mapError ? '검증 지도를 불러올 수 없습니다.' : '검증 지도 조회 중'}</p>}
          </div>
          <ul className="bca-legend" aria-label="공백 지도 범례">
            <li><i className="bca-clear"/>유효 관측</li>
            {stage === 'after' && <li><i className="bca-new"/>추가 유효 관측</li>}
            <li><i className="bca-qa"/>관측됨 · QA 미통과</li>
            <li><i className="bca-absent"/>미관측</li>
          </ul>
        </div>
        <div className="bca-readout">
          <table aria-label={year + '년 공백 전후 수치'}>
            <thead><tr><th scope="col">검증 항목</th><th scope="col">보완 전</th><th scope="col">보완 후</th></tr></thead>
            <tbody>
              <tr><th scope="row">유효 피복률</th>{(['before', 'after'] as const).map(key =>
                <td key={key}>{(audit[key].valid_cells / audit.aoi_cells * 100).toFixed(2)}%</td>)}</tr>
              {([
                ['유효 관측 (셀)', 'valid_cells'], ['물리 피복 (셀)', 'physical_cells'],
                ['유효 관측 공백 (ha)', 'gap_cells'], ['관측됨 · QA 미통과 (ha)', 'qa_gap_cells'],
                ['미관측 (ha)', 'no_physical_cells'],
              ] as const).map(([label, key]) => <tr key={key}><th scope="row">{label}</th>
                <td>{cells.format(audit.before[key])}</td><td>{cells.format(audit.after[key])}</td></tr>)}
            </tbody>
          </table>
          <p><strong>새로 확보 {cells.format(audit.new_clear_cells)}셀</strong> · 유효 피복률 80%까지 {cells.format(audit.shortfall_cells)}셀</p>
          <p>{audit.coverage_status === 'BASELINE_REVERIFIED_NO_ADDITIONAL_INPUT'
            ? '추가 적격 영상 확보 대기 · 기존 유효 피복 재검증'
            : audit.coverage_status === 'GAP_REDUCED_TARGET_UNMET'
              ? '일부 공백 보완 · 전역 유효 피복 목표 미달' : '유효 피복 목표 충족'}</p>
          <button type="button" onClick={() => void download()}>100m 검증 GeoTIFF 다운로드</button>
          {downloadError && <p role="status">검증 GeoTIFF를 다운로드할 수 없습니다.</p>}
        </div>
      </div>
      <details>
        <summary>경계·자료 버전 및 등록 근거</summary>
        <dl><dt>One Map 경계 SHA-256</dt><dd><code>{audit.boundary_sha256}</code></dd>
          <dt>기준 Dataset ID</dt><dd><code>{audit.baseline_dataset_id}</code></dd>
          <dt>처리 Job ID</dt><dd><code>{audit.job_id}</code></dd>
          <dt>검토 Result ID</dt><dd><code>{audit.result_id}</code></dd>
          <dt>등록 상태</dt><dd>기관 비공개 · 검토 대기</dd>
        </dl>
      </details>
    </>}
    {sameScene && <details className="bca-same-scene">
      <summary>2022 Sentinel-2 동일 장면 GEE·STAC 표본 검증</summary>
      <p>{sameScene.identity.observed_at.slice(0,10)} 관측 · 100m 4×4셀 · 공통 유효 {sameScene.joint_clear_cells}
        /{sameScene.inside_cells}셀 · SCL 일치 {sameScene.joint_scl_exact_cells}/{sameScene.inside_cells}셀</p>
      <table aria-label="동일 장면 분광 반사도 비교"><thead><tr><th>밴드</th><th>편향</th><th>RMSE</th></tr></thead>
        <tbody>{Object.entries(sameScene.reflectance_100m).map(([key, value]) =>
          <tr key={key}><th scope="row">{key}</th><td>{value.bias_gee_minus_stac.toFixed(6)}</td>
            <td>{value.rmse.toFixed(6)}</td></tr>)}</tbody>
      </table>
      <p>장면 <code>{sameScene.identity.product_id}</code> · STAC <code>{sameScene.identity.stac_item}</code></p>
      <p>검토 Result ID <code>{sameScene.result_id}</code></p>
    </details>}
  </section>;
}
