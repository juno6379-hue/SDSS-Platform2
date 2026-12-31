import { useEffect, useState } from 'react';
import type { FeatureCollection, MultiPolygon, Point, Polygon } from 'geojson';

export const SENTINEL_API = '/api/lcluc/banten-sentinel-explorer';
export type MapBounds = [number, number, number, number];
export type ProvinceLandCover = {
  region?: string;
  bounds?: MapBounds;
  colors?: Record<number, string>;
  years: Record<number, string>;
  optical?: Partial<Record<'sentinel-2' | 'landsat', Record<number, { preview: string; display_clear_pct: number; scene_count: number }>>>;
};
type ProvinceOpticalYear = {
  scene_count: number;
  held_scene_count?: number;
  quality_policy?: string;
  display_clear_pct: number;
  display_present_pct?: number;
  coverage_audit_valid_pct: number;
  batch_sha256: string;
  layers: Record<string, string>;
  scenes: { id: string; date: string; receipt_sha256?: string; stac_sha256?: string }[];
};
export type ProvinceOpticalSensor = 'sentinel-2' | 'landsat';
export type ProvinceOpticalDisplay = {
  region: string;
  coverage_scope?: 'partial_windows' | 'province_composite';
  preview_resolution_map_m: number;
  sensors: Partial<Record<ProvinceOpticalSensor, Record<number, ProvinceOpticalYear>>>;
  changes: Partial<Record<ProvinceOpticalSensor, Record<string, string>>>;
};
export async function readProvinceOptical(region: string, signal: AbortSignal) {
  const response = await fetch(`/api/lcluc/province-optical/${encodeURIComponent(region)}`, { signal });
  if (response.status === 404) return undefined;
  if (!response.ok) throw new Error('연차 위성영상 발행 목록 조회 실패');
  const data = await response.json() as ProvinceOpticalDisplay;
  if (data.region !== region) throw new Error('연차 위성영상 지역 불일치');
  return data;
}
export function readBantenLandCover(signal: AbortSignal) {
  return readProvinceLandCover('banten', signal);
}
export async function readProvinceLandCover(region: string, signal: AbortSignal) {
  const route = region === 'banten' ? '/api/lcluc/banten-province-display'
    : `/api/lcluc/province-display/${encodeURIComponent(region)}`;
  const data = await read<ProvinceLandCover>(route, signal);
  if ((region !== 'banten' || data.region != null) && data.region !== region) throw new Error('연차 지도 지역 불일치');
  const bounds = data.bounds;
  if (bounds && (!Array.isArray(bounds) || bounds.length !== 4 || !bounds.every(Number.isFinite)
    || bounds[0] >= bounds[2] || bounds[1] >= bounds[3])) throw new Error('연차 지도 표시 범위 오류');
  if (!data.years || typeof data.years !== 'object' || Array.isArray(data.years)
    || !Object.entries(data.years).every(([year, url]) => /^\d{4}$/.test(year) && url === `${route}/${year}`)) {
    throw new Error('연차 지도 발행 목록 오류');
  }
  return data;
}
export type LandCoverClass = { code: number; name: string; color: string };
export type ExplorerCase = {
  id: string;
  taxonomy_id: string;
  esri_display?: { colors: Record<number, string>; earlier: string; later: string } | null;
  source_kind: string;
  from_year: number;
  to_year: number;
  previews: Record<'earlier-preview' | 'later-preview' | 'change-preview', string>;
  assets: { id: string; href: string }[];
  report: {
    classes: LandCoverClass[];
    grid: { bounds_crs84: MapBounds };
    coverage: { common_valid_area_ha: number; common_valid_fraction: number };
    major_changes: { changed_area_ha: number; change_rate_pct: number };
    annual_stats: { code: number; from_area_ha: number; to_area_ha: number; net_ha: number }[];
    transition_matrix_ha: number[][];
    hotspot_count: number;
    zones: { id: string; name: string; major_changes: { changed_area_ha: number } }[];
  };
};
type Observation = { observed_on: string; scene: string; preview: string; bundle: string };
export type ExplorerImagery = {
  id: 'sentinel-2' | 'landsat' | 'disaster';
  region: string;
  title: string;
  attribution: string;
  scope: string;
  earlier: Observation;
  later: Observation;
};
export type AdminBoundary = {
  region: string;
  province_count: number;
  district_count: number;
  source: { label: string; uri: string; acquired_at: string; approved_for_project_statistics: boolean };
  geojson: FeatureCollection<Polygon | MultiPolygon, { level: 'province' | 'district'; name: string; province_id: string }>;
  province_labels: FeatureCollection<Point, { name: string; province_id: string }>;
};

async function read<T>(path: string, signal?: AbortSignal) {
  const res = await fetch(path, { signal });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json() as Promise<T>;
}

export function readAdminBoundary() {
  return read<AdminBoundary>('/api/lcluc/boundaries');
}

export function useLclucExplorer(enabled: boolean, region: string, from: number, to: number, refresh: number) {
  const key = `${region}/${from}/${to}/${refresh}`;
  const [result, setResult] = useState<{ key: string; detail?: ExplorerCase; status: string }>();
  const [imagery, setImagery] = useState<ExplorerImagery[]>([]);

  useEffect(() => {
    if (!enabled) return;
    const abort = new AbortController();
    read<{ series: ExplorerImagery[] }>('/api/lcluc/imagery', abort.signal)
      .then(data => { if (!abort.signal.aborted) setImagery(data.series); })
      .catch(() => { if (!abort.signal.aborted) setImagery([]); });
    return () => abort.abort();
  }, [enabled]);

  useEffect(() => {
    if (!enabled || from >= to) return;
    const abort = new AbortController();
    const query = new URLSearchParams({ region, from_year: String(from), to_year: String(to) });
    async function loadPair() {
      const data = await read<{ cases: { id: string; source_kind: string }[] }>(`/api/lcluc/selection?${query}`, abort.signal);
      const selected = data.cases.find(item => item.source_kind !== 'synthetic_fixture');
      const detail = selected && /^[0-9a-f]{64}$/.test(selected.id)
        ? await read<ExplorerCase>('/api/lcluc/cases/' + selected.id, abort.signal)
        : undefined;
      if (!abort.signal.aborted) {
        setResult({ key, detail, status: detail ? '연차 비교 결과 조회 완료' : '선택한 지역·연도의 토지피복 비교 자료 미등록' });
      }
    }
    loadPair().catch(error => {
      if (!abort.signal.aborted) setResult({ key, status: `비교 자료 조회 실패 (${error.message})` });
    });
    return () => abort.abort();
  }, [enabled, region, from, to, key]);

  const current = enabled && result?.key === key ? result : undefined;
  return {
    detail: current?.detail,
    status: from >= to ? '종료 연도를 시작 연도보다 늦게 선택하세요.' : current?.status ?? '연차 자료 조회 중',
    imagery,
  };
}

export const ha = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 });
