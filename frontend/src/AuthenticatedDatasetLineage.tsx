import {useEffect,useRef,useState} from 'react';
import type {AuthorizedLineage} from './catalogRegistry';

export default function AuthenticatedDatasetLineage({readLineage,datasetId}:{
  readLineage:(id:string,signal?:AbortSignal)=>Promise<AuthorizedLineage>; datasetId:string;
}) {
  const [result,setResult]=useState<AuthorizedLineage>();
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const current=useRef<AbortController|null>(null);
  useEffect(()=>()=>current.current?.abort(),[]);

  async function read() {
    current.current?.abort();
    const controller=new AbortController();
    current.current=controller;
    setBusy(true);
    setError('');
    setResult(undefined);
    try {
      const proof=await readLineage(datasetId,controller.signal);
      if (!controller.signal.aborted) setResult(proof);
    } catch (reason) {
      if (!controller.signal.aborted) setError(reason instanceof Error?reason.message:'기관 계보 조회 실패');
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  return <section aria-label="기관 Dataset 계보">
    <button type="button" disabled={busy} onClick={()=>void read()}>{busy?'기관 Dataset 계보 읽는 중…':'기관 Dataset 계보 조회'}</button>
    {error&&<p role="alert">{error}</p>}
    {result&&<div aria-live="polite">
      <p>등록 노드 SHA-256 <code>{result.node.sha256}</code> · 상위 연결 {result.ancestors.length}개</p>
      {result.ancestors.length>0&&<ul>{result.ancestors.map(node=><li key={node.kind+':'+node.nodeKey}>
        {node.kind} · {node.nodeKey}
      </li>)}</ul>}
    </div>}
  </section>;
}
