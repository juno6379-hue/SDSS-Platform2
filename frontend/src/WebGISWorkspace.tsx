import {useCallback,useEffect,useMemo,useRef,useState} from 'react';
import type {Feature,Geometry} from 'geojson';
import {API_BASE} from './api';
import type {CatalogRegistry} from './catalogRegistry';
import WebGISMap,{type Picture} from './WebGISMap';
import {geeCoverageLegend, useGeeCoverageOverlay} from './GeeCoverageOverlay';
import type {ThematicLayer} from './ThematicWorkbench';
import './webgis-workspace.css';

type Row=Record<string,string|number|boolean|null>;
type Layer={id:string;title:string;dataset_id:string;asset_sha256:string;version:string;kind:string;
  crs:string;resolution_m:number|null;year:number|null;source:string|null;license:string|null;qc:string;
  preview:{bounds:Picture['bounds'];sha256:string}|null};
type Operation={id:string;group:string;label:string;a:string;b:string|null};
type Model={id:string;label:string;status:string;reason:string};
type Plan={label:string;operation:string;a:Layer;b?:Layer;aoi:Layer};
type Event={state:string;at:string;error?:string};
type Job={job_id:string;trace_id:string;state:string;plan:Plan;history?:Event[];error?:string};
type Result={result_id:string;result_sha256:string;plan:Plan;trace_id:string;computed_at:string;
  scientific_review:string;institutional_approval:string;publication:string;technical_qc:string;
  uncertainty:string;metrics:Row;qa:Row;rows:Row[];exports:Record<string,{sha256:string;byte_count:number}>;
  geometry?:Feature<Geometry|null>;aoi_geometry:Feature<Geometry|null>;preview?:{bounds:Picture['bounds'];legend:{label:string;color:string}[]}};
type Tab='attributes'|'statistics'|'compare'|'quality'|'history';
export type SpatialPreset={operation:"class-area"|"cross-tab";a:string;b?:string};
type SpatialRequest={operation:string;a:{id:string;asset_sha256:string};b?:{id:string;asset_sha256:string};
  aoi:{id:string;asset_sha256:string};distance_m?:number};

const path='/v1/spatial';
const groups=[['vector','벡터'],['raster','래스터'],['statistics','통계']];
const tabs:[Tab,string][]=[['attributes','속성 테이블'],['statistics','공간통계'],['compare','결과 비교'],['quality','품질검증'],['history','실행이력']];
const states:Record<string,string>={QUEUED:'대기',RUNNING:'실행 중',SUCCEEDED:'실행 완료',FAILED:'실패',CANCELLED:'취소'};
const keys:Record<string,string>={
  valid_pixels:'유효 픽셀',excluded_pixels:'제외 픽셀',inside_pixels_on_input_grid:'입력 격자 내 AOI 픽셀',
  valid_grid_area_ha:'유효 격자 면적 (ha)',changed_area_ha:'변화 면적 (ha)',changed_pixels:'변화 픽셀',
  tree_loss_area_ha:'수목 감소 (ha)',built_gain_area_ha:'시가지 확대 (ha)',a_valid_pixels:'기준 연도 유효 픽셀',
  b_valid_pixels:'비교 연도 유효 픽셀',min_degC:'최저 지표온도 (°C)',max_degC:'최고 지표온도 (°C)',
  mean_degC:'평균 지표온도 (°C)',mean_reported_uncertainty_K:'평균 보고 불확실성 (K)',area_ha:'면적 (ha)',
  perimeter_m:'둘레 (m)',code:'분류 코드',class:'클래스',from:'기준 클래스',to:'비교 클래스',
  pixels:'픽셀',percent:'유효 면적 비율 (%)',zone:'분석 구역',a_id:'입력 A',b_id:'입력 B',intersects:'접촉 여부',
  execution_crs:'계산 좌표계',area_crs:'면적 좌표계',resolution_m:'해상도 (m)',nodata:'NoData',
  sampling:'픽셀 포함 규칙',excluded_classes:'제외 클래스',source_window:'원본 범위',
  independent_accuracy:'독립 검증',reference_consistency:'기존 정량 근거 대조',reference_audit_sha256:'기준 산출물 SHA-256',
  reference_total_delta_ha:'기준 총량 차이 (ha)',reference_max_cell_delta_ha:'기준 셀 최대 차이 (ha)',preview_crs:'미리보기 좌표계',preview_stride:'미리보기 샘플 간격',
};
const errorLabels:Record<string,string>={
  STORAGE_AUTHORITY_REQUIRED:'기관 조회 권한을 확인하세요.',
  WEBGIS_OPERATOR_REQUIRED:'공간분석 실행 키를 확인하세요.',
  WEBGIS_STAGING_EXECUTION_REQUIRED:'이 환경의 WebGIS 작업 실행이 활성화되지 않았습니다.',
  SPATIAL_STORAGE_UNAVAILABLE:'Data Lake 연결을 확인할 수 없습니다.',
  SPATIAL_JOB_CAPACITY:'동시에 진행할 수 있는 기관 작업이 가득 찼습니다.',
  YEARS_MUST_INCREASE:'비교 연도가 기준 연도보다 커야 합니다.',
  LAYER_VERSION_MISMATCH:'입력 자료 버전이 바뀌었습니다. 레이어 목록을 다시 불러오세요.',
  NO_VALID_PIXELS:'선택한 범위에 QC를 통과한 픽셀이 없습니다.',
  NO_RASTER_AOI_OVERLAP:'선택한 구역과 영상 표본이 겹치지 않습니다.',
};
const formats:Record<string,string>={geojson:'GeoJSON',csv:'CSV',preview:'PNG',raster:'GeoTIFF'};
const annualLegend=[
  ['#1a5bab','수역'],['#358221','수목'],['#87d19e','침수 식생'],['#ffdb5c','농경지'],
  ['#ed022a','시가지'],['#ede9e4','나지'],['#f2faff','눈·얼음'],['#dfc35a','초지·관목지'],
].map(([color,label])=>({color,label}));

