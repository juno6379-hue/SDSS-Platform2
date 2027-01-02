import {useEffect, useMemo, useRef, useState} from 'react';
import {InstitutionSources} from './InstitutionOperations';
import {DashboardSidebar, ReferenceMap, ReferencePanel, DashboardIcon} from './DashboardReference';
import {firstGroupProvinces} from './provinces';
import {catalogCoverageThresholds, catalogCsv, catalogMetadataFacets, catalogMetrics, catalogProductLabels, catalogYearError, emptyCatalogFilters, filterCatalog, filterCatalogMetric} from './catalogReferenceAdapter';
import type {CatalogFilters, CatalogMetric} from './catalogReferenceAdapter';
import type {CatalogRegistry} from './catalogRegistry';
import type {Dispatch, SetStateAction} from 'react';
import {COMMON_RESULT_STEP, GEE_WORKSPACE_STEP} from './catalogNavigation';
import {catalogInsights, readCatalogSession, saveCatalogSession} from './catalogNavigation';
import CatalogDrawer from './CatalogDrawer';
import AuthenticatedDatasetLineage from './AuthenticatedDatasetLineage';
import DatasetLineageDiagnostics from './DatasetLineageDiagnostics';
import DataHubCollectionPanel from './DataHubCollectionPanel';
import {bantenCollectorDataset} from './BantenDataHandoff';
import './data-catalog-reference.css';

const labels: Record<string, string> = {
  PUBLIC: '공개', RESTRICTED: '제한 접근', CONFIDENTIAL: '기밀자료', PRIVATE: '기관 비공개',
  VALIDATED: '검증됨', REJECTED: '반려', DRAFT: '검토 전', PASS: '기술 QC 통과',
  PASS_NATIVE_FILES: '원본 파일 QC 통과', WARNING: '기술 QC 경고', FAIL: '기술 QC 실패', MEASURED: 'QA 피복 측정',
  PENDING_REVIEW: '공개 검토 대기', NOT_APPROVED: '미승인', BLOCKED: '차단',
  QA_COVERAGE_MEASURED: 'QA 피복 측정', GAP_COMPOSITE_INPUT_READY: '공백 보완 합성 입력 적격',
};
const detailLabels: Record<string, string> = {
  id: '데이터 ID', name: '데이터명', type: '데이터 유형', theme: '주제 분야', provider: '제공기관',
  platform: '수집 플랫폼', producer: '원천 제작기관', providerId: '제공기관 ID', provinces: '대상 주', from: '시작 시점 / 연도', to: '종료 시점 / 연도',
  access: '접근 분류', format: '파일 형식', quality: '품질 상태', crs: '좌표계 (CRS)', version: '버전',
  sha256: 'SHA-256', license: '라이선스', registeredAt: '등록 시각', publicationState: '공개 승인 상태',
  receiptId: '등록 영수증 ID', sourceId: '수집원 ID', modelStatus: '모델 입력 상태',
  product: '제품 ID',
  qualityCheckStatus: '원본 품질 상태', assetCount: '파일 수', featureCount: '객체 수',
  qaPolicy: 'QA 규칙', clearCoverage: 'QA 유효 피복', receiptSha256: '영수증 SHA-256',
  gapEligible: '공백 보완 적격 셀', gapGridM: '공백 검증 격자 (m)',
};
const colors = ['#087bff', '#3299f0', '#23b59f', '#ffad53', '#ff4a65', '#ffc659', '#b5bec9'];
const pageSize = 15;
const metricNames = {
  total: '등록 데이터셋', latest: '최근 등록 기록', public: '공개 분류', restricted: '제한자료',
  providers: '제공기관 기록', quality: '품질 검증 기록',
} as const;
type CatalogProps = {
  coverageAudit?: import('react').ReactNode;
  datasetId: string;
  onDataset: (id: string) => void;
  registry: CatalogRegistry;
  privateCatalog: {
    privateDraft: CatalogFilters;
    setPrivateDraft: Dispatch<SetStateAction<CatalogFilters>>;
    privateFilters: CatalogFilters;
    setPrivateFilters: Dispatch<SetStateAction<CatalogFilters>>;
    privateSelected: string[];
    setPrivateSelected: Dispatch<SetStateAction<string[]>>;
    privateDatasetId: string;
    setPrivateDatasetId: (id: string) => void;
  };
  loading: boolean;
  onNavigate: (step: number) => void;
  onRefresh: () => void;
  onOpenInsight: (step: number, datasetId?: string) => void;
  onCollectorDataset: (step: number, datasetId: string) => void;
};

