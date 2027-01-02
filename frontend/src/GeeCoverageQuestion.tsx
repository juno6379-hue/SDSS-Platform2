import {useEffect, useState} from 'react';
import BantenCoverageAudit from './BantenCoverageAudit';

const examples = {
  ko: '반텐 2022년 Sentinel-2 유효 피복률과 공백 변화는?',
  id: 'Berapa perubahan cakupan dan celah Sentinel-2 Banten 2022?',
  en: 'How did valid Sentinel-2 coverage and gaps change in Banten in 2022?',
} as const;
type Locale = keyof typeof examples;
type Answer = {title: string; summary: string; limitation: string; result: {
  year: 2021 | 2022 | 2025; result_id: string; recipe: string; boundary_sha256: string;
  baseline_dataset_id: string; before: {gap_cells: number}; after: {gap_cells: number};
}};

export default function GeeCoverageQuestion({authorization}: {authorization: string}) {
  const [locale, setLocale] = useState<Locale>('ko');
  const [question, setQuestion] = useState<string>(examples.ko);
  const [request, setRequest] = useState<{locale: Locale; question: string}>();
  const [answer, setAnswer] = useState<Answer>();
  const [status, setStatus] = useState('');
  useEffect(() => {
    setAnswer(undefined);
    setStatus('');
    if (!request) return;
    const controller = new AbortController();
    setStatus('검증 결과를 조회하고 있습니다.');
    fetch('/api/v1/datahub/gee/coverage/query', {
      method: 'POST', headers: {Authorization: authorization, 'Content-Type': 'application/json'},
      body: JSON.stringify(request), cache: 'no-store',
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]),
    }).then(async response => {
      if (controller.signal.aborted) return;
      if (response.status === 422) {
        setStatus('반텐 Sentinel-2의 유효 피복률 또는 공백을 2021·2022·2025년 중 하나로 질문해 주세요.');
        return;
      }
      if (!response.ok) throw new Error();
      const value: Answer = await response.json();
      if (!controller.signal.aborted) {setAnswer(value); setStatus('');}
    }).catch(() => {
      if (!controller.signal.aborted) setStatus('기관 저장소에서 검증된 결과를 확인할 수 없습니다.');
    });
    return () => controller.abort();
  }, [authorization, request]);

  return <details className="panel gee-crosslinks">
    <summary>GIS 근거 조회 · 반텐 Sentinel-2 피복률</summary>
    <form className="gee-form" onSubmit={event => {event.preventDefault(); setRequest({locale, question: question.trim()});}}>
      <label>질의 언어 <select value={locale} onChange={event => {
        const value = event.target.value as Locale;
        setLocale(value); setQuestion(examples[value]); setRequest(undefined);
      }}><option value="ko">한국어</option><option value="id">Bahasa Indonesia</option><option value="en">English</option></select></label>
      <label>피복률 질문 <input value={question} maxLength={300} required onChange={event => setQuestion(event.target.value)}/></label>
      <button disabled={question.trim().length < 5}>검증 수치 조회</button>
    </form>
    {status && <p role="status">{status}</p>}
    {answer && <section aria-label="GEE GIS 질의 결과"><h3>{answer.title}</h3><p>{answer.summary}</p><p>{answer.limitation}</p>
      <dl className="gee-meta"><dt>결과 ID</dt><dd>{answer.result.result_id}</dd><dt>처리 버전</dt><dd>{answer.result.recipe}</dd>
        <dt>기준 자료</dt><dd>{answer.result.baseline_dataset_id}</dd><dt>One Map 경계 SHA-256</dt><dd>{answer.result.boundary_sha256}</dd></dl>
      <BantenCoverageAudit key={answer.result.result_id} authorization={authorization} initialYear={answer.result.year} expectedResultId={answer.result.result_id}/>
    </section>}
  </details>;
}
