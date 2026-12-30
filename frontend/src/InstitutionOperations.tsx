import {useEffect,useRef,useState} from 'react';
import {opsRequest,opsList,validOpsJob,validApproval,validRelease,validSource,resultReviewHash} from './institutionOpsClient';
import type {OpsJob,JobApproval,ReleaseRow,SourceRow,OpsList} from './institutionOpsClient';
import './institution-operations.css';
const message=(error:unknown)=>error instanceof Error?error.message:'운영 응답 미확인';
const terminal=new Set(['SUCCEEDED','FAILED','CANCELLED','BLOCKED']);

export function InstitutionJobs(){
 const [jobs,setJobs]=useState<OpsList<OpsJob,'jobs'>>();const [approvals,setApprovals]=useState<OpsList<JobApproval,'approvals'>>();
 // 운영 토큰은 컴포넌트 메모리에만 존재한다. URL·저장소·로그·상위 상태로 전달하지 않는다.
 const [token,setToken]=useState('');const [approval,setApproval]=useState('');const [error,setError]=useState('');const [notice,setNotice]=useState('');const [busy,setBusy]=useState(false);const [refresh,setRefresh]=useState(0);const mounted=useRef(false);const writing=useRef(false);const epoch=useRef(0);
 useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;epoch.current++;};},[]);
 useEffect(()=>{const controller=new AbortController();let timer:ReturnType<typeof setTimeout>;const generation=++epoch.current;
  async function read(){try{const [j,a]=await Promise.all([opsRequest('/jobs',{signal:controller.signal}),opsRequest('/jobs/approvals',{signal:controller.signal})]);const jobData=opsList<OpsJob,'jobs'>(j,'jobs',validOpsJob);const approvalData=opsList<JobApproval,'approvals'>(a,'approvals',validApproval);if(!controller.signal.aborted&&generation===epoch.current){setJobs(jobData);setApprovals(approvalData);setError('');}}catch(e){if(!controller.signal.aborted&&generation===epoch.current){setJobs(undefined);setApprovals(undefined);setError(message(e));}}finally{if(!controller.signal.aborted)timer=setTimeout(()=>void read(),5000);}}
  void read();return()=>{controller.abort();clearTimeout(timer);};},[refresh]);
 async function action(path:string,body:unknown){if(writing.current)return;writing.current=true;setBusy(true);setError('');setNotice('');epoch.current++;
  try{const data=await opsRequest(path,{token,body}) as {job:unknown};if(!validOpsJob(data.job))throw Error('JOB_RESPONSE_INVALID');const returned=data.job as OpsJob;if(path==='/jobs'&&returned.approval_id!==(body as {approval_id:string}).approval_id)throw Error('JOB_APPROVAL_MISMATCH');if(path!=='/jobs'&&path!=='/jobs/'+returned.id+'/cancel')throw Error('JOB_ID_MISMATCH');if(mounted.current){setNotice(`서버 접수 확인: ${(data.job as OpsJob).id} · ${(data.job as OpsJob).state}`);setToken('');}}
  catch(e){if(mounted.current)setError(message(e));}finally{writing.current=false;if(mounted.current){setBusy(false);setRefresh(x=>x+1);}}}
 return <section className="panel institution-ops" data-testid="institution-jobs"><div className="section-title"><h2>기관 승인 작업</h2><button className="secondary" disabled={busy} onClick={()=>setRefresh(x=>x+1)}>운영 작업 새로고침</button></div><p className="muted">서버의 유효한 사전 승인만 제출합니다. 제출은 과학검증·기관공개승인이 아니며 worker 실행 상태는 서버 응답으로 확인합니다. 5초마다 조회합니다.</p>
 <p role="status" data-testid="ops-jobs-state">{jobs?.status||'미확인'} · {jobs?.blockers?.join(' · ')}</p>{error&&<p role="alert" className="error">{error}</p>}{notice&&<p role="status" className="notice">{notice}</p>}
 <label>운영 Bearer 토큰 (현재 화면 메모리만 사용)<input data-testid="ops-token" type="password" autoComplete="off" value={token} onChange={e=>setToken(e.target.value)} spellCheck={false}/></label><button className="secondary" onClick={()=>setToken('')}>입력 토큰 지우기</button>
 <label>서버 승인 목록<select data-testid="ops-approval" value={approval} disabled={busy} onChange={e=>setApproval(e.target.value)}><option value="">사전 승인 선택</option>{approvals?.approvals.map(a=><option key={a.approval_id} value={a.approval_id}>{a.approval_id} · {a.provider}/{a.operation} · {a.model.name} {a.model.version} · 유효기한 {a.eligible_until}</option>)}</select></label><p>{approvals?.blockers?.join(' · ')}</p>
 <button data-testid="ops-submit" disabled={busy||!token.trim()||!approvals?.approvals.some(a=>a.approval_id===approval)} onClick={()=>void action('/jobs',{approval_id:approval})}>선택 승인으로 작업 제출</button>
 {!jobs?.jobs.length&&<p className="empty">{jobs?'저장된 기관 작업 없음':'운영 작업 조회 대기·실패 · 이전 상태 미표시'}</p>}
 {jobs?.jobs.map(j=><article key={j.id} data-testid="ops-job"><h3>{j.provider} · {j.operation}</h3><p>{j.id} · {j.state} · {j.progress}%</p><progress max={100} value={j.progress} aria-label={`${j.id} 진행률`}/><p>모델 {j.model.name} / {j.model.version} · SHA <code>{j.model.artifact_sha256}</code></p><p>취소 요청 {j.cancel_requested?'접수됨 (완료 상태와 별도)':'없음'} · {j.updated_at}</p><p>{j.blockers.join(' · ')}</p><p>결과 패키지 SHA <code>{j.package_sha256||'미생성'}</code></p>{j.result_id&&<a data-testid="ops-result-link" href={resultReviewHash(j.result_id)}>같은 결과 상세·검토 보기</a>}<div><button className="secondary" data-testid="ops-cancel" disabled={busy||!token.trim()||j.cancel_requested||terminal.has(j.state)} onClick={()=>void action('/jobs/'+j.id+'/cancel',{})}>작업 취소 요청</button></div></article>)}
 </section>;
}