function useSpatial(registry:CatalogRegistry) {
  const authorization=registry.status==='ready'?registry.authorization():'';
  const request=useCallback(async (suffix:string, options:{body?:SpatialRequest|{question:string}; key?:string; binary?:boolean;
    signal?:AbortSignal; method?:string}={})=>{
    const headers:Record<string,string>={Authorization:authorization};
    if(options.key) headers['X-SDSS-WebGIS-Operator']=options.key;
    if(options.body) headers['Content-Type']='application/json';
    const reply=await fetch(API_BASE+path+suffix,{
      method:options.method||(options.body?'POST':'GET'),headers,cache:'no-store',signal:options.signal,
      body:options.body?JSON.stringify(options.body):undefined,
    });
    if(!reply.ok){
      const code=(await reply.json().catch(()=>({}))).detail;
      throw new Error(errorLabels[code]||(typeof code==='string'?code:'공간분석 응답 오류 '+reply.status));
    }
    return options.binary?reply.blob():reply.json();
  },[authorization]);
  return {request,authorization};
}

function Access({registry}:{registry:CatalogRegistry}) {
  const [token,setToken]=useState('');
  return <form className="wg-access" onSubmit={event=>{event.preventDefault();registry.connect(token);setToken('');}}>
    <label>기관 카탈로그 조회 키
      <input type="password" value={token} autoComplete="off" onChange={event=>setToken(event.target.value)}/>
    </label>
    <button type="submit" disabled={!token||registry.status==='loading'}>Data Lake 연결</button>
    {registry.error&&registry.status==='error'&&<span role="alert">{registry.error}</span>}
  </form>;
}

