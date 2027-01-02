import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { Icon } from './Icon';
import { API_BASE } from './api';
import { firstGroupProvinces } from './provinces';
import { diagnosticRecord } from './inputDiagnosticsAdapter';
import DashboardMap, {regionKo} from './DashboardMap';
import {DashboardCandidates, DashboardJobs, DashboardResults, useDashboardPortfolio} from './DashboardPortfolio';
import {blockerLabels,dataCategories,datasetCategory,jobCounts,latestObservation,latestOptical,requiredRows} from './dashboardOverview';
import type {OpticalOverview} from './dashboardOverview';
import type {CatalogRegistry} from './catalogRegistry';
import {COMMON_RESULT_STEP, parseRoute} from './catalogNavigation';
import {readProvinceLandCover,readProvinceOptical} from './lclucExplorerData';
import './dashboard-reference.css';
type Row=Record<string,unknown>;
type ProvincePreview = { year: string; url: string; resolution: number };
const menu:[number,string,string][]=[[0,'대시보드','home'],[1,'데이터 카탈로그','data'],[12,'GeoAI 툴박스','cube'],[14,'WebGIS 분석','map'],[7,'GeoLLM Assistant','chat'],[6,'Model & MLOps','settings'],[19,'Reports & RDTR','report']];
const models=[['lcluc','LCLUC','Land Cover / Land Use Change','globe'],['climate','Climate Downscaling','기후 상세화','cloud'],['carbon','Net Carbon Footprint','탄소 순배출량','leaf'],['biodiversity','Biodiversity Mapping','생물다양성 지도','two-leaves'],['coastal','Sea Level Rise & Land Subsidence','해수면 상승 및 지반침하','waves'],['flood','Flood & Drought','홍수 및 가뭄','drop']];
const palette=['#006cce','#229cf0','#28ba99','#4bbce6','#ff9038','#ffc567','#b7c0ca'];
// 대시보드 참조의 채움·이중 색조 아이콘은 이 화면 안에서만 적용한다.
function DashboardIcon({name,size=24,className=''}:{name:string;size?:number;className?:string}) {
 let shape:ReactNode;
 switch(name){
 case 'home':shape=<><path fill="currentColor" d="m1.5 10 10.5-9 10.5 9-2 2-2-1.5V23h-5v-8h-3v8h-5V10.5L3.5 12Z"/><path stroke="white" strokeWidth="1.2" fill="none" d="m7 8 5-4 5 4" opacity=".65"/></>;break;
 case 'data':shape=<><ellipse fill="currentColor" cx="12" cy="4.5" rx="8.5" ry="3.5"/><path fill="currentColor" d="M3.5 5.7v4.6c0 4.7 17 4.7 17 0V5.7c-3.2 3.5-13.8 3.5-17 0Zm0 6.2v4.4c0 4.6 17 4.6 17 0v-4.4c-3.2 3.4-13.8 3.4-17 0Zm0 6v2c0 4.3 17 4.3 17 0v-2c-3.2 3.4-13.8 3.4-17 0Z"/></>;break;
 case 'cloud':shape=<><path fill="currentColor" d="M5.6 21C-1 20-1 11.5 5 10.2 6.2 1.5 18 1.4 20 10c6.8 1.5 5 11-1.6 11Z"/><path fill="white" opacity=".12" d="M5 10.5C7 4 16.5 3 19 10c-5-2.5-9-1.5-14 .5Z"/></>;break;
 case 'play':shape=<path fill="currentColor" d="M5 2.5a1.5 1.5 0 0 1 2.3-1.2L23 10.8a1.4 1.4 0 0 1 0 2.4L7.3 22.7A1.5 1.5 0 0 1 5 21.5Z"/>;break;
 case 'location':shape=<path fill="currentColor" fillRule="evenodd" d="M12 1a9 9 0 0 1 9 9c0 6-9 14-9 14S3 16 3 10a9 9 0 0 1 9-9Zm0 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z"/>;break;
 case 'warning':shape=<><path fill="currentColor" d="M9.5 2.4a3 3 0 0 1 5 0l9 17A2.5 2.5 0 0 1 21.3 23H2.7a2.5 2.5 0 0 1-2.2-3.6Z"/><path stroke="white" strokeWidth="2.3" strokeLinecap="round" d="M12 8v7m0 4v.1"/></>;break;
 case 'leaf':shape=<><path fill="currentColor" d="M3 23C-1 8 7 1 23 1c1 16-7 25-19 19L18 6 3 23Z"/><path fill="white" opacity=".2" d="M5 18C4 8 9 4 19 3Z"/></>;break;
 case 'two-leaves':shape=<><path fill="currentColor" d="M12 22C3 24-1 14 2 8c8 0 13 5 9 11L4 11l8 11ZM12 18C10 7 15 1 24 0c1 10-2 18-10 19l6-13-8 12Z"/></>;break;
 case 'waves':shape=<><path fill="currentColor" d="M0 6c5-8 10-7 15-2 3 2 6 1 9-2v5c-4 4-8 3-11 0C8 2 4 4 0 9Zm0 8c5-8 10-7 15-2 3 2 6 1 9-2v5c-4 4-8 3-11 0-5-5-9-3-13 2Zm0 8c5-8 10-7 15-2 3 2 6 1 9-2v5c-4 3-8 2-11-1-5-5-9-3-13 2Z"/></>;break;
 case 'drop':shape=<><path fill="currentColor" d="M12 0C8 6 3 11 3 16a9 9 0 0 0 18 0C21 11 16 6 12 0Z"/><path stroke="white" opacity=".65" fill="none" strokeWidth="1.4" strokeLinecap="round" d="M7 14c-2 5 3 8 6 6"/></>;break;
 case 'calendar':shape=<><rect x="2" y="4" width="20" height="19" rx="3" fill="currentColor"/><path d="M7 1v6m10-6v6M4 9h16" stroke="white" strokeWidth="1.7" strokeLinecap="round"/><path d="M7 12h2v2H7Zm4 0h2v2h-2Zm4 0h2v2h-2ZM7 17h2v2H7Zm4 0h2v2h-2Zm4 0h2v2h-2Z" fill="white"/></>;break;
 case 'lock':shape=<><path d="M6 10V7a6 6 0 0 1 12 0v3" fill="none" stroke="currentColor" strokeWidth="3"/><rect x="2" y="9" width="20" height="15" rx="3" fill="currentColor"/><path d="M12 14v5" stroke="white" strokeWidth="2.2" strokeLinecap="round"/></>;break;
 case 'link':shape=<><path d="m9 8 4-4a5 5 0 0 1 7 7l-4 4m-1 1-4 4a5 5 0 0 1-7-7l4-4m0 7 8-8" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round"/></>;break;
 case 'shield':shape=<><path d="M12 1 23 5v7c0 7-11 12-11 12S1 19 1 12V5Z" fill="currentColor"/><path d="m7 12 4 4 7-8" stroke="white" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" fill="none"/></>;break;
 case 'book':shape=<><path d="M2 4c4-2 7-1 10 1 3-2 6-3 10-1v16c-4-2-7-1-10 1-3-2-6-3-10-1Zm10 1v16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round"/></>;break;
 case 'globe':shape=<><circle cx="12" cy="12" r="11" fill="#007dd1"/><path fill="#34aa65" d="m2 7 4-3 4 1 1 4-3 2-2-1-3 2ZM12 2l7 3-2 4-4-1-3-3ZM13 11l7 1 1 4-5 6-3-2-1-5-3-2Z"/><circle cx="12" cy="12" r="10.5" fill="none" stroke="#006f98" strokeWidth="1"/></>;break;
 default:return <Icon name={name} size={size} className={className}/>;
 }
 return <svg width={size} height={size} viewBox="0 0 24 24" className={`sdss-icon db-filled-icon ${className}`} aria-hidden="true" focusable="false">{shape}</svg>;
}
type SourceState = {status:'loading'|'ready'|'error';value?:Row;observedAt?:number};
type SourceKey = 'health'|'storage'|'collection'|'jobs'|'models'|'results';
const endpoints: Record<SourceKey,string> = {
  health:'/health', storage:'/storage/status', collection:'/collection-progress', jobs:'/jobs?limit=100',
  models:'/mlops/lifecycle?evidence_kind=real&limit=100', results:'/common-results?limit=100',
};
const sourceLabels: Record<SourceKey,string> = {
  health:'로컬 API',storage:'기관 저장소',collection:'수집 검증',jobs:'기관 작업',models:'모델 이력',results:'공통 결과',
};
const initialSources = () => Object.fromEntries(Object.keys(endpoints).map(key=>[key,{status:'loading'}])) as Record<SourceKey,SourceState>;