export function ModelReleases(){const [data,setData]=useState<OpsList<ReleaseRow,'models'>>();const [error,setError]=useState('');const [refresh,setRefresh]=useState(0);
 useEffect(()=>{const controller=new AbortController();setData(undefined);setError('');opsRequest('/model-releases',{signal:controller.signal}).then(v=>{const d=opsList<ReleaseRow,'models'>(v,'models',validRelease);if(!controller.signal.aborted)setData(d);}).catch(e=>{if(!controller.signal.aborted)setError(message(e));});return()=>controller.abort();},[refresh]);
 return <section className="panel institution-ops" data-testid="model-releases"><div className="section-title"><h2>운영 모델 버전·활성·롤백 이력</h2><button className="secondary" onClick={()=>setRefresh(x=>x+1)}>버전·readiness 조회</button></div><p>조회 전용입니다. 모델 등록·활성·롤백 쓰기 승인은 별도 운영 절차입니다. 실행 전 서버가 증거와 gate를 다시 검증합니다.</p>{error&&<p className="error" role="alert">{error}</p>}<p data-testid="release-status">{data?.status||'미확인'} · {data?.blockers?.join(' · ')}</p>{data&&!data.models.length&&<p>등록된 운영 버전 없음</p>}{data?.models.map(m=><article key={m.model}><h3>{m.model}</h3><p>활성 버전 {m.active_version??'미지정'} · revision {m.active_revision??'미제공'} · 실행 readiness {m.execution_ready===true?'ACTIVE_VERIFIED':m.execution_ready===false?'BLOCKED':'서버 상세 미제공'}</p><p>{m.blockers?.join(' · ')}</p><ul>{m.versions.map(v=><li key={v.version}>{v.version} · manifest <code>{v.manifest_sha}</code></li>)}</ul><details><summary>활성·롤백 이력 (서버 최신순)</summary>{m.history.length?m.history.map(h=><p key={h.revision}>revision {h.revision} · {h.action} · {h.previous_version??'없음'} → {h.version} · {h.approver||'미기록'} · {h.created_at||''} · 승인 SHA <code>{h.approval_sha||'미기록'}</code></p>):<p>활성·롤백 이력 없음</p>}</details></article>)}</section>;
}
export function InstitutionSources({catalogDetail = false}: {catalogDetail?: boolean} = {}) {
 const [data,setData]=useState<OpsList<SourceRow,'sources'>>();const [error,setError]=useState('');const [refresh,setRefresh]=useState(0);
 const [readAt,setReadAt]=useState('');
 useEffect(()=>{const controller=new AbortController();setData(undefined);setError('');setReadAt('');opsRequest('/institution-sources',{signal:controller.signal}).then(v=>{const d=opsList<SourceRow,'sources'>(v,'sources',validSource);if(!controller.signal.aborted){setData(d);setReadAt(new Date().toISOString());}}).catch(e=>{if(!controller.signal.aborted)setError(message(e));});return()=>controller.abort();},[refresh]);
 const localTime = (value: string) => new Date(value).toLocaleString('ko-KR', {timeZone:'Asia/Seoul', hour12:false}) + ' KST';
 const sourceDetail = (source: SourceRow & {verified_at?: unknown; blockers?: unknown}) => {
  const verified = typeof source.verified_at==='string' && Number.isFinite(Date.parse(source.verified_at)) ? source.verified_at : '';
  const blockers = Array.isArray(source.blockers) ? source.blockers.filter(value=>typeof value==='string' && /^[A-Z0-9_:-]{1,160}$/.test(value)) : [];
  return <div className="dc-source-check">기관 검증 시각 {verified ? <time dateTime={verified}>{localTime(verified)}</time> : '미확인'}{source.publication_gate==='BLOCKED' && (blockers.length ? ` · 차단 사유 ${blockers.join(', ')}` : ' · 차단 사유 미제공')}</div>;
 };
 return <section className="panel institution-ops" data-testid="institution-sources"><div className="section-title"><h2>기관 수집·검증 인계 요약</h2><button className="secondary" onClick={()=>setRefresh(x=>x+1)}>기관 자료 상태 조회</button></div><p>로컬 증거 검증과 기관 공개 승인은 별도입니다. 비공개 본문·권한·실시간 수집 완료를 추정하지 않습니다.</p>{error&&<p className="error" role="alert">{error}</p>}{!data&&!error&&<p>조회 중…</p>}
  {catalogDetail && readAt && <p>목록 조회 시각 <time dateTime={readAt}>{localTime(readAt)}</time></p>}
  {catalogDetail && data?.sources.length===0 && <p>등록된 기관 연계 상태가 없습니다.</p>}
  <ul>{data?.sources.map(s=><li key={s.source_id}><strong>{s.source_id}</strong> · 증거 {s.verification} · 공개 승인 {s.publication_gate} · 공개 검색 {s.public_search_enabled?'서버 허용':'차단'}
   {catalogDetail && sourceDetail(s)}
  </li>)}</ul>
 </section>;
}