function message(error:unknown){return error instanceof Error?error.message:String(error);}
function value(data:unknown){
  if(data===null||data===undefined) return '—';
  if(typeof data==='number') return data.toLocaleString('ko-KR',{maximumFractionDigits:6});
  return Array.isArray(data)?data.join(', '):String(data);
}
function DataTable({rows}:{rows:Row[]}) {
  if(!rows.length) return <p>표시할 데이터가 없습니다.</p>;
  const fields=Object.keys(rows[0]);
  return <div className="wg-table"><table><thead><tr>{fields.map(key=><th scope="col" key={key}>{keys[key]||key}</th>)}</tr></thead>
    <tbody>{rows.map((row,index)=><tr key={index}>{fields.map(key=><td key={key}>{value(row[key])}</td>)}</tr>)}</tbody></table></div>;
}
function TransitionTable({rows}:{rows:Row[]}) {
  const classes=[...new Set(rows.map(row=>String(row.from)))];
  const cell=new Map(rows.map(row=>[String(row.from)+'|'+String(row.to),Number(row.area_ha)]));
  return <div className="wg-table"><table aria-label="전이행렬 헥타르"><thead><tr><th scope="col">기준 → 비교 (ha)</th>
    {classes.map(name=><th key={name} scope="col">{name}</th>)}</tr></thead><tbody>
    {classes.map(from=><tr key={from}><th scope="row">{from}</th>{classes.map(to=><td className={from===to?'wg-diagonal':''}
      key={to}>{value(cell.get(from+'|'+to))}</td>)}</tr>)}</tbody></table></div>;
}
function Metrics({metrics}:{metrics:Row}) {
  return <dl className="wg-metrics">{Object.entries(metrics).map(([key,data])=><div key={key}>
    <dt>{keys[key]||key}</dt><dd>{value(data)}</dd></div>)}</dl>;
}
function Evidence({result}:{result:Result}) {
  return <>
    <div className="wg-review"><span>{result.technical_qc==='REFERENCE_DISCREPANCY'?'기준 자료와 불일치':'기술검사 통과'}</span><span>과학 검토 대기</span><span>기관 공개 미승인</span></div>
    <p>독립 정확도 미측정 · 기관 내부 Staging 결과</p>
    <dl className="wg-qa">{Object.entries(result.qa).map(([key,data])=><div key={key}><dt>{keys[key]||key}</dt>
      <dd>{value(data)}</dd></div>)}</dl>
    {[result.plan.a,result.plan.b,result.plan.aoi].filter((item):item is Layer=>Boolean(item)).map((item,index)=><details key={item.id+index}>
      <summary>{item.title} · {item.version} · {item.crs}</summary>
      <p>취급 조건 {item.license||'등록 원본 참조'} · QC {item.qc}</p><p>데이터 ID <code>{item.dataset_id}</code></p>
      <p>사용 자산 SHA-256 <code>{item.asset_sha256}</code></p>
      {item.source&&<a href={item.source} rel="noreferrer" target="_blank">원천 서비스</a>}
    </details>)}
    <p>결과 <code>{result.result_id}</code> · Trace <code>{result.trace_id}</code></p>
    <p>결과 SHA-256 <code>{result.result_sha256}</code> · {result.computed_at}</p>
  </>;
}

function useImage(request:ReturnType<typeof useSpatial>['request'],identity:string,suffix:string,bounds?:Picture['bounds']) {
  const [picture,setPicture]=useState<Picture>();
  useEffect(()=>{
    setPicture(undefined);
    if(!identity||!suffix||!bounds) return;
    const controller=new AbortController();
    let url='';
    void request(suffix,{binary:true,signal:controller.signal}).then((blob:Blob)=>{
      if(controller.signal.aborted) return;
      url=URL.createObjectURL(blob);
      setPicture({url,bounds});
    }).catch(()=>{});
    return ()=>{controller.abort();if(url)URL.revokeObjectURL(url);};
  },[request,identity,suffix,bounds]);
  return identity?picture:undefined;
}

function ExportButtons({result,request,onError}:{result:Result;request:ReturnType<typeof useSpatial>['request'];onError:(error:string)=>void}) {
  async function save(id:string){
    try{
      const blob=await request('/results/'+result.result_id+'/exports/'+id,{binary:true}) as Blob;
      const url=URL.createObjectURL(blob);
      const a=document.createElement('a');a.href=url;a.download=result.result_id+'.'+(id==='preview'?'png':id==='raster'?'tif':id);
      a.click();window.setTimeout(()=>URL.revokeObjectURL(url),1500);
    }catch(error){onError(message(error));}
  }
  return <>{Object.keys(result.exports).map(id=><button key={id} type="button" className="secondary"
    onClick={()=>void save(id)}>{formats[id]||id}</button>)}</>;
}