function count(value:unknown) {
  return typeof value==='number'&&Number.isFinite(value)?value.toLocaleString('ko-KR',{maximumFractionDigits:2}):'—';
}
function kstStamp(value:number|undefined) {
  if (value===undefined) return '조회 시각 미확인';
  return new Date(value).toLocaleString('ko-KR',{timeZone:'Asia/Seoul',month:'2-digit',day:'2-digit',hour:'2-digit',
    minute:'2-digit',hour12:false})+' KST';
}
function Panel({title,icon,onClick,children,action='상세보기'}:{title:string;icon:string;onClick?:()=>void;children:ReactNode;action?:string}) {
  return <section className="db-panel"><div className="db-panel-heading"><h2><DashboardIcon name={icon} size={23}/>{title}</h2>
    {onClick&&<button type="button" onClick={onClick}>{action} →</button>}</div>{children}</section>;
}
export function DashboardSidebar({onNavigate,active=0}:{onNavigate:(step:number)=>void;active?:number}) {
  return <aside className="db-sidebar"><button type="button" className="db-brand" onClick={()=>onNavigate(0)}><span className="db-brand-globe"/>
    <strong>Indonesia<br/>Climate Action<br/>GeoAI Platform</strong></button><nav aria-label="전체 플랫폼 메뉴">
    {menu.map(([id,label,icon])=><button type="button" key={id} className={id===active?'active':''}
      aria-current={id===active?'page':undefined} onClick={()=>onNavigate(id)}><DashboardIcon name={icon} size={25}/><span>{label}</span></button>)}</nav>
    <div className="db-coast-photo" aria-hidden="true"/><div className="db-side-motto"><DashboardIcon name="leaf" size={29}/>
      <span>Data for<br/>A Resilient Indonesia</span></div></aside>;
}

