import {useCallback,useEffect,useMemo,useRef,useState} from 'react';
import {API_BASE} from './api';
import {catalogMetrics,uniqueCatalogDatasets} from './catalogReferenceAdapter';
import type {CatalogDataset} from './catalogReferenceAdapter';
import {diagnosticRecord} from './inputDiagnosticsAdapter';

export function checkCatalogSnapshot(value:unknown):CatalogDataset[] {
  const data=diagnosticRecord(value), summary=diagnosticRecord(data.summary);
  const mismatch=()=>new Error('기관 카탈로그 응답이 일부 누락되거나 집계와 일치하지 않습니다.');
  if (data.schema!=='sdss-institution-dataset-catalog/1'||data.scope!=='AUTHORIZED_INSTITUTION'
    ||data.complete!==true||!Array.isArray(data.items)) throw mismatch();
  const rows=uniqueCatalogDatasets(data.items), metrics=catalogMetrics(rows);
  if (rows.length!==data.items.length||metrics.total!==summary.total||metrics.publicCount!==summary.public
    ||metrics.restrictedCount!==summary.restricted||metrics.providerCount!==summary.providers
    ||metrics.checkedCount!==summary.quality_checked||metrics.unknownAccessCount!==summary.unclassified_access
    ||(metrics.latestRegisteredAt||null)!==summary.latest_registered_at
    ||Object.entries(metrics.qualityCounts).some(([key,count])=>diagnosticRecord(summary.quality_counts)[key]!==count)
    ||Object.entries(metrics.accessCounts).some(([key,count])=>diagnosticRecord(summary.access_counts)[key]!==count)) {
    throw mismatch();
  }
  return rows;
}

type CatalogStatus='idle'|'loading'|'ready'|'error';
type State={status:CatalogStatus;rows?:CatalogDataset[];error?:string};
type LineageNode={kind:string;nodeKey:string;sha256:string};
export type AuthorizedLineage={node:LineageNode;ancestors:LineageNode[]};

function lineageNode(value:unknown):LineageNode {
  const record=diagnosticRecord(value);
  if (typeof record.kind!=='string'||!['dataset','model','job','result'].includes(record.kind)
    ||typeof record.node_key!=='string'||!/^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,159}$/.test(record.node_key)
    ||typeof record.sha256!=='string'||!/^[a-f0-9]{64}$/.test(record.sha256)) {
    throw new Error('기관 계보 응답의 노드와 해시를 확인할 수 없습니다.');
  }
  return {kind:record.kind,nodeKey:record.node_key,sha256:record.sha256};
}

export type CatalogRegistry = ReturnType<typeof useCatalogRegistry>;

export function useCatalogRegistry(legacyRows?:Record<string,unknown>[],legacyError?:string) {
  const [state,setState]=useState<State>({status:'idle'});
  const token=useRef('');
  const authorization=useCallback(() => token.current ? 'Bearer '+token.current : '',[]);
  const request=useRef<AbortController|null>(null);
  const legacy=useMemo(()=>!legacyError&&legacyRows ? uniqueCatalogDatasets(legacyRows) : [],[legacyRows,legacyError]);

  useEffect(()=>()=>{request.current?.abort();token.current='';},[]);

  async function load() {
    request.current?.abort();
    const controller=new AbortController();
    request.current=controller;
    setState({status:'loading'});
    try {
      const reply=await fetch(API_BASE+'/storage/catalog',{
        signal:AbortSignal.any([controller.signal,AbortSignal.timeout(20000)]),cache:'no-store',headers:{Authorization:'Bearer '+token.current},
      });
      if (reply.status===401||reply.status===403) throw new Error('기관 카탈로그 조회 권한이 확인되지 않았습니다.');
      if (!reply.ok) throw new Error('기관 카탈로그 응답을 확인할 수 없습니다.');
      const rows=checkCatalogSnapshot(await reply.json());
      if (!controller.signal.aborted) setState({status:'ready',rows});
    } catch (reason) {
      if (!controller.signal.aborted) setState({status:'error',error:reason instanceof Error?reason.message:'기관 카탈로그 조회 실패'});
    }
  }

  function connect(credential:string) {
    if (!credential.trim()) return;
    token.current=credential.trim();
    void load();
  }

  function refresh() {
    if(token.current) void load();
  }

  function disconnect() {
    request.current?.abort();
    token.current='';
    setState({status:'idle'});
  }

  async function readLineage(id:string,signal?:AbortSignal):Promise<AuthorizedLineage> {
    const credential=token.current;
    if (state.status!=='ready'||!credential||!state.rows?.some(row=>row.id===id)
      ||!/^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,159}$/.test(id)) throw new Error('현재 기관 목록의 Dataset ID를 확인하세요.');
    const reply=await fetch(`${API_BASE}/lineage/dataset/${encodeURIComponent(id)}`,{
      signal:signal ? AbortSignal.any([signal,AbortSignal.timeout(20000)]) : AbortSignal.timeout(20000),
      cache:'no-store',headers:{Authorization:`Bearer ${credential}`},
    });
    if (!reply.ok||credential!==token.current) throw new Error('기관 계보 조회 권한 또는 저장소 연결을 확인할 수 없습니다.');
    const data=diagnosticRecord(await reply.json()),node=lineageNode(data.node);
    if (node.kind!=='dataset'||node.nodeKey!==id||!Array.isArray(data.ancestors)) {
      throw new Error('선택한 Dataset과 기관 계보 응답이 일치하지 않습니다.');
    }
    return {node,ancestors:data.ancestors.map(lineageNode)};
  }

  if (state.status==='idle') {
    return {rows:legacy,error:legacyError,status:state.status,scope:'legacy' as const,
      connect,refresh,disconnect,readLineage,authorization,registered:Boolean(legacyRows&&!legacyError)};
  }
  return {rows:state.rows??[],error:state.error,status:state.status,scope:'organization' as const,
    connect,refresh,disconnect,readLineage,authorization,registered:state.status==='ready'};
}