export function SpatialHandoff({registry,resultId,mode}:{registry:CatalogRegistry;resultId:string;mode:'report'|'geo'|'rdtr'}) {
  const {request,authorization}=useSpatial(registry);
  const [result,setResult]=useState<Result>();
  const [question,setQuestion]=useState('');
  const [proposal,setProposal]=useState<{status:string;reason?:string;plan?:Plan}>();
  const [waiting,setWaiting]=useState(false);
  const [error,setError]=useState('');
  const reportPicture=useImage(request,authorization,result?.preview?'/results/'+result.result_id+'/exports/preview':'',result?.preview?.bounds);
  const reportOverlays=useMemo(()=>result?[{id:'report-aoi',feature:result.aoi_geometry,color:'#ffa941'},
    ...(result.geometry?[{id:'report-result',feature:result.geometry,color:'#ffdd5e'}]:[])]:[],[result]);
  useEffect(()=>{
    setResult(undefined);setError('');setProposal(undefined);
    if(!authorization||!resultId) return;
    const controller=new AbortController();
    void request('/results/'+resultId,{signal:controller.signal}).then((data:Result)=>setResult(data))
      .catch(error=>{if(!controller.signal.aborted)setError(message(error));});
    return ()=>controller.abort();
  },[request,authorization,resultId]);
  async function planQuestion(){
    setWaiting(true);setProposal(undefined);setError('');
    try{setProposal(await request('/geollm/plan',{body:{question}}));}
    catch(reason){setError(message(reason));}
    finally{setWaiting(false);}
  }
  const plan=proposal?.plan;
  const preset=plan?new URLSearchParams({spatialOp:plan.operation,a:plan.a.id,...(plan.b?{b:plan.b.id}:{})}):null;
  return <section className="panel wg-report">
    <h2>{mode==='geo'?'GeoLLM 공간분석 근거':mode==='rdtr'?'RDTR 검토용 분석 근거':'WebGIS 공간분석 보고서'}</h2>
    {!resultId&&mode==='geo'&&<>
      {!authorization?<Access registry={registry}/>:<form className="wg-access" onSubmit={event=>{event.preventDefault();void planQuestion();}}>
        <label>공간분석 질의<input value={question} maxLength={600} onChange={event=>{setQuestion(event.target.value);setProposal(undefined);}}
          placeholder="반텐 Esri 2020~2025 토지피복 변화"/></label>
        <button disabled={waiting||question.trim().length<4}>실행 계획 확인</button>
      </form>}
      {authorization&&plan&&preset&&<p>{plan.label} · {plan.aoi.title} · {plan.a.title}{plan.b?' → '+plan.b.title:''} · ha
        {' '}<a className="wg-link" href={'#/view/14?'+preset.toString()}>WebGIS에서 실행 확인</a></p>}
      {authorization&&proposal?.status==='RAG'&&<p role="status">문서형 질의입니다. 아래 GeoLLM 지식자료 검색을 사용하세요.</p>}
      {authorization&&proposal?.status==='BLOCKED'&&<p role="status">{proposal.reason==='APPROVED_OVERLAY_LAYER_REQUIRED'
        ?'교차 분석에 사용할 승인된 보호구역·공간계획 레이어가 필요합니다.'
        :'현재 실행 계획의 지원 범위는 반텐 Esri 전 클래스 면적과 연차 변화입니다. 기존 GeoLLM 제품별 질의도 사용할 수 있습니다.'}</p>}
    </>}
    {!resultId&&<a className="wg-link" href="#/view/14">WebGIS 분석 열기</a>}
    {resultId&&!authorization&&<Access registry={registry}/>}
    {error&&<p role="alert">{error}</p>}
    {authorization&&result&&<>
      <h3>{result.plan.label} · {result.plan.aoi.title}</h3>
      <WebGISMap overlays={reportOverlays} primary={reportPicture} opacity={0.8} split={50} boundaries
        onIdentify={()=>{}}/>
      {!!result.preview?.legend.length&&<ul className="wg-legend">{result.preview.legend.map(item=><li key={item.label}>
        <i style={{background:item.color}}/>{item.label}</li>)}</ul>}
      <Metrics metrics={result.metrics}/>
      {mode==='report'&&(result.plan.operation==='cross-tab'?<TransitionTable rows={result.rows}/>:<DataTable rows={result.rows}/>)}
      <Evidence result={result}/>
      <div className="button-row"><a className="wg-link" href={'#/view/14?spatial='+result.result_id}>같은 지도 결과</a>
        {mode==='report'&&<ExportButtons result={result} request={request} onError={setError}/>}
        {mode==='report'&&<button className="secondary" onClick={()=>window.print()}>보고서 인쇄</button>}
      </div>
    </>}
  </section>;
}

