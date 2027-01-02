import {diagnosticRecord, diagnosticText} from './inputDiagnosticsAdapter';
import type {CatalogDataset} from './catalogReferenceAdapter';
import type {ProvinceOpticalDisplay, ProvinceOpticalSensor} from './lclucExplorerData';

export type OverviewRow = Record<string, unknown>;

export function requiredRows(value: unknown, key: string): OverviewRow[] {
  const rows = diagnosticRecord(value)[key];
  if (!Array.isArray(rows) || rows.some(row => !row || typeof row !== 'object' || Array.isArray(row))) {
    throw new Error('응답 목록을 확인할 수 없습니다.');
  }
  return rows.map(diagnosticRecord);
}

export function latestObservation(datasets: CatalogDataset[]) {
  const dates = datasets.map(dataset => dataset.to || dataset.from)
    .filter(value => /^\d{4}(?:-\d{2}-\d{2})?$/.test(value) && Number.isFinite(Date.parse(value)));
  return dates.sort().at(-1);
}

export const dataCategories = ['위성영상', '기후', '토지/산림', '연안', '재난', '정책/계획', '미분류'];

export function datasetCategory(dataset: CatalogDataset) {
  const theme = dataset.theme.toLowerCase();
  if (/cckp|climate|기후/.test(theme)) return '기후';
  if (/토지|산림|land.cover|forest/.test(theme) && !/지표온도/.test(theme)) return '토지/산림';
  if (/연안|해양|coastal|ocean/.test(theme) || dataset.sourceId === 'big-coastline') return '연안';
  if (/홍수|가뭄|재난|risk|flood|drought/.test(theme)) return '재난';
  if (/정책|계획|plan|policy/.test(theme) || dataset.sourceId.startsWith('big-admin')) return '정책/계획';
  if (/위성|광학 합성|satellite/.test(dataset.type.toLowerCase())) return '위성영상';
  return '미분류';
}

const jobBuckets = [
  ['QUEUED', 'PENDING', 'CREATED', 'SUBMITTED', 'APPROVED', 'REGISTER_QUEUED'],
  ['RUNNING', 'CANCELLING', 'REGISTERING', 'PAUSE_REQUESTED'],
  ['COMPLETED', 'SUCCEEDED', 'STAGING_VALIDATED', 'REGISTERED_PRIVATE', 'QC_READY', 'VERIFIED_REAL', 'VERIFIED_STAGING'],
  ['BLOCKED', 'FAILED', 'CANCELLED', 'REJECTED', 'PAUSED', 'INTERRUPTED'],
];

export function jobCounts(rows: OverviewRow[]) {
  return jobBuckets.map(bucket => rows.filter(row => bucket.includes(String(row.status ?? row.state ?? '').toUpperCase())).length);
}

export function blockerLabels(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.map(diagnosticText).filter(Boolean);
}

export type OpticalOverview = Pick<ProvinceOpticalDisplay, 'coverage_scope'> & {
  sensors: Partial<Record<ProvinceOpticalSensor, Record<number, {display_clear_pct: number}>>>;
};

export function latestOptical(display: OpticalOverview | undefined, sensor: ProvinceOpticalSensor) {
  const years = Object.entries(display?.sensors?.[sensor] ?? {})
    .filter(([year, row]) => /^\d{4}$/.test(year) && row && Number.isFinite(row.display_clear_pct)
      && row.display_clear_pct >= 0 && row.display_clear_pct <= 100);
  return years.sort(([left], [right]) => right.localeCompare(left))[0];
}
