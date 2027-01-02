import {emptyCatalogFilters} from './catalogReferenceAdapter.ts';
import type {CatalogFilters} from './catalogReferenceAdapter.ts';
import {firstGroupProvinces} from './provinces.ts';
export const catalogInsights=[{step:26,slug:'inputs',title:'GeoAI 모델 입력자료 확인',icon:'data'},{step:27,slug:'terms',title:'다운로드 전 이용조건 확인',icon:'lock'},{step:28,slug:'metadata',title:'메타데이터·품질 검토',icon:'shield'},{step:29,slug:'toolbox',title:'GeoAI Toolbox로 전환',icon:'cube'},{step:30,slug:'webgis',title:'WebGIS 공간범위 연계',icon:'map'}];
export type AppRoute={step:number;dataset:string;model:string;tab:string;spatial?:string;spatialPreset?:{operation:'class-area'|'cross-tab';a:string;b?:string}};
export const COMMON_RESULT_STEP = 31;
export const LCLUC_POSTPROCESS_STEP = 32;
export const GEE_WORKSPACE_STEP = 33;
const postprocessPath = 'toolbox/lcluc/postprocess';
const models=['lcluc','climate','carbon','biodiversity','coastal','flood'];
const tabs=['input','result','evidence','history'];
function spatialResult(step:number,value:string|null|undefined){return [7,14,19,20].includes(step)&&value&&/^webgis-[a-f0-9]{32}$/.test(value)?value:undefined;}
function webgisPreset(step:number, params:URLSearchParams):AppRoute['spatialPreset']{
  const operation=params.get('spatialOp'), a=params.get('a'), b=params.get('b');
  if(step!==14||!a||!/^esri-202[0-5]$/.test(a))return undefined;
  if(operation==='class-area'&&!b)return {operation,a};
  if(operation==='cross-tab'&&b&&/^esri-202[0-5]$/.test(b)&&a<b)return {operation,a,b};
  return undefined;
}
export function routeHash(route:AppRoute){const path=route.step===0?'dashboard':route.step===1?'catalog':route.step===GEE_WORKSPACE_STEP?'catalog/gee':route.step===COMMON_RESULT_STEP?'reports/results':route.step===LCLUC_POSTPROCESS_STEP?postprocessPath:catalogInsights.find(r=>r.step===route.step)?`catalog/insights/${catalogInsights.find(r=>r.step===route.step)!.slug}`:`view/${route.step}`;const p=new URLSearchParams();const spatial=spatialResult(route.step,route.spatial);if(spatial)p.set('spatial',spatial);if(route.step===14&&route.spatialPreset){p.set('spatialOp',route.spatialPreset.operation);p.set('a',route.spatialPreset.a);if(route.spatialPreset.b)p.set('b',route.spatialPreset.b);}if(route.dataset&&(route.step===1||(route.step>=26&&route.step<=30)))p.set('dataset',route.dataset);if(route.step===24){p.set('model',models.includes(route.model)?route.model:'lcluc');p.set('tab',tabs.includes(route.tab)?route.tab:'input');}return '#/'+path+(p.size?'?'+p:'');}
export function parseRoute(hash:string):AppRoute{const fallback={step:1,dataset:'',model:'lcluc',tab:'input'};if(!hash||hash==='#'||hash==='#/')return {...fallback,step:0};try{const [path,query='']=hash.replace(/^#\//,'').split('?');let step=path==='dashboard'?0:path==='catalog'?1:path==='catalog/gee'?GEE_WORKSPACE_STEP:path==='reports/results'?COMMON_RESULT_STEP:path===postprocessPath?LCLUC_POSTPROCESS_STEP:catalogInsights.find(r=>path===`catalog/insights/${r.slug}`)?.step;if(step===undefined&&/^view\/\d+$/.test(path)){const n=Number(path.split('/')[1]);if(n>=0&&n<=25)step=n;}if(step===undefined)return fallback;const p=new URLSearchParams(query);const id=(step===COMMON_RESULT_STEP||step===GEE_WORKSPACE_STEP)?'':p.get('dataset')||'';const spatial=spatialResult(step,p.get('spatial')),spatialPreset=webgisPreset(step,p);return {step,...(spatial?{spatial}:{}),...(spatialPreset?{spatialPreset}:{}),dataset:id.length<=256&&!/[\x00-\x1f]/.test(id)?id:'',model:models.includes(p.get('model')||'')?p.get('model')!:'lcluc',tab:tabs.includes(p.get('tab')||'')?p.get('tab')!:'input'};}catch{return fallback;}}
export type CatalogSession={draft:CatalogFilters;filters:CatalogFilters;selected:string[]};
export const catalogSessionKey='greenblue.catalog.navigation.v1';
export function appHistoryDepth(value:unknown):number{if(!value||typeof value!=='object')return 0;const row=value as Record<string,unknown>;return row.sdssNavigation==='greenblue.navigation.v1'&&typeof row.sdssDepth==='number'&&Number.isSafeInteger(row.sdssDepth)&&row.sdssDepth>=0&&row.sdssDepth<100000?row.sdssDepth:0;}
export function appHistoryState(depth:number){return {sdssNavigation:'greenblue.navigation.v1',sdssDepth:Number.isSafeInteger(depth)&&depth>=0&&depth<100000?depth:0};}
export function navigationResponseCurrent(startGeneration:number,currentGeneration:number,startRoute:string,currentRoute:string){return startGeneration===currentGeneration&&startRoute===currentRoute;}
export function insightDatasetId(explicit:string,selected:string[],available:string[]){if(explicit&&available.includes(explicit))return explicit;const valid=[...new Set(selected)].filter(id=>available.includes(id));return valid.length===1?valid[0]:'';}
export function sanitizeCatalogSession(value:unknown):CatalogSession{const v=value&&typeof value==='object'?value as Record<string,unknown>:{};const filter=(value:unknown):CatalogFilters=>{const r=value&&typeof value==='object'?value as Record<string,unknown>:{};return Object.fromEntries(Object.entries(emptyCatalogFilters).map(([k,def])=>[k,Array.isArray(def)?Array.isArray(r[k])?(r[k] as unknown[]).filter(x=>typeof x==='string'&&x.length<=256).slice(0,20):[]:typeof r[k]==='string'?(r[k] as string).slice(0,500):def])) as CatalogFilters;};return {draft:filter(v.draft),filters:filter(v.filters),selected:Array.isArray(v.selected)?[...new Set(v.selected.filter((x):x is string=>typeof x==='string'&&x.length<=256))].slice(0,500):[]};}
export function readCatalogSession():CatalogSession{try{return sanitizeCatalogSession(JSON.parse(sessionStorage.getItem(catalogSessionKey)||'null'));}catch{return sanitizeCatalogSession(null);}}
export function saveCatalogSession(value:CatalogSession){try{sessionStorage.setItem(catalogSessionKey,JSON.stringify(sanitizeCatalogSession(value)));}catch{/* 저장이 차단되어도 현재 화면의 검색은 유지한다. */}}
export type InsightSession={model:string;region:string};
export const insightSessionKey='greenblue.catalog.insights.v1';
let insightMemory:InsightSession={model:'lcluc',region:''};
export function sanitizeInsightSession(value:unknown):InsightSession{const row=value&&typeof value==='object'?value as Record<string,unknown>:{};return {model:typeof row.model==='string'&&models.includes(row.model)?row.model:'lcluc',region:typeof row.region==='string'&&firstGroupProvinces.some(p=>p.id===row.region)?row.region:''};}
export function readInsightSession():InsightSession{try{const raw=sessionStorage.getItem(insightSessionKey);return raw===null?{...insightMemory}:sanitizeInsightSession(JSON.parse(raw));}catch{return {...insightMemory};}}
export function saveInsightSession(value:InsightSession){insightMemory=sanitizeInsightSession(value);try{sessionStorage.setItem(insightSessionKey,JSON.stringify(insightMemory));}catch{/* 저장 차단 시에도 같은 앱 실행 중 화면 복귀를 지원한다. */}}