function known(value: unknown) {
  if (value === undefined || value === null || value === '') return '미확인';
  return labels[String(value)] ?? String(value);
}

export default function DataCatalogReference({registry, privateCatalog, loading, onNavigate, onOpenInsight, onRefresh, datasetId, onDataset, onCollectorDataset, coverageAudit}: CatalogProps) {
  const {rows, error} = registry;
  const organization = registry.scope === 'organization';
  const unknown = !registry.registered;
  const refreshing = organization ? registry.status === 'loading' : loading;
  const refresh = () => organization ? registry.refresh() : onRefresh();
  const [legacyDraft, setLegacyDraft] = useState<CatalogFilters>(() => readCatalogSession().draft);
  const [legacyFilters, setLegacyFilters] = useState<CatalogFilters>(() => readCatalogSession().filters);
  const [legacySelected, setLegacySelected] = useState<string[]>(() => readCatalogSession().selected);
  const {privateDraft, setPrivateDraft, privateFilters, setPrivateFilters, privateSelected, setPrivateSelected,
    privateDatasetId, setPrivateDatasetId} = privateCatalog;
  const draft = organization ? privateDraft : legacyDraft;
  const filters = organization ? privateFilters : legacyFilters;
  const selected = organization ? privateSelected : legacySelected;
  const setDraft = organization ? setPrivateDraft : setLegacyDraft;
  const setFilters = organization ? setPrivateFilters : setLegacyFilters;
  const setSelected = organization ? setPrivateSelected : setLegacySelected;
  const activeDatasetId = organization ? privateDatasetId : datasetId;
  const selectDataset = organization ? setPrivateDatasetId : onDataset;
  const [metric, setMetric] = useState<CatalogMetric>();
  const [drawer, setDrawer] = useState<'institutions' | 'collection'>();
  const [receiptPlan, setReceiptPlan] = useState('');
  const [token, setToken] = useState('');
  const [help, setHelp] = useState(false);
  const [columns, setColumns] = useState(false);
  const [showFormat, setShowFormat] = useState(false);
  const [sort, setSort] = useState<'registry' | 'title' | 'registered'>('registry');
  const [page, setPage] = useState(1);
  const listHeading = useRef<HTMLHeadingElement>(null);
  const detail = rows.find(row => row.id === activeDatasetId);
  const metrics = useMemo(() => catalogMetrics(rows), [rows]);
  const filtered = useMemo(() => filterCatalog(metric ? filterCatalogMetric(rows, metric) : rows, filters), [rows, filters, metric]);
  const ordered = useMemo(() => {
    if (sort === 'registry') return filtered;
    if (sort === 'title') return [...filtered].sort((a, b) => a.name.localeCompare(b.name));
    return [...filtered].sort((a, b) => (Date.parse(b.registeredAt) || 0) - (Date.parse(a.registeredAt) || 0));
  }, [filtered, sort]);
  const pages = Math.max(1, Math.ceil(ordered.length / pageSize));
  const currentPage = Math.min(page, pages);
  const pageRows = ordered.slice((currentPage - 1) * pageSize, currentPage * pageSize);
  const providerNames = [...new Set(rows.map(row => row.providerId).filter(Boolean))];
  const providerRows = providerNames.slice(0, 6).map(id => {
    const matching = rows.filter(row => row.providerId === id);
    return {id, name: matching[0]?.provider || id, count: matching.length};
  });
  const maxProvider = Math.max(1, ...providerRows.map(row => row.count));
  const themes = [...new Set(rows.map(row => row.theme || '미분류'))].map(name => ({
    name, count: rows.filter(row => (row.theme || '미분류') === name).length,
  }));
  let share = 0;
  const gradient = themes.map((theme, index) => {
    const start = share;
    share += theme.count / rows.length * 100;
    return `${colors[index % colors.length]} ${start}% ${share}%`;
  }).join(',');
  const metadata = [
    ['기본 식별기록', rows.filter(row => row.name && row.id).length],
    ['좌표계 기록', rows.filter(row => row.crs).length],
    ['시계열 기록', rows.filter(row => row.from || row.to).length],
    ['제공기관 기록', rows.filter(row => row.providerId).length],
    ['품질 검증 기록', metrics.checkedCount],
    ['접근 분류 기록', rows.filter(row => row.access).length],
  ] as const;

  useEffect(() => {
    saveCatalogSession({draft: legacyDraft, filters: legacyFilters, selected: legacySelected});
  }, [legacyDraft, legacyFilters, legacySelected]);
  useEffect(() => {
    if (!unknown) setSelected(current => {
      const valid = current.filter(id => rows.some(row => row.id === id));
      return valid.length === current.length ? current : valid;
    });
  }, [unknown, rows, setSelected]);
  useEffect(() => {
    setMetric(undefined);
    setPage(1);
  }, [organization]);

  function update<K extends keyof CatalogFilters>(key: K, value: CatalogFilters[K]) {
    setDraft(current => ({...current, [key]: value}));
  }
  function applyFacet<K extends keyof CatalogFilters>(key: K, value: CatalogFilters[K]) {
    update(key, value);
    setFilters(current => ({...current, [key]: value}));
    setMetric(undefined);
    setSelected([]);
    setPage(1);
  }
  function toggleProvince(name: string) {
    applyFacet('provinces', draft.provinces.includes(name)
      ? draft.provinces.filter(province => province !== name) : [...draft.provinces, name]);
  }
  function clearFilters() {
    setDraft({...emptyCatalogFilters});
    setFilters({...emptyCatalogFilters});
    setSelected([]);
    setMetric(undefined);
    setPage(1);
  }
  function drillDown(key: CatalogMetric) {
    clearFilters();
    setMetric(key);
    listHeading.current?.focus();
  }
  function closeDrawer() {
    setDrawer(undefined);
    setToken('');
    setReceiptPlan('');
  }
  function openCollection(plan = '') {
    setReceiptPlan(plan);
    setDrawer('collection');
    if (detail) selectDataset('');
  }
  function csv() {
    const chosen = selected.length ? ordered.filter(row => selected.includes(row.id)) : ordered;
    const url = URL.createObjectURL(new Blob([catalogCsv(chosen)], {type: 'text/csv;charset=utf-8'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'sdss-dataset-catalog.csv';
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  const option = (key: 'type' | 'theme' | 'provider' | 'access' | 'format' | 'product' | 'quality' | typeof catalogMetadataFacets[number], title: string, english: string) => {
    const values = new Map<string, string>();
    for (const row of rows) {
      const id = key === 'provider' ? row.providerId || row.provider : row[key];
      if (!id) continue;
      const label = key === 'product' || key === 'sourceId' ? catalogProductLabels[id] ?? known(id) : known(row[key] || id);
      values.set(id, label);
    }
    const current = draft[key];
    if (current && !values.has(current)) values.set(current, known(current));
    return <label>{title} <small>({english})</small><select value={current} onChange={event => applyFacet(key, event.target.value)}>
      <option value="">전체</option>
      {[...values].sort(([, left], [, right]) => left.localeCompare(right, 'ko')).map(([id, label]) =>
        <option key={id} value={id}>{label}</option>)}
    </select></label>;
  };
  const advancedCount = ([...catalogMetadataFacets, 'minCoverage', 'receipt'] as const).filter(key => filters[key]).length;
  const yearError = catalogYearError(draft.from, draft.to);
  const selectedProvince = filters.provinces.length === 1 ? firstGroupProvinces.find(row => row.name === filters.provinces[0])?.id ?? '' : '';
  const number = (value: number) => unknown ? '—' : value.toLocaleString('ko-KR');
  const latestDate = !unknown && metrics.latestRegisteredAt
    ? new Intl.DateTimeFormat('sv-SE', {timeZone: 'Asia/Seoul', dateStyle: 'short'}).format(new Date(metrics.latestRegisteredAt))
    : '—';
  const kpis: {key: CatalogMetric; english: string; value: string; icon: string; note: string}[] = [
    {key: 'total', english: 'Total Datasets', value: number(metrics.total), icon: 'data', note: '등록 Dataset ID 기준'},
    {key: 'latest', english: 'Registered At', value: latestDate, icon: 'calendar', note: '등록 시각 · KST'},
    {key: 'public', english: 'Open Access', value: number(metrics.publicCount), icon: 'globe', note: `접근 분류 미확인 ${number(metrics.unknownAccessCount)}건`},
    {key: 'restricted', english: 'Restricted', value: number(metrics.restrictedCount), icon: 'lock', note: '제한 · 기밀 · 기관 비공개'},
    {key: 'providers', english: 'Providers', value: number(metrics.providerCount), icon: 'link', note: '제공기관 ID 기준'},
    {key: 'quality', english: 'Quality Checked', value: number(metrics.checkedCount), icon: 'shield', note: `기술 QC · QA 측정 ${number(metrics.qualityCounts.MEASURED)}건`},
  ];

  return <div className="dashboard-reference data-catalog-reference">
    <DashboardSidebar active={1} onNavigate={onNavigate}/>
    <main className="db-main">
      <header className="db-header">
        <div><h1>SDSS Data Catalog | <span>Indonesia First Group Data Hub</span></h1><p>1차 Group 6개 주 대상 데이터 카탈로그 및 품질 현황</p></div>
        <div className="dc-header-actions">
          <button aria-haspopup="dialog" onClick={() => setDrawer('institutions')}><DashboardIcon name="network" size={18}/>기관 연계 상태</button>
          <button onClick={() => onNavigate(GEE_WORKSPACE_STEP)}><DashboardIcon name="data" size={18}/>GEE 수집·처리</button>
          <button aria-haspopup="dialog" onClick={() => openCollection()}><DashboardIcon name="data" size={18}/>신규 수집</button>
          <button onClick={refresh} disabled={refreshing}><DashboardIcon name="globe" size={18}/>갱신</button>
          <button aria-expanded={help} onClick={() => setHelp(value => !value)}><DashboardIcon name="book" size={18}/>도움말</button>
          <button onClick={() => onNavigate(10)}><DashboardIcon name="bell" size={18}/>알림</button>
        </div>
      </header>
      <section aria-label="카탈로그 핵심 지표">
        <p className="dc-registry-scope">전체 조회 가능 자료 · {organization ? '인증된 기관 카탈로그' : '기존 카탈로그 및 공개 조회'}
          {refreshing ? ' · 조회 중' : error ? ' · 조회 실패' : unknown ? ' · 등록 현황 미확인' : ''}</p>
        <div className="db-kpi-row">{kpis.map(({key, english, value, icon, note}, index) =>
          <button className={`db-kpi db-kpi-${index}`} type="button" key={key} data-kpi={key} aria-pressed={metric === key} disabled={unknown} onClick={() => drillDown(key)}>
            <span className="db-kpi-icon"><DashboardIcon name={icon} size={35}/></span>
            <div><h3>{metricNames[key]}<small>{english}</small></h3><strong className={key === 'latest' ? 'dc-date-value' : ''} title={key === 'latest' && !unknown ? metrics.latestRegisteredAt : undefined}>{value}</strong><p>{note}</p></div>
            <DashboardIcon className="db-kpi-tail" name="bars" size={26}/>
          </button>)}</div>
      </section>
      {coverageAudit && <details className="panel"><summary>반텐 Sentinel-2 100m 품질 감사</summary>{coverageAudit}</details>}
      {activeDatasetId && !detail && <p className="dc-help">{unknown ? '상세 자료 조회 대기 · 현재 메타데이터 미확인' : '선택한 자료가 현재 Registry에 없습니다.'}<button onClick={() => selectDataset('')}>상세 선택 해제</button></p>}
      {help && <div className="dc-help">세부 검색에서 좌표계, 버전, 검수 상태 등 등록 메타데이터로 좁힐 수 있습니다. 검색창은 Dataset ID와 수집 영수증 ID도 찾습니다.<button onClick={() => onNavigate(25)}>기존 위성 검색·다운로드 도구 →</button></div>}

      <div className="dc-top-grid">
        <ReferencePanel title="대상 지역 (Indonesia First Group 6개 주)" icon="location">
          <div className="dc-map-wrap"><ReferenceMap selected={selectedProvince} onReset={()=>applyFacet('provinces',[])}
            onSelect={id => { const province = firstGroupProvinces.find(row => row.id === id); if (province) toggleProvince(province.name); }}/>
          </div>
        </ReferencePanel>
        <ReferencePanel title="카탈로그 검색 및 필터" icon="search" action="필터 초기화" onClick={clearFilters}>
          <form onSubmit={event => {
            event.preventDefault();
            if (yearError) return;
            setFilters({...draft}); setSelected([]); setMetric(undefined); setPage(1);
          }}>
            <div className="dc-search"><DashboardIcon name="search" size={18}/><input aria-label="데이터명·제공기관 검색" value={draft.text} onChange={event => update('text', event.target.value)} placeholder="데이터명, 제품, 기관, Dataset ID 또는 영수증 ID"/><button disabled={Boolean(yearError)}>검색</button></div>
            <p className="dc-province-label">지역 선택 <small>(Province)</small></p>
            <div className="dc-province-chips">{firstGroupProvinces.map(province => <button type="button" key={province.id} className={draft.provinces.includes(province.name) ? 'active' : ''} aria-pressed={draft.provinces.includes(province.name)} onClick={() => toggleProvince(province.name)}>{province.name}</button>)}</div>
            <div className="dc-filter-three">{option('type', '데이터 유형', 'Data Type')}{option('theme', '주제 분야', 'Theme')}{option('provider', '제공기관', 'Provider')}</div>
            <div className="dc-filter-two">{option('product', '제품', 'Product')}{option('quality', '품질 상태', 'Quality')}</div>
            <div className="dc-filter-two">
              <div><label htmlFor="catalog-period-start">시간 범위 <small>(Time Period)</small></label><div className="dc-time-filter">
                <input id="catalog-period-start" aria-label="시작 연도" type="number" min="1900" max="2200" value={draft.from} onChange={event => update('from', event.target.value)} placeholder="시작 연도"/>
                <span>~</span><input aria-label="종료 연도" type="number" min="1900" max="2200" value={draft.to} onChange={event => update('to', event.target.value)} placeholder="종료 연도"/>
              </div></div>
              <label>공간 범위 <small>(Spatial Extent)</small><select value={draft.provinces.length > 1 ? '_multiple' : draft.provinces[0] ?? ''} onChange={event => applyFacet('provinces', event.target.value ? [event.target.value] : [])}><option value="">전체 (First Group 6개 주)</option>{draft.provinces.length > 1 && <option value="_multiple" disabled>{draft.provinces.length}개 지역 선택</option>}{firstGroupProvinces.map(province => <option key={province.id}>{province.name}</option>)}</select></label>
              {option('access', '공개 수준', 'Access Level')}{option('format', '파일 형식', 'File Format')}
            </div>
            {yearError && <p className="dc-error" role="alert">{yearError}</p>}
            <details className="dc-advanced-filters">
              <summary>세부 검색 항목{advancedCount > 0 && <span> · 적용 {advancedCount}개</span>}</summary>
              <fieldset>
                <legend>출처와 자료 규격</legend>
                <div className="dc-filter-two">
                  {option('sourceId', '수집원', 'Source')}{option('platform', '수집 플랫폼', 'Platform')}
                  {option('producer', '원천 제작기관', 'Producer')}{option('version', '데이터 버전', 'Version')}
                  {option('crs', '좌표계', 'CRS')}{option('license', '라이선스', 'License')}
                </div>
              </fieldset>
              <fieldset>
                <legend>검수와 활용 상태</legend>
                <div className="dc-filter-two">
                  {option('publicationState', '공개 승인 상태', 'Publication')}
                  {option('modelStatus', '모델 입력 상태', 'Model Input')}
                  {option('qualityCheckStatus', '원본 QC 상태', 'Source QC')}
                  {option('qaPolicy', 'QA 규칙', 'QA Policy')}
                  <label>최소 QA 유효 피복률<select value={draft.minCoverage} onChange={event => applyFacet('minCoverage', event.target.value)}>
                    <option value="">전체</option>
                    {catalogCoverageThresholds.map(value => <option key={value} value={value}>{value}% 이상</option>)}
                  </select></label>
                  <label>수집 영수증<select value={draft.receipt} onChange={event => applyFacet('receipt', event.target.value)}>
                    <option value="">전체</option><option value="present">영수증 ID 있음</option>
                    <option value="missing">영수증 ID 미등록</option>
                  </select></label>
                </div>
              </fieldset>
            </details>
          </form>
        </ReferencePanel>
      </div>

      <section className="db-panel dc-dataset-panel" aria-labelledby="catalog-datasets-heading">
        <div className="db-panel-heading">
          <h2 id="catalog-datasets-heading" ref={listHeading} tabIndex={-1}><DashboardIcon name="matrix" size={23}/>데이터셋 목록 <small aria-live="polite">(검색 {unknown ? '—' : filtered.length} / 총 {number(metrics.total)}개 · 선택 {selected.length})</small></h2>
          <div><button onClick={() => setColumns(value => !value)} aria-expanded={columns}><DashboardIcon name="settings" size={14}/>표시 항목 설정</button><button onClick={csv} disabled={unknown || !filtered.length}><DashboardIcon name="report" size={14}/>목록 다운로드 (CSV)</button></div>
        </div>
        {columns && <label className="dc-columns"><input type="checkbox" checked={showFormat} onChange={event => setShowFormat(event.target.checked)}/>파일 형식 열 표시</label>}
        {metric && <p className="dc-metric-filter"><span>{metricNames[metric]} · {filtered.length}개 데이터셋
          {metric === 'providers' && ` · ${metrics.providerCount}개 제공기관`}
          {metric === 'restricted' && ` · 기관 비공개 ${metrics.accessCounts.PRIVATE} · 제한 ${metrics.accessCounts.RESTRICTED} · 기밀 ${metrics.accessCounts.CONFIDENTIAL}`}
          {metric === 'quality' && ` · 통과 ${metrics.qualityCounts.PASS} · 경고 ${metrics.qualityCounts.WARNING} · 실패 ${metrics.qualityCounts.FAIL} · 피복 측정 ${metrics.qualityCounts.MEASURED}`}</span><button type="button" onClick={clearFilters}>집계 필터 해제</button></p>}
        <div className="dc-table-scroll" role="region" aria-label="데이터셋 표" tabIndex={0}><table>
          <thead><tr><th><input type="checkbox" aria-label="검색 결과 전체 선택" checked={filtered.length > 0 && filtered.every(row => selected.includes(row.id))} onChange={event => setSelected(event.target.checked ? filtered.map(row => row.id) : [])}/></th>
            {['데이터명 (Dataset Name)', '주제 (Theme)', '유형 (Type)', '대상 주 (Province)', '기간 / 연도 (Time Period)', '제공기관 (Provider)', '품질상태 (Quality)', '접근방식 (Access)', ...(showFormat ? ['형식 (Format)'] : []), '상세보기'].map(name => <th key={name} scope="col">{name}</th>)}
          </tr></thead>
          <tbody>{pageRows.map(row => <tr key={row.id} className={selected.includes(row.id) ? 'selected' : ''}>
            <td><input type="checkbox" aria-label={`${row.name} 선택`} checked={selected.includes(row.id)} onChange={event => setSelected(current => event.target.checked ? [...current, row.id] : current.filter(id => id !== row.id))}/></td>
            <td><button className="dc-row-name" onClick={() => selectDataset(row.id)}><DashboardIcon name="layers" size={16}/>{row.name}</button></td>
            <td>{known(row.theme)}</td><td>{known(row.type)}</td><td>{row.provinces.length ? row.provinces.map(province => <span key={province} className="dc-region-tag">{province}</span>) : '미확인'}</td>
            <td>{row.from || row.to ? `${row.from || '미확인'} – ${row.to || '미확인'}` : '미확인'}</td><td>{known(row.provider)}</td>
            <td><span className={`dc-quality-pill ${['VALIDATED', 'PASS', 'PASS_NATIVE_FILES'].includes(row.quality) ? 'validated' : ''}`}>{known(row.quality)}</span></td>
            <td>{known(row.access)}</td>{showFormat && <td>{known(row.format)}</td>}
            <td><button className="dc-detail-button" onClick={() => selectDataset(row.id)} aria-label={`${row.name} 상세보기`}>›</button></td>
          </tr>)}</tbody>
        </table>
        {!filtered.length && <p className="dc-table-empty" role={error ? 'alert' : undefined}>{refreshing ? '등록 자료 조회 중'
          : error ? `등록부 조회 실패 · ${organization ? error : '기존 데이터셋 API에 연결할 수 없습니다.'}`
          : unknown ? '등록 현황 미확인' : '조건에 맞는 실제 등록 데이터셋이 없습니다.'}</p>}
        </div>
        <div className="dc-pagination">
          <label>정렬 <select value={sort} onChange={event => {setSort(event.target.value as typeof sort); setPage(1);}}><option value="registry">등록부 순서</option><option value="registered">최근 등록순</option><option value="title">데이터명순</option></select></label>
          {ordered.length > 0 && <nav aria-label="데이터셋 목록 페이지"><button type="button" disabled={currentPage <= 1} onClick={() => setPage(currentPage - 1)}>이전</button><span aria-live="polite">{currentPage} / {pages} 페이지</span><button type="button" disabled={currentPage >= pages} onClick={() => setPage(currentPage + 1)}>다음</button></nav>}
        </div>
      </section>

      <details className="dc-statistics">
        <summary>데이터 분포 및 품질 통계</summary>
        <div className="dc-middle-grid">
          <ReferencePanel title={`주제별 데이터 분포 (${number(metrics.total)}개 데이터셋)`} icon="donut" action="등록 메타데이터" onClick={() => onOpenInsight(28)}>
            <div className="db-dataset-body"><div className="db-donut" style={{background: rows.length ? `conic-gradient(${gradient})` : '#e8edf3'}}><div><strong>{number(metrics.total)}</strong><span>데이터셋<br/>(Datasets)</span></div></div>
              <div className="db-dataset-legend">{themes.length ? themes.map((theme, index) => <div key={theme.name}><i style={{background: colors[index % colors.length]}}/><span>{theme.name}</span><b>{theme.count} <small>({Math.round(theme.count / rows.length * 100)}%)</small></b></div>) : <p className="dc-empty-small">{unknown ? '분포 조회 미확인' : '등록된 데이터 없음'}</p>}</div></div>
          </ReferencePanel>
          <ReferencePanel title={providerNames.length > 6 ? '제공기관별 현황 (6개 기관)' : '제공기관별 현황 (데이터셋 수)'} icon="target" action="등록 메타데이터" onClick={() => onOpenInsight(28)}>
            <div className="dc-provider-chart"><div className="dc-provider-axis"><span>{providerRows.length ? maxProvider : '—'}</span><span>{providerRows.length ? Math.round(maxProvider / 2) : '—'}</span><span>{providerRows.length ? '0' : '—'}</span></div><div className="dc-provider-bars">{providerRows.length ? providerRows.map((provider, index) => <div key={provider.id}><b>{provider.count}</b><i style={{height: `${provider.count / maxProvider * 82}px`, background: colors[index % colors.length]}}/><span>{provider.name}</span></div>) : <p>제공기관 {unknown ? '조회 미확인' : '미확인'}</p>}</div></div>
          </ReferencePanel>
          <ReferencePanel title="데이터 품질 현황" icon="clipboard" onClick={() => onNavigate(10)}>
            <div className="dc-quality-list">{metadata.map(([title, value]) => <div key={title}><span>{title}</span><i className="dc-quality-track"><b style={{width: `${rows.length ? value / rows.length * 100 : 0}%`, background: colors[0]}}/></i><strong>{number(value)}건</strong></div>)}</div>
            <p className="dc-quality-breakdown">QC 완료 결과 {Object.entries(metrics.qualityCounts).map(([status, count]) => `${known(status)} ${number(count)}건`).join(' · ') || '미확인'}</p>
          </ReferencePanel>
        </div>
      </details>

      <div className="dc-bottom-grid">
        <section className="db-panel"><div className="db-panel-heading"><h2><DashboardIcon name="bulb" size={19}/>카탈로그 활용 인사이트</h2></div><div className="dc-tips">{catalogInsights.map(item => <button key={item.step} onClick={() => onOpenInsight(item.step)}><DashboardIcon name={item.icon} size={22}/><span><strong>{item.title}</strong></span><b>›</b></button>)}</div></section>
        <section className="db-panel"><div className="db-panel-heading"><h2><DashboardIcon name="network" size={19}/>데이터 활용 워크플로우</h2></div><div className="dc-flow">{([['data', 'Data Catalog', '메타데이터 확인', 1], ['cube', 'GeoAI Toolbox', '모델 선택·준비도', 12], ['settings', 'Model Workspace', '입력·실행 gate', 29], ['report', 'Results / Reports', '검증 결과·근거', COMMON_RESULT_STEP]] as const).map(([icon, title, description, step], index) => <button key={title} onClick={() => onNavigate(step)}><DashboardIcon name={icon} size={23}/><span><strong>{title}</strong><small>{description}</small></span>{index < 3 && <b>→</b>}</button>)}</div></section>
      </div>

      {drawer === 'institutions' && <CatalogDrawer title="기관 연계 상태" onClose={closeDrawer}>
        <form className="dc-institution-connect" onSubmit={event => {event.preventDefault(); registry.connect(token.trim()); setToken('');}}>
          <label>기관 저장소 조회 토큰<input type="password" autoComplete="off" value={token} onChange={event => setToken(event.target.value)}/></label>
          <div><button type="submit" disabled={!token.trim() || refreshing}>기관 카탈로그 연결</button>
            {organization && <button type="button" onClick={registry.disconnect}>기관 카탈로그 연결 해제</button>}</div>
          {organization && <p role="status">{refreshing ? '기관 카탈로그 조회 중' : error || '기관 카탈로그 연결됨'}</p>}
        </form>
        <InstitutionSources catalogDetail/>
      </CatalogDrawer>}
      {drawer === 'collection' && <CatalogDrawer title="수집 관리" onClose={closeDrawer}><DataHubCollectionPanel initialPlanId={receiptPlan} onRegistered={refresh} readAuthorization={registry.authorization}/></CatalogDrawer>}
      {!drawer && detail && <CatalogDrawer title="등록 데이터 상세" onClose={() => selectDataset('')} presentation="detail">
        <div className="dc-detail-dialog"><h3>{detail.name}</h3><dl>{Object.entries(detail).filter(([key, value]) => key !== 'qaValidFraction' && (value !== '' || !['gapEligible','gapGridM','platform','producer'].includes(key))).map(([key, value]) => <div key={key}><dt>{detailLabels[key] || key}</dt><dd>{Array.isArray(value) ? value.join(' · ') || '미확인' : key === 'registeredAt' && value && Number.isFinite(Date.parse(String(value))) ? new Date(String(value)).toLocaleString('ko-KR', {timeZone: 'Asia/Seoul', hour12: false}) + ' KST' : known(value)}</dd></div>)}</dl>
          {organization ? <AuthenticatedDatasetLineage key={detail.id} readLineage={registry.readLineage} datasetId={detail.id}/>
            : <DatasetLineageDiagnostics key={`${detail.id}:${detail.version}:${detail.sha256}`}/>}
          <p>Registry의 읽기 전용 메타데이터입니다.</p>
          {/^[a-f0-9]{64}$/.test(detail.receiptId) && <button onClick={() => openCollection(detail.receiptId)}>수집 영수증 열기</button>}
          {organization && bantenCollectorDataset(detail) && <>
            <button type="button" onClick={() => onCollectorDataset(12,detail.id)}>GeoAI 입력 검토</button>
            <button type="button" onClick={() => onCollectorDataset(6,detail.id)}>MLOps 입력 게이트</button>
          </>}
          <button onClick={() => onOpenInsight(28,detail.id)}>이 데이터 메타데이터·품질 검토 →</button>
          <button onClick={() => onOpenInsight(30,detail.id)}>이 데이터 WebGIS 공간범위 검토 →</button>
        </div>
      </CatalogDrawer>}
    </main>
  </div>;
}