async function overviewSource(key:SourceKey,signal:AbortSignal,authorization?:string) {
  const response=await fetch(API_BASE+endpoints[key],{signal:AbortSignal.any([signal,AbortSignal.timeout(20000)]),
    cache:'no-store',headers:authorization?{Authorization:authorization}:undefined});
  if (!response.ok) throw new Error('조회 실패');
  const data=diagnosticRecord(await response.json());
  if (key==='collection') requiredRows(data,'datasets');
  else if (key==='jobs') requiredRows(data,'jobs');
  else if (key==='models') requiredRows(data,'candidates');
  else if (key==='results') requiredRows(data,'results');
  else if (typeof data.status!=='string') throw new Error('상태 미확인');
  return data;
}

function CollectionRows({state}:{state:SourceState}) {
  if (state.status!=='ready') return <p role="status">{state.status==='loading'?'수집 검증 조회 중':'수집 검증 조회 실패'}</p>;
  return <div className="db-verified-rows" data-collection-source="local-evidence">
    {requiredRows(state.value,'datasets').map(row=>{
      const measure=diagnosticRecord(row.measure);
      return <div key={String(row.id)}><span><b>{String(row.label)}</b><small>
        {row.status==='VERIFIED_REAL'?'검증 기록':row.status==='BLOCKED'?'차단·미확인':String(row.status??'미확인')}</small></span>
        <span>{measure.verified!=null?count(measure.verified)+' '+String(measure.unit??''):'미확인'}
          {measure.expected!=null&&' / '+count(measure.expected)}</span>
        {typeof row.evidence_error==='string'&&<small>{row.evidence_error==='EVIDENCE_REVIEW_STALE_OR_FUTURE'?'검증 기준일 경과':row.evidence_error}</small>}
      </div>;
    })}
  </div>;
}

export function DashboardCollectionEvidence() {
  const [state,setState]=useState<SourceState>({status:'loading'});
  const [revision,setRevision]=useState(0);
  useEffect(()=>{
    const controller=new AbortController();
    setState({status:'loading'});
    void overviewSource('collection',controller.signal).then(value=>{
      if(!controller.signal.aborted)setState({status:'ready',value,observedAt:Date.now()});
    },()=>{if(!controller.signal.aborted)setState({status:'error'});});
    return ()=>controller.abort();
  },[revision]);
  return <section className="panel" aria-label="6개 주 수집 검증"><div className="section-title"><h2>1차 6개 주 수집 검증</h2>
    <button type="button" onClick={()=>setRevision(v=>v+1)} disabled={state.status==='loading'}>검증 기록 새로 조회</button></div>
    <CollectionRows state={state}/></section>;
}

