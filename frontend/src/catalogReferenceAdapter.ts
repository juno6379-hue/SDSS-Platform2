import { diagnosticRecord, diagnosticText } from './inputDiagnosticsAdapter.ts';
export type CatalogDataset = {id:string;name:string;type:string;theme:string;provider:string;providerId:string;platform:string;producer:string;provinces:string[];from:string;to:string;access:string;format:string;quality:string;qualityCheckStatus:string;crs:string;version:string;sha256:string;license:string;registeredAt:string;publicationState:string;receiptId:string;sourceId:string;product:string;modelStatus:string;assetCount:number|string;featureCount:number|string;qaPolicy:string;clearCoverage:string;receiptSha256:string;gapEligible:number|'';gapGridM:number|'';qaValidFraction:number|null};
export type CatalogMetric = 'total'|'latest'|'public'|'restricted'|'providers'|'quality';
export const catalogMetadataFacets = [
  'sourceId', 'platform', 'producer', 'version', 'crs', 'license',
  'publicationState', 'modelStatus', 'qualityCheckStatus', 'qaPolicy',
] as const;
type CatalogMetadataFacet = typeof catalogMetadataFacets[number];
export const catalogCoverageThresholds = ['50', '80', '90', '95', '99', '100'] as const;
export type CatalogFilters = Record<CatalogMetadataFacet, string> & {
  text:string;provinces:string[];type:string;theme:string;provider:string;from:string;to:string;
  access:string;format:string;product:string;quality:string;minCoverage:string;receipt:string;
};
export const emptyCatalogFilters:CatalogFilters={
  text:'',provinces:[],type:'',theme:'',provider:'',from:'',to:'',access:'',format:'',product:'',quality:'',
  sourceId:'',platform:'',producer:'',version:'',crs:'',license:'',publicationState:'',modelStatus:'',
  qualityCheckStatus:'',qaPolicy:'',minCoverage:'',receipt:'',
};
export const catalogProductLabels:Record<string,string> = {
  'landsat-st':'Landsat ST','landsat-sr':'Landsat SR','sentinel-2-l2a':'Sentinel-2 L2A',
  'sentinel-1-grd':'Sentinel-1 GRD','sentinel-3-lst':'Sentinel-3 LST','sentinel-3-sst':'Sentinel-3 SST',
  'sentinel-3-olci':'Sentinel-3 OLCI LFR','sentinel-3-olci-water':'Sentinel-3 OLCI WFR','sentinel-3-frp':'Sentinel-3 FRP',
  'gee-sentinel-2-l2a':'Sentinel-2 L2A (Earth Engine)', 'gee-landsat-8-sr':'Landsat 8 SR (Earth Engine)',
  'gee-modis-lst':'Terra MODIS 지표온도 (MOD11A1)', 'gee-s5p-no2':'Sentinel-5P 대류권 NO₂',
  'gee-modis-burned-area':'MODIS 소실면적 (MCD64A1)',
};
const provinceNames:Record<string,string[]> = {
  banten:['반텐'], 'west java':['서자바','Jawa Barat'], 'east java':['동자바','Jawa Timur'],
  'south sulawesi':['남술라웨시','Sulawesi Selatan'], gorontalo:['고론탈로'],
  'southeast sulawesi':['남동술라웨시','Sulawesi Tenggara'],
};
function normalize(value:string) {return value.normalize('NFKC').toLowerCase().replace(/[‐‑‒–—]/gu,'-');}
function string(value:unknown):string {if(typeof value==='number')return String(value);if(typeof value!=='string'||!value.trim())return '';const text=diagnosticText(value);return text.startsWith('[비공개')?'':text;}
const accessClasses = new Set(['PUBLIC','PRIVATE','RESTRICTED','CONFIDENTIAL']);
const restrictedClasses = new Set(['PRIVATE','RESTRICTED','CONFIDENTIAL']);
const qualityStates:Record<string,string> = {
  PASS:'PASS', PASS_NATIVE_FILES:'PASS', VALIDATED:'PASS', WARNING:'WARNING',
  PASS_NUMERIC_DATUM_PENDING:'WARNING', FAIL:'FAIL', REJECTED:'FAIL',
  QA_COVERAGE_MEASURED:'MEASURED',
};
const count = (value:unknown) => typeof value==='number' && Number.isSafeInteger(value) && value>=0 ? value : '';
function registrationTime(value:unknown) {
  const candidate=string(value);
  return /^\d{4}-\d{2}-\d{2}T.+(?:Z|[+-]\d{2}:\d{2})$/i.test(candidate) && Number.isFinite(Date.parse(candidate))
    ? candidate : '';
}
export function projectCatalogDataset(value:unknown):CatalogDataset {
  const row=diagnosticRecord(value), metadata=diagnosticRecord(row.metadata), time=diagnosticRecord(row.time_range||metadata.time_range);
  const source=diagnosticRecord(row.source), qc=diagnosticRecord(row.qc), model=diagnosticRecord(row.model);
  const province=row.provinces||row.province||metadata.provinces||metadata.province;
  const access=string(row.access_class||metadata.access_class||row.access);
  const qualityCheckStatus=string(row.quality_check_status||qc.status||row.quality_status||metadata.quality_status);
  const fraction=row.qa_valid_fraction;
  const qaValidFraction=typeof fraction==='number'&&Number.isFinite(fraction)&&fraction>=0&&fraction<=1 ? fraction : null;
  return {
    id:string(row.id||row.dataset_id), name:string(row.name||row.title||metadata.title||row.dataset_id||row.id),
    type:string(row.data_type||metadata.data_type||row.kind), theme:string(row.theme||metadata.theme),
    provider:string(row.provider||metadata.provider||source.institution||source.provider),
    providerId:string(row.provider_institution_id||source.institution_id||metadata.provider_institution_id),
    platform:string(row.acquisition_platform), producer:string(row.data_producer),
    provinces:(Array.isArray(province)?province:province?[province]:[]).map(string).filter(Boolean),
    from:string(row.start_date||metadata.start_date||time.start||row.year), to:string(row.end_date||metadata.end_date||time.end||row.year),
    access:accessClasses.has(access)?access:'', format:string(row.file_format||row.format||metadata.file_format),
    quality:Object.hasOwn(qualityStates,qualityCheckStatus)?qualityStates[qualityCheckStatus]:'',
    qualityCheckStatus, crs:string(row.crs||metadata.crs),
    version:string(row.version||metadata.version), sha256:string(row.sha256), license:string(row.license||metadata.license),
    registeredAt:registrationTime(row.registered_at||metadata.registered_at),
    publicationState:string(row.publication_state), receiptId:string(row.receipt_id), sourceId:string(row.source_id||source.id),
    product:string(row.product_id),
    modelStatus:string(row.model_input_status||model.status), assetCount:count(row.asset_count), featureCount:count(row.feature_count),
    qaPolicy:string(row.qa_policy), receiptSha256:string(row.receipt_sha256),
    gapEligible:count(row.gap_eligible_pixels), gapGridM:count(row.gap_grid_m),
    qaValidFraction,
    clearCoverage:qaValidFraction===null?'':`${(qaValidFraction*100).toFixed(2)}%`,
  };
}

