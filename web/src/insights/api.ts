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
}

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

export const insightsApi = {
  sources: () => api.request<SourceDef[]>("GET", `${API}/sources`),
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