type DashboardProps = {collectorHandoff?:ReactNode;registry:CatalogRegistry;onNavigate:(step:number)=>void;
  onOpenModel:(id:string)=>void;onOpenProvince:(id:string)=>void;onOpenDataset:(id:string)=>void;onOpenThematic:(id:string)=>void};
type OpticalState = {state:'ready'|'unavailable'|'error';value?:OpticalOverview};

async function dashboardOptical(region:string, signal:AbortSignal):Promise<OpticalOverview | undefined> {
  if (region !== 'banten') return readProvinceOptical(region,signal);
  const annual = await readProvinceLandCover(region,signal);
  return annual.optical && Object.keys(annual.optical).length ? {sensors:annual.optical} : undefined;
}

export default function DashboardReference({registry,onNavigate,onOpenModel,onOpenProvince,onOpenDataset,onOpenThematic,collectorHandoff}:DashboardProps) {
  const [revision,setRevision]=useState(0);
  const [sources,setSources]=useState(initialSources);
  const [savedModel,setModelSource]=useState<(SourceState&{authorization:string;revision:number})>();
  const [optical,setOptical]=useState<Record<string,OpticalState>>({});
  const [selected,setSelected]=useState('');
  const [preview,setPreview]=useState<ProvincePreview>();
  const [credential,setCredential]=useState('');
  const [showCatalogLogin,setShowCatalogLogin]=useState(false);
  const [candidateSelection,setCandidateSelection]=useState<{authorization:string;id:string}>();
  const authorization=registry.scope==='organization'&&registry.registered?registry.authorization():'';
  const portfolio=useDashboardPortfolio(authorization,revision);
  const portfolioData=portfolio?.data;
  const selectedCandidate=candidateSelection?.authorization===authorization?candidateSelection.id:'';
  const selectCandidate=(id:string)=>setCandidateSelection({authorization,id});

  useEffect(()=>{
    const controller=new AbortController();
    setSources(initialSources());
    setOptical({});
    for (const key of Object.keys(endpoints) as SourceKey[]) {
      if (key==='models') continue;
      void overviewSource(key,controller.signal).then(value=>{
        if(!controller.signal.aborted)setSources(rows=>({...rows,[key]:{status:'ready',value,observedAt:Date.now()}}));
      },()=>{if(!controller.signal.aborted)setSources(rows=>({...rows,[key]:{status:'error'}}));});
    }
    for (const {id} of firstGroupProvinces) void dashboardOptical(id,AbortSignal.any([controller.signal,AbortSignal.timeout(20000)])).then(
      value=>{if(!controller.signal.aborted)setOptical(rows=>({...rows,[id]:value?{state:'ready',value}:{state:'unavailable'}}));},
      ()=>{if(!controller.signal.aborted)setOptical(rows=>({...rows,[id]:{state:'error'}}));},
    );
    return ()=>controller.abort();
  },[revision]);
  useEffect(()=>{
    if(!authorization)return;
    const controller=new AbortController();
    void overviewSource('models',controller.signal,authorization).then(value=>{
      if(!controller.signal.aborted)setModelSource({authorization,revision,status:'ready',value,observedAt:Date.now()});
    },()=>{if(!controller.signal.aborted)setModelSource({authorization,revision,status:'error'});});
    return ()=>controller.abort();
  },[authorization,revision]);
  useEffect(()=>{
    const controller=new AbortController();
    const id=selected||'banten';
    setPreview(undefined);
    void readProvinceLandCover(id,controller.signal).then(value=>{
      const prefix=id==='banten'?'/api/lcluc/banten-province-display':'/api/lcluc/province-display/'+id;
      const data=diagnosticRecord(value);
      const years=Object.entries(diagnosticRecord(data.years))
        .filter(([year,url])=>/^\d{4}$/.test(year)&&url===prefix+'/'+year);
      const latest=years.sort(([left],[right])=>right.localeCompare(left))[0];
      if(latest&&typeof data.data_resolution_m==='number'&&data.data_resolution_m>0&&!controller.signal.aborted) {
        setPreview({year:latest[0],url:String(latest[1]),resolution:data.data_resolution_m});
      }
    }).catch(()=>{ /* 수집 및 결과 API 조회 상태는 독립적이다. */ });
    return ()=>controller.abort();
  },[selected,revision]);

  const model=savedModel?.authorization===authorization&&savedModel?.revision===revision?savedModel:undefined;
  const statuses=Object.entries(sources).filter(([key])=>key!=='models').map(([,source])=>source);
  const loading=statuses.some(source=>source.status==='loading')||Boolean(authorization&&!model);
  const stamps=statuses.flatMap(source=>source.observedAt===undefined?[]:[source.observedAt]);
  const lastUpdated=stamps.length?Math.max(...stamps):undefined;
  const checkedApi=sources.health.value?.status==='VERIFIED_REAL'&&sources.health.value.scope==='LOCAL_API_PROCESS_ONLY';
  const storageLabel=sources.storage.status==='error'?'저장소 조회 실패':
    sources.storage.value?.status==='CONFIGURED_PROBE_REQUIRED'?'저장소 설정 확인 · 연결 시험 필요':
    sources.storage.value?.status==='BLOCKED'?'저장소 구성 대기':'저장소 설정 조회 중';
  const datasets=registry.scope==='organization'&&registry.registered?registry.rows:undefined;
  const newest=datasets&&latestObservation(datasets);
  const grouped=datasets?dataCategories.map(category=>datasets.filter(row=>datasetCategory(row)===category).length):undefined;
  let angle=0;
  const gradient=grouped?.map((value,i)=>{
    const start=angle;angle+=datasets?.length?100*value/datasets.length:0;
    return [palette[i],start+'%',angle+'%'].join(' ');
  }).join(',');
  const jobs=sources.jobs.value&&requiredRows(sources.jobs.value,'jobs');
  const displayedJobs=portfolioData?.jobs??jobs;
  const counts=displayedJobs&&jobCounts(displayedJobs);
  const jobMax=Math.max(1,...(counts??[]));
  const candidates=model?.value&&requiredRows(model.value,'candidates');
  const modelCounts=diagnosticRecord(model?.value?.counts);
  const results=sources.results.value&&requiredRows(sources.results.value,'results');
  const collections=sources.collection.value&&requiredRows(sources.collection.value,'datasets');
  const alerts=[
    ...(collections??[]).filter(row=>row.status==='BLOCKED').map(row=>({key:String(row.id),title:String(row.label),nav:10,
      detail:row.evidence_error==='EVIDENCE_REVIEW_STALE_OR_FUTURE'?'검증 기준일 경과':'검증 차단 · 수집 근거 보기',at:sources.collection.observedAt})),
    ...blockerLabels(sources.jobs.value?.blockers).map(detail=>({key:detail,title:'기관 작업',nav:22,detail,at:sources.jobs.observedAt})),
    ...(typeof modelCounts.approval_pending==='number'&&modelCounts.approval_pending>0
      ?[{key:'model-approval',title:'모델 검토 대기',nav:6,detail:count(modelCounts.approval_pending)+'개 후보',at:model?.observedAt}]:[]),
    ...(model?.status==='error'?[{key:'model-read-failed',title:'모델 이력',nav:6,detail:'조회 실패',at:undefined}]:[]),
    ...(Object.entries(sources) as [SourceKey,SourceState][]).filter(([,source])=>source.status==='error')
      .map(([key])=>({key,title:sourceLabels[key],nav:key==='jobs'?22:key==='models'?6:key==='results'?COMMON_RESULT_STEP:key==='storage'?1:10,
        detail:'조회 실패',at:undefined})),
  ];
  const region=firstGroupProvinces.find(province=>province.id===selected);
  const latest=()=>{setRevision(v=>v+1);registry.refresh();};
  const accuracyStep = parseRoute('#/toolbox/lcluc/accuracy').step;
  const hasAccuracyCenter = accuracyStep !== 1;
  const openValidation = () => onNavigate(hasAccuracyCenter ? accuracyStep : 10);
  const scroll=(id:string)=>document.getElementById(id)?.scrollIntoView({block:'start'});
  const kpis=[
    {key:'provinces',title:'대상 주 (First Group)',value:firstGroupProvinces.length,unit:'개 주',icon:'location',note:'6개 주 지도',action:()=>scroll('db-first-group-map')},
    {key:'models',title:'등록 모델 후보',value:candidates?.length,unit:'개',icon:'network',note:authorization?'기관 MLOps 이력':'기관 인증이 필요합니다',action:()=>onNavigate(6)},
    {key:'datasets',title:'등록 데이터셋',value:datasets?.length,unit:'개',icon:'data',note:datasets?'기관 카탈로그':'기관 인증이 필요합니다',action:()=>onNavigate(1)},
    {key:'jobs',title:'최근 기관 작업',value:jobs?.length,unit:'건',icon:'play',note:'최근 최대 100건',action:()=>onNavigate(22)},
    {key:'services',title:'확인된 서비스',value:checkedApi?1:undefined,unit:'개',icon:'cloud',note:'로컬 API 프로세스',action:()=>scroll('db-service-check')},
    {key:'alerts',title:'경고·차단 항목',value:collections||alerts.length?alerts.length:undefined,unit:'건',icon:'warning',note:'수집·운영 응답 기준',action:()=>scroll('db-alerts-panel')},
  ];
  const resultKinds=[['LCLUC 변화탐지','Land Cover Change','forest','lcluc'],['기후 상세화','Downscaled Climate','temperature','climate'],
    ['홍수·가뭄 위험','Flood & Drought Risk','water','flood']];

  return <div className="dashboard-reference">
    <DashboardSidebar onNavigate={onNavigate}/>
    <main className="db-main overview-main">
      <div className="db-header"><div><h1>SDSS Dashboard | <span>Indonesia First Group Overview</span></h1><p>1차 Group 6개 주 대상 통합 현황판</p></div>
        <div className="db-status-chips">
          <button type="button" aria-label="대시보드 새로고침" onClick={latest} disabled={loading}><DashboardIcon name="clipboard" size={21}/>
            <span>최근 조회<small>{kstStamp(lastUpdated)}</small></span></button>
          <button type="button" onClick={()=>scroll('db-service-check')}><i className={checkedApi?'ok':'warn'}/>
            <span>운영 현황<strong>{checkedApi?'로컬 API 확인':sources.health.status==='error'?'조회 실패':'상태 조회 중'}</strong></span></button>
          <button type="button" onClick={()=>onNavigate(1)}><i className="blue"/><span>데이터 최신성<strong>{newest??'관측일 미확인'}</strong></span></button>
          <button type="button" onClick={()=>onNavigate(6)}><i className="warn"/><span>모델 준비도
            <strong>{candidates?'활성 '+count(modelCounts.active)+'개 · 승인대기 '+count(modelCounts.approval_pending)+'개':'검증·승인 미확인'}</strong></span></button>
        </div>
      </div>
      <div className="db-kpi-row">{kpis.map((kpi,index)=><button type="button" className={'db-kpi db-kpi-'+index}
        key={kpi.key} data-dashboard-kpi={kpi.key} onClick={kpi.action}><span className="db-kpi-icon"><DashboardIcon name={kpi.icon} size={36}/></span>
        <div><h3>{kpi.title}</h3><strong>{count(kpi.value)}<small>{kpi.unit}</small></strong><p>{kpi.note}</p></div>
      </button>)}</div>
      {collectorHandoff}
      <div className="db-top-grid">
        <div id="db-first-group-map"><Panel title="인도네시아 대상 지역 (First Group 6개 주)" icon="location"><div className="db-map-layout">
          <DashboardMap key={revision} selected={selected} onSelect={setSelected} onReset={()=>setSelected('')}/>
          <div className="db-provinces"><h3>대상 6개 주 목록</h3>{firstGroupProvinces.map((p,i)=><button type="button" key={p.id}
            className={selected===p.id?'selected':''} aria-pressed={selected===p.id} onClick={()=>setSelected(p.id)}><b>{i+1}</b>
            <span>{p.name}<small>({regionKo[i]})</small></span></button>)}
            <div className="db-region-legend"><span><i/>대상 주 (First Group)</span></div>
          </div>
        </div><div className="db-region-actions"><span aria-live="polite">{region?'선택 지역 · '+region.name:'대상 6개 주 전체'}</span>
          <button type="button" onClick={()=>region?onOpenProvince(region.id):onNavigate(14)}>WebGIS에서 보기</button></div>
        </Panel></div>
        <Panel title="모델별 현황 (6개 GeoAI 모델)" icon="network" action="전체 모델 보기" onClick={()=>onNavigate(12)}>
          <div className="db-model-list">{models.map(([id,title,subtitle,icon],index)=>{
            const record=id==='lcluc'&&candidates;
            return <button type="button" key={id} onClick={()=>onOpenModel(id)}><span className={'db-model-icon model-color-'+index}>
              <DashboardIcon name={icon} size={26}/></span><span className="db-model-name"><strong>{title}</strong><small>({subtitle})</small></span>
              <b className={id==='lcluc'?'db-model-state draft':'db-model-state'}>{record?'후보 '+count(record.length)+'개':'등록 상태 미확인'}</b>
              <small className="db-model-note">{record?'검증 '+count(modelCounts.validated)+' · 활성 '+count(modelCounts.active):'툴박스에서 입력·검증 조건 보기'}</small>
            </button>;
          })}</div>
          {portfolioData&&<div id="db-model-portfolio"><DashboardCandidates data={portfolioData} authorization={authorization}
            onDataset={onOpenDataset} selected={selectedCandidate} onSelect={selectCandidate}/></div>}
          {portfolio?.error&&<p role="alert">기관 모델·작업·결과 연결을 조회할 수 없습니다.</p>}
        </Panel>
      </div>
      <div className="db-middle-grid">
        <Panel title={datasets?'데이터 현황 (총 '+count(datasets.length)+'개 데이터셋)':'데이터 현황'} icon="data" onClick={()=>onNavigate(1)}>
          <div className="db-dataset-body"><div className="db-donut" style={{background:datasets?.length?'conic-gradient('+gradient+')':'#e8edf3'}}>
            <div><strong>{count(datasets?.length)}</strong><span>데이터셋<br/>datasets</span></div></div>
            <div className="db-dataset-legend">{dataCategories.map((name,i)=><div key={name}><i style={{background:palette[i]}}/><span>{name}</span>
              <b>{count(grouped?.[i])}{datasets&&datasets.length>0&&<small> ({Math.round((grouped?.[i]??0)/datasets.length*100)}%)</small>}</b>
            </div>)}</div>
          </div>
          <div className="db-catalog-login">
            <button type="button" onClick={()=>setShowCatalogLogin(v=>!v)} aria-expanded={showCatalogLogin}>기관 카탈로그 {datasets?'연결 상태':'연결'}</button>
            <span role="status">{registry.status==='loading'?'인증 조회 중':(registry.scope==='organization'&&registry.error) || (datasets?'기관 등록부 조회 완료':'기관 인증 대기')}</span>
            {showCatalogLogin&&(registry.scope==='organization'&&registry.status!=='error'?<button type="button" onClick={registry.disconnect}>연결 해제</button>:
              <form onSubmit={event=>{event.preventDefault();registry.connect(credential);setCredential('');}}>
                <label>기관 저장소 조회 토큰 <input type="password" autoComplete="off" value={credential} onChange={event=>setCredential(event.target.value)}/></label>
                <button type="submit" disabled={!credential.trim()||registry.status==='loading'}>등록부 조회</button>
              </form>)}
          </div>
        </Panel>
        <Panel title="Job 및 워크플로 현황" icon="play" onClick={()=>onNavigate(22)}>
          <div className="db-job-chart"><div className="db-chart-y"><span>{counts?count(jobMax):'—'}</span><span>{counts?count(Math.floor(jobMax/2)):'—'}</span>
            <span>{counts?'0':'—'}</span></div><div className="db-job-bars">{['Queued','Running','Completed','Blocked'].map((name,i)=><div key={name}>
              <div className="db-job-bar-space"><b>{count(counts?.[i])}</b>
                <i style={{height:(counts?.[i]??0)/jobMax*95+'%',background:['#aeb7c1','#359ff2','#27b28c','#ff5b5f'][i]}}/></div>
              <strong>{name}</strong><small>{['대기중','실행중','완료','차단·중단'][i]}</small>
            </div>)}</div></div>
          {portfolioData&&<p className="db-chart-note">수집·전처리·학습 원장 {portfolioData.jobs.length}건</p>}
          <p className="db-chart-note">{jobs?'기관 실행 큐 '+count(jobs.length)+'건 · '+(sources.jobs.value?.status==='BLOCKED'?'실행 준비 차단':'최근 조회'):
            sources.jobs.status==='loading'?'기관 작업 조회 중':'기관 작업 조회 실패'}</p>
          {portfolioData&&<DashboardJobs data={portfolioData} onCandidate={id=>{
            selectCandidate(id);scroll('db-model-portfolio');
          }}/>}
        </Panel>
        <Panel title="지역별 위성영상 발행 현황" icon="bars" action="검증 기록" onClick={openValidation}>
          <div className="db-verified-rows">{(region?[region]:firstGroupProvinces).map(p=>{
            const state=optical[p.id];
            const sentinel=latestOptical(state?.value,'sentinel-2'),landsat=latestOptical(state?.value,'landsat');
            const coverage=(row:typeof sentinel)=>row?row[0]+'년 '+count(row[1].display_clear_pct)+'%':'미확인';
            return <div key={p.id}><button type="button" className="db-text-action" onClick={()=>onOpenProvince(p.id)}>{p.name}</button>
              <span>{state?.state==='error'?'발행 검증 실패':state?.state==='unavailable'?'발행 목록 없음':!state?'조회 중':
                'S2 '+coverage(sentinel)+' · L '+coverage(landsat)}</span>
              {state?.value?.coverage_scope==='partial_windows'&&<small>일부 관측창</small>}
            </div>;
          })}</div>
          <p className="db-chart-note">발행 영상의 표시 유효율 · 지역 과학 지표는 검증 센터에서 확인</p>
        </Panel>
      </div>
      <div className="db-bottom-grid">
        <div id="db-alerts-panel"><Panel title="알림 및 이슈" icon="bell" action="수집 검증" onClick={()=>onNavigate(10)}>
          <div className="db-alerts">{alerts.length?alerts.map(issue=><button type="button" key={issue.key} onClick={()=>onNavigate(issue.nav)}
            title={issue.detail}><DashboardIcon name="warning" size={17}/><span>{issue.title} · {issue.detail}</span>
            <small>{kstStamp(issue.at)}</small></button>):<p className="db-alert-empty">{loading?'검증·운영 상태 조회 중':'현재 조회에 보고된 항목 없음'}</p>}</div>
        </Panel></div>
        <Panel title="최근 분석 결과와 참조 영상" icon="map" action="공통 결과 보기" onClick={()=>onNavigate(COMMON_RESULT_STEP)}>
          <div className="db-outputs">{resultKinds.map(([title,subtitle,icon,id])=><button type="button" key={id}
            onClick={()=>id==='lcluc'&&preview?onOpenProvince(selected||'banten'):onOpenModel(id)}>
            <div><DashboardIcon name={icon} size={22}/><span><strong>{title}</strong><small>({subtitle})</small></span></div>
            {id==='lcluc'&&preview?<div className="db-output-preview"><img src={preview.url} alt="발행된 연차 토지피복 참조 지도" onError={()=>setPreview(undefined)}/>
              <small>{region?.name??'Banten'} · {preview.year} · Esri 참조 · {preview.resolution}m</small></div>:
              <div className="db-output-placeholder"><span>모델 워크스페이스 보기</span></div>}
          </button>)}</div>
          <p className="db-chart-note">{results?'기존 공통 결과 '+count(results.length)+'건':sources.results.status==='error'?'공통 결과 조회 실패':'공통 결과 조회 중'}</p>
          {portfolioData&&<DashboardResults data={portfolioData} onResult={onOpenThematic}/>}
        </Panel>
      </div>
      <div className="db-bottom-grid">
        <Panel title="수집 및 품질 근거" icon="shield" action="수집 상세" onClick={()=>onNavigate(10)}><CollectionRows state={sources.collection}/></Panel>
        <div id="db-service-check"><Panel title="서비스 확인 범위" icon="cloud" action="기관 카탈로그" onClick={()=>onNavigate(1)}>
          <div className="db-verified-rows">
            <div><b>API 프로세스</b><span>{checkedApi?'조회 확인':sources.health.status==='error'?'조회 실패':'미확인'}</span></div>
            <div><b>기관 저장소</b><span>{storageLabel}</span></div>
            <div><b>기관 작업 실행</b><span>{sources.jobs.value?.status==='BLOCKED'?'차단':sources.jobs.value?.status==='READY'?'준비 상태 조회':'미확인'}</span></div>
            <div><b>{hasAccuracyCenter?'정확도 검증':'수집 품질'}</b><button type="button" className="db-text-action" onClick={openValidation}>
              {hasAccuracyCenter?'검증 센터 보기':'수집 검증 보기'}</button></div>
          </div>
        </Panel></div>
      </div>
      <footer className="db-footer"><span>First Group 6개 주 · 실제 조회 범위 기준</span><span>{kstStamp(lastUpdated)}</span></footer>
    </main>
  </div>;
}

export { Panel as ReferencePanel, DashboardMap as ReferenceMap, DashboardIcon };
