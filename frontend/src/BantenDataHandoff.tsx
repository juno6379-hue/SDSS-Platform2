import type {CatalogRegistry} from './catalogRegistry';
import {catalogProductLabels} from './catalogReferenceAdapter';
import type {CatalogDataset} from './catalogReferenceAdapter';
import './banten-data-handoff.css';
import GeeProcessorReview from './GeeProcessorReview';

export function bantenCollectorDataset(row: CatalogDataset) {
  return row.providerId === 'google-earth-engine' && row.product.startsWith('gee-')
    && row.provinces.includes('Banten') && row.access === 'PRIVATE'
    && /^[a-f0-9]{64}$/.test(row.receiptId) && row.id === 'datahub-' + row.receiptId;
}

const destinations = [
  [1, '카탈로그 상세'], [12, 'GeoAI 입력 검토'], [6, 'MLOps 입력 게이트'],
  [14, 'WebGIS'], [7, 'GeoLLM'], [19, 'Reports & RDTR'],
] as const;

type Props = {
  registry: CatalogRegistry; active: number; selectedId: string;
  onSelect: (id: string) => void; onOpen: (step: number, id: string) => void;
};

export default function BantenDataHandoff({registry, active, selectedId, onSelect, onOpen}: Props) {
  const showChooser = [0, 12, 13, 3, 6, 17, 18].includes(active);
  const authorized = registry.scope === 'organization' && registry.registered;
  const rows = authorized ? registry.rows.filter(bantenCollectorDataset)
    .sort((a, b) => b.registeredAt.localeCompare(a.registeredAt) || a.name.localeCompare(b.name)) : [];
  const selected = rows.find(row => row.id === selectedId);
  if (!showChooser && !selected) return null;
  const gaps = rows.filter(row => row.gapEligible !== '');
  const qualityPassed = rows.filter(row => row.quality === 'PASS').length;
  const isGap = Boolean(selected && selected.gapEligible !== '' && selected.gapGridM !== '');
  const stepGroup = [12, 13, 24].includes(active) ? 12 : [3, 6, 17, 18].includes(active) ? 6 : active === 20 ? 19 : active;
  return <section className="banten-handoff" aria-label="반텐 수집 데이터 연계">
    <h2>반텐 수집 데이터 연계</h2>
    {!authorized ? <div className="bh-unavailable">
      <p role="status">{registry.status === 'loading' ? '기관 등록부 조회 중'
        : registry.status === 'error' ? '기관 등록부 조회 실패' : '기관 카탈로그 연결 후 비공개 자료를 조회할 수 있습니다.'}</p>
      <button type="button" onClick={() => onOpen(1, '')}>기관 카탈로그 열기</button>
    </div> : <>
      {showChooser && <div className="bh-summary">
        <p>비공개 등록 <strong>{rows.length}건</strong> · 기술 QC 통과 <strong>{qualityPassed}건</strong> · 광학 공백 보완 <strong>{gaps.length}건</strong></p>
        <label>반텐 등록 데이터 선택 <select value={selected?.id || ''} onChange={e => onSelect(e.target.value)} disabled={!rows.length}>
          <option value="">자료 선택</option>
          {rows.map(row => <option key={row.id} value={row.id}>{row.name} · {row.from || row.id.slice(-8)}</option>)}
        </select></label>
      </div>}
      {selected && <>
        <h3>{selected.name}</h3>
        <dl className="bh-evidence">
          <div><dt>Dataset ID</dt><dd><code>{selected.id}</code></dd></div>
          <div><dt>원천 제품</dt><dd>{catalogProductLabels[selected.product] ?? selected.product}</dd></div>
          <div><dt>관측일</dt><dd>{selected.from ? (selected.to && selected.to !== selected.from ? selected.from + ' ~ ' + selected.to : selected.from) : '미확인'}</dd></div>
          <div><dt>공급자 버전</dt><dd>{selected.version || '미확인'}</dd></div>
          <div><dt>품질검사</dt><dd>{selected.quality === 'PASS' ? '기술 QC 통과' : selected.quality || '미확인'}</dd></div>
          <div><dt>분석 입력</dt><dd>{isGap ? `합성 보완 입력 · ${Number(selected.gapEligible).toLocaleString()}셀 · ${selected.gapGridM}m 검증 격자`
            : selected.modelStatus === 'GEE_PRIVATE_NATIVE_SAMPLE_ONLY' ? '원천 표본 · 제품별 분석 검증 대기' : '입력 적격성 확인 대기'}</dd></div>
          <div><dt>등록 해시</dt><dd><code>{selected.sha256 || '미확인'}</code></dd></div>
          <div><dt>학습·운영 게이트</dt><dd>학습과 운영 배포 승인 대기</dd></div>
        </dl>
        <p className="bh-gate">{isGap ? '연차 합성에 반영한 뒤 동년 라벨과 학습·검증 분할을 확인해야 합니다.' : '제품별 분석 입력과 과학 검증 근거를 먼저 확인해야 합니다.'} 운영 배포에는 독립 검증과 사람 승인이 필요합니다.</p>
        {isGap && <GeeProcessorReview key={selected.id} datasetId={selected.id} readAuthorization={registry.authorization}/>}
        <div className="bh-actions">{destinations.filter(([step]) => step !== stepGroup).map(([step, label]) =>
          <button type="button" key={step} onClick={() => onOpen(step, selected.id)}>{label}</button>)}</div>
      </>}
    </>}
  </section>;
}
