import { useEffect, useRef, useState } from 'react';
import type { Geometry } from 'geojson';
import type { MapBounds } from './lclucExplorerData';

export type Hotspot = { rank: number; changed_area_ha: number; common_valid_area_ha: number; rate_pct: number; geometry: Geometry };
export type ProvinceComparison = {
  from_year: number;
  to_year: number;
  grid_resolution_m: number;
  boundary_area_ha: number;
  common_valid_area_ha: number;
  changed_area_ha: number;
  change_rate_pct: number | null;
  classes: { code: number; name: string }[];
  transition_matrix_ha: number[][];
  annual: { year: number; thematic_valid_pct: number }[];
  annual_area: { year: number; areas_ha: Record<number, number>; thematic_valid_pct: number }[];
  spatial: { preview: string; bounds: MapBounds; changed_grid_cells: number; visual_grid_m: number; hotspots: Hotspot[] } | null;
  recalculation?: { status: 'DIFFERS_FROM_PUBLISHED'; changed_area_ha: number };
};
type Report = { id: string; assets: Record<'html' | 'json' | 'csv', string> };
type OpticalAudit = {
  year: number; six_band_present_pct: number;
  sentinel_clear_pct?: number; landsat_clear_pct?: number;
  eligible_pct?: number;
};
type EsriTile = { tile?: string; uri: string; sha256?: string };
type Collection = {
  esri_years: { year: number; thematic_valid_pct: number; uri?: string; sha256?: string; sources?: EsriTile[] }[];
  sentinel_assets?: number; sentinel_scenes?: number; sentinel_status?: string;
  landsat_assets?: number; landsat_scenes?: number;
  optical_qa?: Partial<Record<'sentinel-2' | 'landsat', OpticalAudit[]>>;
};
type Operation = 'comparison' | 'analysis' | 'reports';

type Province = 'banten' | 'west_java';

export function useProvinceComparison(region: Province | undefined, fromYear: number, toYear: number) {
  const label = region === 'west_java' ? '서자바주' : '반텐주';
  const endpoint = region === 'west_java' ? '/api/lcluc/west-java-province/' : '/api/lcluc/banten-province-';
  const key = region ? `${region}/${fromYear}/${toYear}` : '';
  const [command, setCommand] = useState<{ key: string; operation: Operation }>();
  const seen = useRef<typeof command>(undefined);
  const [collection, setCollection] = useState<{ region: Province; data: Collection }>();
  const [result, setResult] = useState<{ key: string; comparison?: ProvinceComparison; report?: Report; status: string }>();
  // Abort obsolete selections and retain an earlier audited result while generating its report.
  useEffect(() => {
    if (!key || fromYear >= toYear) return;
    const abort = new AbortController();
    const operation = command?.key === key && seen.current !== command ? command.operation : 'comparison';
    seen.current = command;
    const query = new URLSearchParams({ from_year: String(fromYear), to_year: String(toYear) });
    const post = operation !== 'comparison';
    const path = endpoint + operation + (post ? '' : `?${query}`);
    setResult(previous => ({ ...(previous?.key === key ? previous : undefined), key,
      status: operation === 'analysis' && region === 'banten' ? `${label} 전체 10m 원본을 재계산 중입니다.`
        : operation === 'reports' ? `${label} 전역 리포트를 생성 중입니다.` : `${label} 전역 비교 자료 조회 중입니다.` }));
    void fetch(path, {
      signal: abort.signal,
      ...(post ? { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ from_year: fromYear, to_year: toYear }) } : {}),
    }).then(async response => {
      if (!response.ok) {
        const detail = await response.json();
        throw new Error(['BANTEN_PROVINCE_YEARS_NOT_READY', 'WEST_JAVA_STATISTICS_UNAVAILABLE'].includes(detail.detail)
          ? `선택한 두 연도의 ${label} 전역 통계가 준비되지 않았습니다.`
          : detail.detail === 'BANTEN_ANALYSIS_ALREADY_RUNNING' ? `${label} 전역 분석이 이미 실행 중입니다.` : `${label} 전역 자료 검증에 실패했습니다.`);
      }
      const data = await response.json();
      if (abort.signal.aborted) return;
      const analysis = data as ProvinceComparison;
      const changed = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 });
      setResult(previous => operation === 'reports'
        ? { key, comparison: previous?.key === key ? previous.comparison : undefined, report: data as Report,
          status: `${label} 전역 리포트를 생성했습니다.` }
        : { key, comparison: analysis, status: analysis.recalculation
          ? `기존 검산 결과는 ${changed.format(analysis.changed_area_ha)}ha, 현재 환경의 재계산 값은 ${changed.format(analysis.recalculation.changed_area_ha)}ha입니다.`
          : `${label} 전역 분석 결과를 확인했습니다.` });
    }).catch(error => {
      if (!abort.signal.aborted) setResult(previous => ({
        ...(previous?.key === key ? previous : undefined), key, status: error.message,
      }));
    });
    return () => abort.abort();
  }, [key, fromYear, toYear, command, endpoint, label, region]);
  useEffect(() => {
    if (!region) return;
    const selected = region;
    const abort = new AbortController();
    function load() {
      void fetch(endpoint + 'collection', { signal: abort.signal })
        .then(async response => {
          if (!response.ok) return;
          const data = await response.json() as Collection;
          if (!abort.signal.aborted) setCollection({ region: selected, data });
        }).catch(() => {});
    }
    load();
    const poll = window.setInterval(load, 60000);
    return () => { window.clearInterval(poll); abort.abort(); };
  }, [region, endpoint]);
  const current = result?.key === key ? result : undefined;
  return { ...current, collection: collection?.region === region ? collection?.data : undefined,
    perform: (operation: Operation) => setCommand({ key, operation }) };
}