export default function WebGISWorkspace({registry,resultId,preset,thematic}:{registry:CatalogRegistry;resultId?:string;preset?:SpatialPreset;thematic?:ThematicLayer}) {
  const {request,authorization}=useSpatial(registry);
  const [geeCoverage, setGeeCoverage] = useState('');
  const [showThematic, setShowThematic] = useState(true);
  const geeOverlay = useGeeCoverageOverlay(authorization, geeCoverage);
  const [layers,setLayers]=useState<Layer[]>([]),[operations,setOperations]=useState<Operation[]>([]),[models,setModels]=useState<Model[]>([]);
  const [jobs,setJobs]=useState<Job[]>([]),[active,setActive]=useState<Job>(),[result,setResult]=useState<Result>();
  const [operator,setOperator]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  const [group,setGroup]=useState('statistics'),[operation,setOperation]=useState('cross-tab');
  const [a,setA]=useState('esri-2020'),[b,setB]=useState('esri-2025'),[aoi,setAoi]=useState('banten'),[distance,setDistance]=useState(100);
  const [search,setSearch]=useState(''),[chosen,setChosen]=useState(''),[checked,setChecked]=useState<Record<string,boolean>>({});
  const [opacity,setOpacity]=useState(0.78),[boundaries,setBoundaries]=useState(true),[swipe,setSwipe]=useState(false),[split,setSplit]=useState(50);
  const [tab,setTab]=useState<Tab>('attributes'),[planned,setPlanned]=useState<Plan>(),[selectedFeature,setSelectedFeature]=useState('');
  const [geo,setGeo]=useState<{id:string;feature:Feature<Geometry|null>}[]>([]);
  const current=useRef(authorization);
  current.current=authorization;

  useEffect(()=>{
    setError('');setResult(undefined);setActive(undefined);setJobs([]);setLayers([]);setGeo([]);
    setOperations([]);setModels([]);setPlanned(undefined);setOperator('');
    if(!authorization) return;
    const c=new AbortController();
    void Promise.all([request('/layers',{signal:c.signal}),request('/operations',{signal:c.signal}),request('/jobs',{signal:c.signal})])
      .then(([catalog,tools,journal])=>{
        setLayers(catalog.layers);setOperations(tools.operations);setModels(tools.models);setJobs(journal.jobs);
      }).catch(reason=>{if(!c.signal.aborted)setError(message(reason));});
    if(resultId) void request('/results/'+resultId,{signal:c.signal}).then(setResult)
      .catch(reason=>{if(!c.signal.aborted)setError(message(reason));});
    return ()=>c.abort();
  },[authorization,request,resultId]);

  useEffect(()=>{
    if(!preset) return;
    setGroup('statistics');setOperation(preset.operation);setA(preset.a);setB(preset.b||'');setAoi('banten');
    setPlanned(undefined);setSwipe(false);
  },[preset?.operation,preset?.a,preset?.b]);

  const jobId=active?.job_id;
  const pending=active?.state==='QUEUED'||active?.state==='RUNNING';
  useEffect(()=>{
    if(!jobId||!authorization||!pending) return;
    const c=new AbortController();
    let timer:number;
    async function poll(){
      try{
        const job:Job=await request('/jobs/'+jobId,{signal:c.signal});
        if(c.signal.aborted) return;
        if(job.state==='SUCCEEDED') {
          const finished=await request('/results/'+jobId,{signal:c.signal});
          if(c.signal.aborted) return;
          setResult(finished);
        } else if(job.state==='QUEUED'||job.state==='RUNNING') timer=window.setTimeout(poll,950);
        else if(job.error) setError(errorLabels[job.error]||job.error);
        setActive(job);
        setJobs(previous=>[job,...previous.filter(x=>x.job_id!==job.job_id)].slice(0,20));
      }catch(reason){if(!c.signal.aborted)setError(message(reason));}
    }
    void poll();
    return ()=>{c.abort();clearTimeout(timer);};
  },[jobId,pending,request,authorization]);

  const tool=operations.find(item=>item.id===operation);
  const layerA=layers.find(item=>item.id===a),layerB=layers.find(item=>item.id===b),zone=layers.find(item=>item.id===aoi);
  const selection=layers.find(item=>item.id===chosen);
  const checkedVectors=useMemo(()=>layers.filter(layer=>layer.kind==='vector'&&(layer.id===aoi||checked[layer.id])),
    [layers,checked,aoi]);
  useEffect(()=>{
    setGeo([]);
    if(!authorization||!checkedVectors.length) return;
    const c=new AbortController();
    void Promise.all(checkedVectors.map(async layer=>({id:layer.id,
      feature:await request('/layers/'+layer.id+'/geometry',{signal:c.signal})})))
      .then(items=>{if(!c.signal.aborted)setGeo(items);})
      .catch(reason=>{if(!c.signal.aborted)setError(message(reason));});
    return ()=>c.abort();
  },[request,authorization,checkedVectors]);

  const previewLayer=selection?.preview&&checked[selection.id]?selection:(swipe?layerA:undefined);
  const previewPrimary=useImage(request,authorization,previewLayer?.preview?'/layers/'+previewLayer.id+'/preview':'',previewLayer?.preview?.bounds);
  const previewSecond=useImage(request,authorization,swipe&&layerB?.preview?'/layers/'+layerB.id+'/preview':'',swipe?layerB?.preview?.bounds:undefined);
  const derived=useImage(request,authorization,result?.preview?'/results/'+result.result_id+'/exports/preview':'',result?.preview?.bounds);
  const theme = showThematic && !geeCoverage && !swipe ? thematic : undefined;
  const picture = theme?.map.kind === 'image' ? {url: theme.map.url, bounds: theme.bounds} : undefined;
  const primary=picture ?? geeOverlay?.picture ?? (swipe?previewPrimary:(derived||previewPrimary));
  const overlays=useMemo(()=>[
    ...geo.map(item=>({...item,color:item.id===aoi?'#ffa941':'#8ee8ff'})),
    ...(result?.geometry?[{id:'result',feature:result.geometry,color:'#ffdd5e'}]:[]),
    ...(theme?.map.kind === 'line' ? [{id:'thematic',feature:theme.map.feature,color:'#efaf35'}] : []),
    ...(result&&result.plan.aoi.id!==aoi?[{id:'result-aoi',feature:result.aoi_geometry,color:'#ffdd5e'}]:[]),
  ],[geo,aoi,result,theme]);

  function chooseTool(id:string) {
    const next=operations.find(item=>item.id===id);
    if(!next) return;
    setOperation(id);setGroup(next.group);setPlanned(undefined);setError('');
    setA(next.a==='vector'?'36.74':next.a==='thermal'?'landsat-st':next.b?'esri-2020':'esri-2025');
    setB(next.b==='vector'?'banten':next.b?'esri-2025':'');
  }
  function pin(item:Layer){return {id:item.id,asset_sha256:item.asset_sha256};}
  const ready=Boolean(tool&&layerA&&zone&&(!tool.b||layerB));
  function payload():SpatialRequest|null {
    if(!tool||!layerA||!zone||(tool.b&&!layerB)) return null;
    return {operation,a:pin(layerA),aoi:pin(zone),...(tool.b&&layerB?{b:pin(layerB)}:{}),
      ...(operation==='buffer'?{distance_m:distance}:{})};
  }
  async function submit(run:boolean){
    const body=payload();
    if(!body) return;
    setBusy(true);setError('');
    try{
      if(run){
        const row=await request('/jobs',{body,key:operator}) as Job;
        if(current.current!==authorization)return;
        setResult(undefined);setActive(row);setJobs(prev=>[row,...prev].slice(0,20));setSwipe(false);setTab('attributes');
      } else {
        const preview=await request('/validate',{body});
        if(current.current===authorization)setPlanned(preview.plan);
      }
    }catch(reason){if(current.current===authorization)setError(message(reason));}
    finally{setBusy(false);}
  }
  async function control(job:Job, action:'resume'|'cancel'){
    if(!operator)return;
    try{
      const row:Job=await request('/jobs/'+job.job_id+'/'+action,{key:operator,method:'POST'});
      if(current.current!==authorization)return;
      setActive(row);setJobs(previous=>[row,...previous.filter(item=>item.job_id!==row.job_id)].slice(0,20));
    }catch(reason){setError(message(reason));}
  }
  async function open(job:Job){
    setActive(job);setError('');setResult(undefined);
    if(job.state!=='SUCCEEDED')return;
    try{
      const row=await request('/results/'+job.job_id);
      if(current.current===authorization){setResult(row);setSwipe(false);setTab('attributes');}
    }catch(reason){setError(message(reason));}
  }
  const legend=theme?.legend ?? (geeOverlay?.picture ? geeCoverageLegend : swipe?annualLegend:derived?result?.preview?.legend:previewPrimary?annualLegend:[]);
  const visibleLayers=layers.filter(item=>item.title.toLowerCase().includes(search.trim().toLowerCase()));
  return <section className="wg-workspace" aria-label="WebGIS 분석 워크스페이스">
    {!authorization&&<Access registry={registry}/>}
    <div className="wg-grid">
      <aside className="wg-box wg-left">
        <h2>데이터 · 레이어 관리</h2>
        <div className="wg-content">
          <label>기관 등록 레이어 검색<input type="search" placeholder="경계, 제품 또는 연도" value={search} onChange={event=>setSearch(event.target.value)}/></label>
          {authorization&&groupsForLayers.map(([kind,label])=><details key={kind} open>
            <summary>{label}</summary>
            <ul>{visibleLayers.filter(item=>item.kind===kind).map(item=><li key={item.id}>
              <input type="checkbox" aria-label={item.title+' 지도 표시'} checked={Boolean(checked[item.id])}
                disabled={item.kind==='thermal'} onChange={event=>{setChecked(previous=>({...previous,[item.id]:event.target.checked}));setChosen(item.id);}}/>
              <button type="button" className={chosen===item.id?'wg-layer-current':''} onClick={()=>setChosen(item.id)}>{item.title}</button>
            </li>)}</ul>
          </details>)}
          {authorization&&search&&!visibleLayers.length&&<p>검색 결과가 없습니다.</p>}
          {!authorization&&<p>조회 키를 입력하면 분석 가능한 기관 자료를 표시합니다.</p>}
          {selection&&<section className="wg-source">
            <strong>{selection.title}</strong><p>{selection.version} · {selection.crs}{selection.resolution_m?' · '+selection.resolution_m+' m':''}</p>
            <p>QC {selection.qc}</p>
            {selection.source&&<a target="_blank" href={selection.source} rel="noreferrer">출처 확인</a>}{' '}
            <a href={'#/catalog?dataset='+encodeURIComponent(selection.dataset_id)}>카탈로그</a>
          </section>}
          <label>래스터 투명도 {Math.round(opacity*100)}%<input type="range" min="0" max="1" step=".01" value={opacity}
            onChange={event=>setOpacity(Number(event.target.value))}/></label>
          <details className="wg-models"><summary>6대 주제 · 특화 분석 상태</summary>
            {models.map(model=><div key={model.id}><strong>{model.label}</strong>
              <span className={model.status==='BLOCKED'?'wg-blocked':''}>{model.status==='BLOCKED'?'자료 대기':'분석 가능'}</span>
              <p>{model.reason}</p></div>)}
            <a href="#/view/24">GeoAI Toolbox</a> · <a href="#/reports/results">공통 결과 카탈로그</a>
          </details>
        </div>
      </aside>
      <section className="wg-box wg-center">
        <h2>통합 지도 워크스페이스</h2>
        <div className="wg-toolbar">
          <label><input type="checkbox" checked={boundaries} onChange={event=>setBoundaries(event.target.checked)}/>행정경계</label>
          {thematic && <label><input type="checkbox" checked={Boolean(theme)} onChange={event => {
            setShowThematic(event.target.checked); if(event.target.checked){setGeeCoverage('');setSwipe(false);}
          }}/>등록 주제도</label>}
          {authorization && <label>GEE 검증 레이어 <select value={geeCoverage} onChange={event => {setGeeCoverage(event.target.value); if (event.target.value) setSwipe(false);}}>
            <option value="">선택 안 함</option>
            {[2021, 2022, 2025].flatMap(year => ['before', 'after'].map(stage => <option key={year + stage} value={year + '-' + stage}>{year}년 반텐 공백 {stage === 'before' ? '보완 전' : '보완 후'}</option>))}
          </select></label>}
          <label><input type="checkbox" checked={swipe} disabled={!!geeCoverage||!layerA?.preview||!layerB?.preview}
            onChange={event=>setSwipe(event.target.checked)}/>연차 스와이프</label>
          {swipe&&<label>비교 분할<input type="range" min="5" max="95" value={split} onChange={event=>setSplit(Number(event.target.value))}/></label>}
          <span>{swipe?layerA?.year+' ↔ '+layerB?.year:zone?.title||'반텐 · One Map'}</span>
        </div>
        {authorization && geeCoverage && <p role="status">{geeOverlay?.error ?? (geeOverlay?.picture ? 'One Map 100m 분석 격자의 등록 증거 지도' : '검증 지도 레이어를 불러오는 중입니다.')}</p>}
        {theme && <p role="status">{theme.title} · 등록 주제도 중첩</p>}
        <WebGISMap overlays={overlays} primary={primary} secondary={swipe?previewSecond:undefined} opacity={opacity} focusBounds={theme?.bounds}
          split={split} boundaries={boundaries} onIdentify={setSelectedFeature}/>
        {!!legend?.length&&<ul className="wg-legend">{legend.map(item=><li key={item.label}>
          <i style={{background:item.color}}/>{item.label}</li>)}</ul>}
        {selectedFeature&&<p className="wg-identify">선택한 지도 객체 · {selectedFeature}</p>}
      </section>
      <aside className="wg-box wg-right">
        <h2>공간분석 도구</h2>
        <div className="wg-content">
          <div className="wg-segments" aria-label="연산 유형">{groups.map(([id,label])=><button key={id} type="button"
            aria-pressed={group===id} disabled={!operations.length}
            onClick={()=>chooseTool(operations.find(item=>item.group===id)!.id)}>{label}</button>)}</div>
          <label>연산<select value={operation} onChange={event=>chooseTool(event.target.value)} disabled={!operations.length}>
            {operations.filter(item=>item.group===group).map(item=><option key={item.id} value={item.id}>{item.label}</option>)}
          </select></label>
          <label>분석 구역 AOI<select value={aoi} disabled={!layers.length} onChange={event=>{setAoi(event.target.value);setPlanned(undefined);}}>
            {layers.filter(item=>item.kind==='vector').map(item=><option key={item.id} value={item.id}>{item.title}</option>)}</select></label>
          <label>입력 A<select value={a} disabled={!tool} onChange={event=>{setA(event.target.value);setPlanned(undefined);}}>
            {layers.filter(item=>item.kind===tool?.a).map(item=><option key={item.id} value={item.id}>{item.title}</option>)}</select></label>
          {tool?.b&&<label>입력 B<select value={b} onChange={event=>{setB(event.target.value);setPlanned(undefined);}}>
            {layers.filter(item=>item.kind===tool.b).map(item=><option key={item.id} value={item.id}>{item.title}</option>)}</select></label>}
          {operation==='buffer'&&<label>완충 거리 (m)<input type="number" min="1" max="5000" value={distance}
            onChange={event=>{setDistance(Number(event.target.value));setPlanned(undefined);}}/></label>}
          {layerA&&<div className="wg-crs">{layerA.crs}{layerA.resolution_m?' · '+layerA.resolution_m+' m':''}
            {layerB&&tool?.b?' / '+layerB.crs:''}</div>}
          <button type="button" className="secondary" disabled={!ready||busy} onClick={()=>void submit(false)}>입력 버전 확인</button>
          {planned&&<p role="status">입력 ID·해시 확인 · 실행 중 좌표계, 격자, 유효 픽셀 검사</p>}
          <label>공간분석 실행 키<input type="password" value={operator} autoComplete="off"
            onChange={event=>setOperator(event.target.value)} disabled={!authorization}/></label>
          <button type="button" className="wg-run" disabled={!ready||!operator||busy||pending} onClick={()=>void submit(true)}>분석 실행</button>
          {active&&<div role="status">{states[active.state]} · {active.plan.label}</div>}
          {pending&&<div className="button-row">
            <button type="button" className="secondary" disabled={!operator} onClick={()=>void control(active!,'cancel')}>작업 취소</button>
            <button type="button" className="secondary" disabled={!operator} onClick={()=>void control(active!,'resume')}>작업 재개</button>
          </div>}
          {error&&<p className="wg-error" role="alert">{error}</p>}
        </div>
      </aside>
      <section className="wg-box wg-results">
        <div className="wg-result-head"><h2>분석 결과 · 검증 · 이력</h2>
          <div role="tablist" aria-label="분석 결과">{tabs.map(([id,label])=><button type="button" key={id}
            role="tab" aria-selected={tab===id} onClick={()=>setTab(id)}>{label}</button>)}</div></div>
        <div className="wg-content" role="tabpanel">
          {tab==='history'?<>
            {!jobs.length&&<p>이 기관의 작업 이력이 없습니다.</p>}
            <ul className="wg-history">{jobs.map(job=><li key={job.job_id}>
              <button type="button" className="secondary" onClick={()=>void open(job)}>{job.plan.label} · {states[job.state]}</button>
              <code>{job.job_id}</code></li>)}</ul>
            {active?.history&&<ol>{active.history.map(event=><li key={event.at}>{states[event.state]} · {event.at}</li>)}</ol>}
          </>:!result?<p>분석을 실행하거나 실행이력에서 저장된 결과를 여세요.</p>:<>
            <p className="wg-context">{result.plan.label} · {result.plan.aoi.title}{result.plan.b?.year?' · '+result.plan.a.year+' → '+result.plan.b.year:''}</p>
            {tab==='attributes'&&<DataTable rows={result.rows}/>}
            {tab==='statistics'&&<Metrics metrics={result.metrics}/>}
            {tab==='compare'&&(result.plan.operation==='cross-tab'?<TransitionTable rows={result.rows}/>:
              <p>동일 Esri 격자의 서로 다른 두 연도를 선택해 전이행렬을 실행하세요.</p>)}
            {tab==='quality'&&<Evidence result={result}/>}
            <div className="button-row wg-exports">
              <ExportButtons result={result} request={request} onError={setError}/>
              <a className="wg-link" href={'#/view/19?spatial='+result.result_id}>보고서</a>
              <a className="wg-link" href={'#/view/7?spatial='+result.result_id}>GeoLLM 근거</a>
              <a className="wg-link" href={'#/view/20?spatial='+result.result_id}>RDTR 검토</a>
            </div>
          </>}
        </div>
      </section>
    </div>
  </section>;
}
const groupsForLayers=[['vector','One Map · BIG 행정경계'],['classification','Esri 연차 토지피복'],['thermal','Landsat 지표온도']];
