// De aanroepen van Inzichten (api/app/routers/insights.py, docs/inzichten.md).

import { api } from "../api";

const API = "/api/v1/insights";

export type Unit = "count" | "bytes" | "pct" | "hours" | "km" | "m" | "s" | "bpm" | "load";
export type Chart = "kpi" | "line" | "area" | "bar" | "hbar" | "donut" | "table";
export type BucketUnit = "minute" | "hour" | "day" | "week" | "month";
/** De periodes die je kiest (uren terug vanaf nu). */
export const PERIODS: readonly { key: string; hours: number | null }[] = [
  { key: "h1", hours: 1 },
  { key: "h6", hours: 6 },
  { key: "h24", hours: 24 },
  { key: "d7", hours: 24 * 7 },
  { key: "d30", hours: 24 * 30 },
  { key: "d90", hours: 24 * 90 },
  { key: "y1", hours: 24 * 365 },
];

export const CHARTS: readonly Chart[] = ["kpi", "line", "area", "bar", "hbar", "donut", "table"];

export interface FieldDef {
  key: string;
  label: string;
  label_en: string;
  unit?: Unit | null;
}

export interface SourceDef {
  key: string;
  label: string;
  label_en: string;
  admin: boolean;
  all_time: boolean;
  per_user: boolean;
  measures: FieldDef[];
  dims: FieldDef[];
  /** Alleen bij een eigen bestand (bron "file:<id>"): of er datums zijn, en of het ingekort is. */
  time?: boolean;
  truncated?: boolean;
}

/** Een eigen CSV- of Excel-bestand als bron (api/app/insights/datasets.py). */
export const FILE_PREFIX = "file:";

export interface Query {
  source: string;
  measure: string;
  group?: string | null;
  bucket?: "auto" | BucketUnit;
  split?: string | null;
  hours?: number | null;
  filters?: Record<string, string[]>;
  user_id?: string | null;
  limit?: number;
  compare?: boolean;
}

export interface Point {
  key: string;
  series: string | null;
  value: number;
}

export interface Result {
  unit: Unit;
  rows: Point[];
  total: number | null;
  previous: number | null;
  bucket: BucketUnit | null;
}

export interface QueryError {
  code: string;
  message: string;
}

export interface Tile {
  id: string;
  title: string;
  chart: Chart;
  query: Query;
  x: number;
  y: number;
  w: number;
  h: number;
  own_period?: boolean;
}

export interface Filters {
  hours: number | null;
  user_id: string | null;
}

export interface DashboardSummary {
  id: string;
  name: string;
  standard: boolean;
  shared: boolean;
  mine: boolean;
}

export interface Dashboard extends DashboardSummary {
  tiles: Tile[];
  filters: Filters;
}

export interface DashboardIn {
  name: string;
  tiles?: Tile[];
  filters?: Filters;
  shared?: boolean;
  copy_of?: string;
}

export interface Rule {
  id: string;
  name: string;
  metric: string;
  how: "avg" | "max" | "min";
  op: ">" | "<";
  threshold: number;
  minutes: number;
  enabled: boolean;
}

export interface Firing {
  rule: string;
  name: string;
  metric: string;
  node: string;
  value: number;
  since: string;
}

export interface Alerts {
  rules: Rule[];
  firing: Firing[];
}

export const insightsApi = {
  alerts: () => api.request<Alerts>("GET", `${API}/alerts`),
  saveAlerts: (rules: Rule[]) => api.request<Alerts>("PUT", `${API}/alerts`, { rules }),
  sources: () => api.request<SourceDef[]>("GET", `${API}/sources`),
  fileSource: (nodeId: string) =>
    api.request<SourceDef>("GET", `${API}/file-sources/${encodeURIComponent(nodeId)}`),
  fromFile: (nodeId: string) =>
    api.request<Dashboard>("POST", `${API}/dashboards/from-file`, { node_id: nodeId }),
  queries: (queries: Query[]) =>
    api.request<{ results: (Result | QueryError)[] }>("POST", `${API}/queries`, { queries }),
  dashboards: () => api.request<DashboardSummary[]>("GET", `${API}/dashboards`),
  dashboard: (id: string) => api.request<Dashboard>("GET", `${API}/dashboards/${encodeURIComponent(id)}`),
  create: (d: DashboardIn) => api.request<Dashboard>("POST", `${API}/dashboards`, d),
  save: (id: string, d: DashboardIn) =>
    api.request<Dashboard>("PUT", `${API}/dashboards/${encodeURIComponent(id)}`, d),
  remove: (id: string) => api.request<void>("DELETE", `${API}/dashboards/${encodeURIComponent(id)}`),
};

export function isError(r: Result | QueryError | undefined): r is QueryError {
  return !!r && "code" in r;
}

/** Een tegel als CSV (puntkomma, zoals Excel in België en Nederland het verwacht). */
export function toCsv(
  result: Result,
  labels: { key: string; series: string; value: string },
  comma = true,
): string {
  const num = (v: number) => (comma ? String(v).replace(".", ",") : String(v));
  const cell = (v: string) => (/[";\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
  const split = result.rows.some((r) => r.series != null);
  const head = split ? [labels.key, labels.series, labels.value] : [labels.key, labels.value];
  const lines = [head.map(cell).join(";")];
  if (!result.rows.length && result.total != null) lines.push([labels.value, num(result.total)].map(cell).join(";"));
  for (const r of result.rows) {
    const row = split ? [r.key, r.series ?? "", num(r.value)] : [r.key, num(r.value)];
    lines.push(row.map(cell).join(";"));
  }
  return `\ufeff${lines.join("\r\n")}\r\n`;
}
