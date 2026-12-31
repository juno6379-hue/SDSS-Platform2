import {useState} from 'react';
import {DashboardSidebar,DashboardIcon,ReferenceMap,ReferencePanel} from './DashboardReference';
import {catalogInsights,readInsightSession,saveInsightSession,sanitizeInsightSession} from './catalogNavigation';
import type {CatalogRegistry} from './catalogRegistry';
import {agents} from './PlatformShell';
import {firstGroupProvinces} from './provinces';
import AuthenticatedDatasetLineage from './AuthenticatedDatasetLineage';
import DatasetLineageDiagnostics from './DatasetLineageDiagnostics';
import './catalog-insights.css';
export function CatalogSubnav({step,onNavigate}:{step:number;onNavigate:(step:number)=>void}){return <nav className="ci-subnav" aria-label="데이터 카탈로그 세부 메뉴">{[{step:1,title:'데이터 검색'},...catalogInsights].map(item=><button key={item.step} aria-current={step===item.step?'page':undefined} className={step===item.step?'active':''} onClick={()=>onNavigate(item.step)}>{item.title}</button>)}</nav>;}
const known=(value:string)=>value||'미확인';

type Props = {
  step:number;
  datasetId:string;
  registry:CatalogRegistry;
  selected:string[];
  loading:boolean;
  onNavigate:(step:number)=>void;
  onDataset:(id:string)=>void;
  onBack:()=>void;
  onOpenModel:(id:string)=>void;
  onOpenProvince:(id:string)=>void;
};