export function uniqueCatalogDatasets(values:unknown[]) {
  const byId=new Map<string,CatalogDataset>();
  for (const value of values) {
    const row=projectCatalogDataset(value);
    if (row.id && !byId.has(row.id)) byId.set(row.id,row);
  }
  return [...byId.values()];
}

export function catalogMetrics(rows:CatalogDataset[]) {
  const qualityCounts={PASS:0,WARNING:0,FAIL:0,MEASURED:0};
  const accessCounts={PUBLIC:0,PRIVATE:0,RESTRICTED:0,CONFIDENTIAL:0};
  const providers=new Set<string>();
  let latestRegisteredAt='', unknownAccessCount=0;
  for (const row of rows) {
    if (Object.hasOwn(qualityCounts,row.quality)) qualityCounts[row.quality as keyof typeof qualityCounts]++;
    if (accessClasses.has(row.access)) accessCounts[row.access as keyof typeof accessCounts]++;
    else unknownAccessCount++;
    if (row.providerId) providers.add(row.providerId);
    if (row.registeredAt && (!latestRegisteredAt || Date.parse(row.registeredAt)>Date.parse(latestRegisteredAt))) {
      latestRegisteredAt=row.registeredAt;
    }
  }
  return {
    total:rows.length, latestRegisteredAt, publicCount:accessCounts.PUBLIC,
    restrictedCount:accessCounts.PRIVATE+accessCounts.RESTRICTED+accessCounts.CONFIDENTIAL, providerCount:providers.size,
    checkedCount:qualityCounts.PASS+qualityCounts.WARNING+qualityCounts.FAIL+qualityCounts.MEASURED,
    qualityCounts, accessCounts, unknownAccessCount,
  };
}

