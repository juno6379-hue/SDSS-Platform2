import {useEffect, useState} from 'react';
import type {Picture} from './WebGISMap';

export const geeCoverageLegend = [
  {label: '유효 관측', color: '#287f72'},
  {label: 'QA 공백', color: '#edb445'},
  {label: '물리 관측 공백', color: '#7b8ca0'},
  {label: '새 유효 관측 (보완 후)', color: '#1a5fc9'},
];

export function useGeeCoverageOverlay(authorization: string, selection: string) {
  const [state, setState] = useState<{key: string; authorization: string; picture?: Picture; error?: string}>();
  useEffect(() => {
    const match = /^(2021|2022|2025)-(before|after)$/.exec(selection);
    if (!authorization || !match) return;
    const controller = new AbortController();
    let url = '';
    const request = (url: string) => fetch(url, {
      headers: {Authorization: authorization}, cache: 'no-store',
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]),
    });
    const load = async () => {
      const root = '/api/v1/datahub/gee/banten/sentinel-2';
      const [, year, stage] = match;
      const report = await request(root + '/coverage/' + year);
      if (!report.ok) throw new Error();
      const value = await report.json();
      if (value.year !== Number(year) || !/^gee-gap-result-[a-f0-9]{64}$/.test(value.result_id)) throw new Error();
      const reply = await request(root + '/audits/' + value.result_id + '/artifacts/map-' + stage);
      if (!reply.ok || reply.headers.get('X-Source-SHA256') !== value.artifacts[stage].sha256) throw new Error();
      const bounds = JSON.parse(reply.headers.get('X-Map-Bounds') || 'null');
      if (!Array.isArray(bounds) || bounds.length !== 4 || !bounds.every(Number.isFinite)
          || bounds[0] >= bounds[2] || bounds[1] >= bounds[3]) throw new Error();
      const blob = await reply.blob();
      if (controller.signal.aborted) return;
      url = URL.createObjectURL(blob);
      setState({key: selection, authorization, picture: {url, bounds: bounds as Picture['bounds']}});
    };
    void load().catch(() => {
      if (!controller.signal.aborted) setState({key: selection, authorization, error: '검증 지도 레이어를 불러올 수 없습니다.'});
    });
    return () => {controller.abort(); if (url) URL.revokeObjectURL(url);};
  }, [authorization, selection]);

  return authorization && state?.authorization === authorization && state.key === selection ? state : undefined;
}