export default function CatalogInsights({step,datasetId,registry,selected,loading,onNavigate,onDataset,onBack,onOpenModel,onOpenProvince}:Props) {
 const {rows,error}=registry;
 const organization=registry.scope==='organization';
 const data=rows.find(row=>row.id===datasetId);
 const basket=rows.filter(row=>selected.includes(row.id)||row.id===data?.id);
 const [insight,setInsight]=useState(readInsightSession);
 const {model}=insight;
 const datasetProvinces=firstGroupProvinces.filter(province=>data?.provinces.includes(province.name));
 const regions=datasetProvinces.length ? datasetProvinces : firstGroupProvinces;
 const region=regions.some(province=>province.id===insight.region) ? insight.region
   : datasetProvinces.length===1 ? datasetProvinces[0].id : '';
 function updateInsight(patch:Partial<typeof insight>){
   const next=sanitizeInsightSession({...insight,...patch});
   saveInsightSession(next);setInsight(next);
 }
 const setRegion=(id:string)=>{if(!id||regions.some(province=>province.id===id))updateInsight({region:id});};
 const title=catalogInsights.find(item=>item.step===step)!;
 const pending=registry.status==='loading'||(!organization&&loading&&!registry.registered);
 const metadata=data?[['데이터명',data.name],['제공기관',known(data.provider)],['기간',data.from||data.to?`${known(data.from)} – ${known(data.to)}`:'미확인'],['좌표계 (CRS)',known(data.crs)],['파일 형식',known(data.format)],['품질 상태',known(data.quality)],['버전',known(data.version)],['대상 주',data.provinces.join(' · ')||'미확인']]:[];
 const table=<div className="ci-table"><table><thead><tr><th>선택 / 데이터셋</th><th>유형</th><th>버전</th><th>품질</th><th>접근 분류</th><th>라이선스</th></tr></thead><tbody>{rows.map(r=><tr key={r.id} className={data?.id===r.id?'active':''}><td><button onClick={()=>onDataset(r.id)} aria-pressed={data?.id===r.id}>{r.name}</button></td><td>{known(r.type)}</td><td>{known(r.version)}</td><td>{known(r.quality)}</td><td>{known(r.access)}</td><td>{known(r.license)}</td></tr>)}</tbody></table>{!rows.length&&<p>{pending?'등록 데이터 조회 중…':error?'Registry 조회 실패 · 현재 메타데이터 미확인':'등록된 데이터셋 없음'}</p>}</div>;
 const map=<div className="ci-map"><ReferenceMap selected={region} onSelect={setRegion} onReset={()=>setRegion('')}/></div>;
 return <div className="dashboard-reference catalog-insights"><DashboardSidebar active={1} onNavigate={onNavigate}/><main className="db-main"><header className="ci-header"><div><p>DATA CATALOG / UTILIZATION INSIGHTS</p><h1>카탈로그 활용 인사이트 <span>| {title.title}</span></h1></div><button onClick={onBack}>← 이전 화면</button><button onClick={()=>onNavigate(1)}>카탈로그로</button></header><CatalogSubnav step={step} onNavigate={onNavigate}/><div className="ci-workflow">{catalogInsights.map((item,index)=><button key={item.step} className={step===item.step?'active':''} onClick={()=>onNavigate(item.step)}><b>{index+1}</b><DashboardIcon name={item.icon} size={24}/>{item.title}<span>›</span></button>)}</div><section className="ci-summary"><DashboardIcon name={title.icon} size={43}/><div><h2>{title.title}</h2><p>등록 메타데이터로 다음 작업을 검토합니다. 사용 권한, 입력 적합성, 과학적 승인은 각각 확인해야 합니다.</p></div><div><strong>{registry.registered?rows.length:'—'}</strong>등록 자료</div><div><strong>{basket.length}</strong>카탈로그 선택</div><div><strong>—</strong>실행 준비도 미검증</div></section>
 {error&&<p className="ci-note" role="alert">{organization?error:'기존 데이터셋 API에 연결할 수 없습니다. 기관 등록부는 카탈로그에서 연결하세요.'}</p>}
 <div className="ci-selection"><label>검토 데이터셋 <select aria-label="인사이트 검토 데이터셋" value={data?.id||''} onChange={e=>onDataset(e.target.value)}><option value="">데이터셋을 명시적으로 선택하세요</option>{rows.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label><span>{datasetId&&!data&&!pending?'선택한 데이터가 현재 Registry에 없습니다. 다른 자료를 선택하세요.':data?`데이터 ID: ${data.id}`:'선택 전에는 개별 데이터 조건을 판정하지 않습니다.'}</span></div>
 {step===26&&<><div className="ci-two"><ReferencePanel title="대상 지역 · 주 참조 경계" icon="map">{map}</ReferencePanel><ReferencePanel title="실제 입력자료 목록" icon="data"><div className="ci-input-list">{rows.map(r=><button key={r.id} onClick={()=>onDataset(r.id)} className={data?.id===r.id?'active':''}><DashboardIcon name="layers" size={27}/><span><b>{r.name}</b><small>{known(r.type)} · 버전 {known(r.version)}</small></span><em>적합성 미검증</em></button>)}{!rows.length&&<p>현재 입력자료 기록 미확인</p>}</div></ReferencePanel></div><ReferencePanel title="6개 모델별 입력 적합성 검토" icon="matrix"><div className="ci-table"><table><thead><tr><th>GeoAI 모델</th><th>검토 데이터</th><th>고정 버전·해시</th><th>모델 호환성</th><th>실행 준비도</th></tr></thead><tbody>{agents.map(a=><tr key={a.id}><th>{a.title}<small>{a.ko}</small></th><td>{data?.name||'선택 필요'}</td><td>{data?.version&&data.sha256?'기록 있음 · 계보 검사 필요':'미확인'}</td><td>모델별 입력 검증 필요</td><td>판정 보류</td></tr>)}</tbody></table></div></ReferencePanel></>}
 {step===27&&<><div className="ci-two"><ReferencePanel title="다운로드 전 확인 사항" icon="lock">{map}<p className="ci-note">공개 기저지도와 경계는 선택 데이터의 공개 라이선스·다운로드 허가를 증명하지 않습니다.</p></ReferencePanel><ReferencePanel title="이용조건 체크리스트" icon="shield"><div className="ci-checklist">{[['접근 분류 / 승인',data?.access],['라이선스',data?.license],['제공기관 / 출처 표기',data?.provider],['이용 범위 / 재배포 제한',''],['원본 최신성 / 갱신 주기','']].map(([label,value],i)=><div key={label}><b>{i+1}</b><span><strong>{label}</strong><small>{known(value||'')}</small></span><em>{value?'기록 확인 · 별도 검토 필요':'미확인'}</em></div>)}<p>SEE_COLLECTION_TERMS는 약관 확인 지시입니다. 공개·재배포 허가로 해석하지 않습니다.</p><button disabled>원본 다운로드 · 권한·약관 확인 필요</button></div></ReferencePanel></div><ReferencePanel title="등록된 이용조건 원문 값" icon="data">{table}</ReferencePanel></>}
 {step===28&&<>{data?<><div className="ci-metadata">{metadata.map(([label,value])=><article key={label}><DashboardIcon name="data" size={25}/><div><small>{label}</small><strong>{value}</strong></div></article>)}</div><div className="ci-two"><ReferencePanel title="공간 메타데이터 참조" icon="map">{map}</ReferencePanel><ReferencePanel title="메타데이터·품질 근거" icon="shield"><div className="ci-quality">{[['버전',data.version],['SHA-256',data.sha256],['CRS',data.crs],['품질 상태',data.quality],['접근 분류',data.access]].map(([label,value])=><div key={label}><b>{label}</b><span>{known(value)}</span></div>)}<p>명시 기록 유무와 실제 품질 검증은 다릅니다. 품질 점수·해상도·최신성은 원본 근거 미확인입니다.</p></div></ReferencePanel></div>{organization ? <AuthenticatedDatasetLineage key={data.id} datasetId={data.id} readLineage={registry.readLineage}/>
   : <DatasetLineageDiagnostics key={`${data.id}:${data.version}:${data.sha256}`}/>}</>:<div className="ci-empty">메타데이터·품질을 검토할 실제 데이터셋을 위에서 선택하세요.</div>}<ReferencePanel title="등록 자료 선택" icon="data">{table}</ReferencePanel></>}
 {step===29&&<><div className="ci-three"><ReferencePanel title="카탈로그 선택 자료" icon="data"><div className="ci-basket">{basket.length?basket.map(r=><button key={r.id} onClick={()=>onDataset(r.id)}><DashboardIcon name="layers"/>{r.name}<small>버전 {known(r.version)}</small></button>):<p>검색 목록에서 체크박스로 자료를 선택하세요.</p>}<button onClick={()=>onNavigate(1)}>자료 선택으로 돌아가기</button></div></ReferencePanel><ReferencePanel title="입력 호환성 사전 검토" icon="map">{map}<div className="ci-compat">좌표계 · 시간 · 해상도 · 품질 · 권한<br/><strong>자동 호환성 검사 미연결 · 준비도 판정 보류</strong></div></ReferencePanel><ReferencePanel title="분석 모델 선택" icon="cube"><div className="ci-models">{agents.map(a=><button key={a.id} onClick={()=>updateInsight({model:a.id})} className={model===a.id?'active':''}><input type="radio" readOnly checked={model===a.id} tabIndex={-1}/><span><b>{a.title}</b><small>{a.ko}</small></span><em>승인 확인 필요</em></button>)}</div></ReferencePanel></div><div className="ci-launch"><span>선택 데이터 {basket.length}건 · {agents.find(a=>a.id===model)?.title}<small>Workspace를 열어 입력을 검토합니다. 자료 자동 주입·작업 실행은 수행하지 않습니다.</small></span><button onClick={()=>onOpenModel(model)}>선택 모델 Workspace 열기 →</button></div></>}
 {step===30&&<><div className="ci-two ci-spatial"><ReferencePanel title="WebGIS 공간범위 연계" icon="map">{map}</ReferencePanel><ReferencePanel title="선택 데이터 공간 메타데이터" icon="layers"><div className="ci-quality">{[['데이터',data?.name],['대상 주',data?.provinces.join(' · ')],['좌표계',data?.crs],['공간 일치율',''],['해상도','']].map(([label,value])=><div key={label}><b>{label}</b><span>{known(value||'')}</span></div>)}<p>선택한 주의 참조 범위를 표시합니다. 개별 자료의 실제 촬영 범위와 공간 적합성은 별도 근거가 필요합니다.</p></div></ReferencePanel></div><ReferencePanel title="주 참조 범위 선택" icon="location"><div className="ci-regions">{regions.map(p=><button key={p.id} className={region===p.id?'active':''} onClick={()=>setRegion(p.id)}>{p.name}</button>)}</div><div className="ci-launch"><span>{regions.find(province=>province.id===region)?.name||'주를 선택하세요'}<small>선택한 주의 참조 범위로 WebGIS를 엽니다.</small></span><button disabled={!region} onClick={()=>onOpenProvince(region)}>선택 주 WebGIS 열기 →</button></div></ReferencePanel></>}
 <footer className="ci-footer"><button onClick={()=>onNavigate(1)}>← 데이터 카탈로그</button><span>선택·필터 유지 · 읽기 검토 · 승인·실행 별도</span><button onClick={()=>onNavigate(step===30?1:step+1)}>{step===30?'카탈로그로 돌아가기':'다음 검토 단계 →'}</button><details><summary>기존 관리 도구</summary><button onClick={()=>onNavigate(10)}>품질·정합 감사</button><button onClick={()=>onNavigate(28)}>메타데이터·계보</button><button onClick={()=>onNavigate(2)}>데이터 등록</button></details></footer></main></div>;
}