export function filterCatalogMetric(rows:CatalogDataset[], metric:CatalogMetric) {
  switch(metric) {
    case 'latest': {
      const latest=catalogMetrics(rows).latestRegisteredAt;
      return latest ? rows.filter(row=>Date.parse(row.registeredAt)===Date.parse(latest)) : [];
    }
    case 'public': return rows.filter(row=>row.access==='PUBLIC');
    case 'restricted': return rows.filter(row=>restrictedClasses.has(row.access));
    case 'providers': return rows.filter(row=>row.providerId);
    case 'quality': return rows.filter(row=>['PASS','WARNING','FAIL','MEASURED'].includes(row.quality));
    case 'total': return rows;
  }
}
export function catalogYearError(from:string,to:string) {
  if ([from,to].some(value=>value&&(!/^\d{4}$/.test(value)||Number(value)<1900||Number(value)>2200))) {
    return '연도는 1900~2200 사이의 네 자리로 입력하세요.';
  }
  return from&&to&&from>to?'시작 연도는 종료 연도보다 늦을 수 없습니다.':'';
}

export function filterCatalog(rows:CatalogDataset[],filters:CatalogFilters) {
  if (catalogYearError(filters.from,filters.to)) return [];
  const terms=normalize(filters.text).trim().split(/\s+/u).filter(Boolean);
  const provinces=new Set(filters.provinces.map(normalize));
  return rows.filter(row=>{
    if (provinces.size&&!row.provinces.some(place=>provinces.has(normalize(place)))) return false;
    for (const key of ['type','theme','access','format','product','quality',...catalogMetadataFacets] as const) {
      if (filters[key]&&row[key]!==filters[key]) return false;
    }
    if (filters.provider&&row.providerId!==filters.provider&&row.provider!==filters.provider) return false;
    const hasReceipt=/^[a-f0-9]{64}$/.test(row.receiptId);
    if ((filters.receipt==='present'&&!hasReceipt)||(filters.receipt==='missing'&&hasReceipt)) return false;
    if (filters.minCoverage&&(row.qaValidFraction===null||row.qaValidFraction<Number(filters.minCoverage)/100)) return false;
    const from=/^\d{4}/.test(row.from)?row.from.slice(0,4):'';
    const end=row.to||row.from;
    const to=/^\d{4}/.test(end)?end.slice(0,4):'';
    if (filters.from&&(!to||to<filters.from) || filters.to&&(!from||from>filters.to)) return false;
    if (!terms.length) return true;
    const aliases=row.provinces.flatMap(place=>provinceNames[normalize(place)]??[]);
    const searchable=normalize([row.name,row.id,row.provider,row.providerId,row.sourceId,row.product,
      catalogProductLabels[row.product],row.type,row.theme,row.format,row.from,row.to,row.sha256,row.receiptId,row.receiptSha256,
      ...catalogMetadataFacets.map(key=>row[key]),...row.provinces,...aliases]
      .filter(Boolean).join(' '));
    const words=new Set(searchable.split(/[^\p{L}\p{N}]+/u));
    return terms.every(term=>/^[a-z]{1,2}$/.test(term)?words.has(term):searchable.includes(term));
  });
}
// CSV 수식 삽입을 막고 쉼표·따옴표·줄바꿈을 표준 quoting으로 보존한다.
export function catalogCsv(rows:CatalogDataset[]) {const columns:[keyof CatalogDataset,string][]=[['id','Dataset ID'],['name','데이터명'],['type','데이터 유형'],['theme','주제'],['provider','제공기관'],['provinces','대상 주'],['from','시작 기간'],['to','종료 기간'],['access','접근 분류'],['format','파일 형식'],['quality','품질'],['version','버전'],['sha256','SHA-256']];const escape=(value:unknown)=>{let text=Array.isArray(value)?value.join(' · '):String(value??'');if(/^(?:\s*[=+@-]|[\t\r])/.test(text))text="'"+text;return '"'+text.replaceAll('"','""')+'"';};return '\uFEFF'+[columns.map(([,label])=>escape(label)).join(','),...rows.map(row=>columns.map(([key])=>escape(row[key]||'미확인')).join(','))].join('\r\n');}
