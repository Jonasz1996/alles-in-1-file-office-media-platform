// Taken (plugin taken, docs/taken.md): de types en verzoeken van api/app/routers/taken.py.
// Lijsten zijn agenda's met taken (VTODO), dus wat hier verandert, zien Tasks.org en
// Thunderbird bij hun volgende synchronisatie.

import { api } from "../api";

export const API = "/api/v1/taken";

export interface Person {
  id: string;
  name: string;
}

export interface Step {
  id: string;
  title: string;
  done: boolean;
  etag: string;
}

export interface TaskFile {
  name: string;
  /** Een bestand in Bestanden (Taken/<lijst>) */
  node_id: string | null;
  /** Of een link uit een andere app (bv. een mail in To Do) */
  url: string | null;
  mime: string | null;
}

export interface Task {
  id: string;
  list_id: string;
  etag: string;
  title: string;
  note: string;
  done: boolean;
  completed_at: string | null;
  important: boolean;
  /** "2026-12-08" */
  due: string | null;
  /** "14:30" als de vervaldag een tijd heeft (uit een andere app) */
  due_time: string | null;
  reminder: string | null;
  /** Een RRULE zonder "RRULE:", bv. "FREQ=WEEKLY;BYDAY=MO" */
  repeat: string | null;
  categories: string[];
  steps: Step[];
  files: TaskFile[];
  assignee: Person | null;
  myday: boolean;
  created_at: string | null;
  order: number | null;
  writable: boolean;
}

export interface TaskList {
  id: string;
  name: string;
  color: string | null;
  group: string | null;
  open: number;
  total: number;
  permission: "owner" | "write" | "read";
  owner_name: string | null;
  is_default: boolean;
  /** Ook een agenda met afspraken: weghalen kan alleen in de agenda */
  calendar: boolean;
}

export type Smart = "important" | "planned" | "assigned" | "all" | "completed";
export type Sort = "custom" | "important" | "due" | "myday" | "title" | "created";

export interface Prefs {
  smart: Record<Smart, boolean>;
  new_on_top: boolean;
  starred_on_top: boolean;
  myday_due_today: boolean;
  confirm_delete: boolean;
  hide_empty_smart: boolean;
  /** Per weergave (myday, important, ... of een lijst-id) */
  sort: Record<string, Sort>;
  hide_done: Record<string, boolean>;
}

export type View = "myday" | "important" | "planned" | "assigned" | "all" | "completed" | "list";

export interface Overview {
  today: string;
  me: Person;
  lists: TaskList[];
  default_list: string;
  counts: Record<Exclude<View, "list">, number>;
  prefs: Prefs;
  groups: string[];
}

export interface Suggestions {
  earlier: Task[];
  overdue: Task[];
  today: Task[];
  upcoming: Task[];
  recent: Task[];
}

export interface ImportResult {
  lists: number;
  tasks: number;
  steps: number;
  updated: number;
  skipped: number;
  files: number;
}

export interface MsState {
  state: "idle" | "waiting" | "running" | "done" | "error";
  user_code: string | null;
  verification_uri: string | null;
  expires_at: string | null;
  interval: number | null;
  progress: { lists?: number; tasks?: number; written?: number } | null;
  result: ImportResult | null;
  error: string | null;
  /** De code van de fout (web/src/i18n/errors/taken.ts); error is de Nederlandse tekst */
  error_code?: string | null;
}

export interface NewTask {
  title: string;
  list_id?: string | null;
  note?: string | null;
  important?: boolean;
  myday?: boolean;
  due?: string | null;
  reminder?: string | null;
  repeat?: string | null;
  categories?: string[] | null;
}

/** Wat je aan een taak wijzigt; null haalt iets weg (vervaldatum, herinnering, herhaling). */
export interface TaskChange {
  title?: string;
  note?: string;
  important?: boolean;
  myday?: boolean;
  due?: string | null;
  reminder?: string | null;
  repeat?: string | null;
  categories?: string[];
  assignee?: string | null;
}

export function overview(): Promise<Overview> {
  return api.request<Overview>("GET", `${API}/overview`);
}

export function tasks(view: View, list?: string | null, q = ""): Promise<Task[]> {
  const p = new URLSearchParams({ view });
  if (list) p.set("list", list);
  if (q.trim()) p.set("q", q.trim());
  return api.request<Task[]>("GET", `${API}/tasks?${p}`);
}

export function getTask(id: string): Promise<Task> {
  return api.request<Task>("GET", `${API}/tasks/${id}`);
}

export function createTask(body: NewTask): Promise<Task> {
  return api.request<Task>("POST", `${API}/tasks`, body);
}

export function updateTask(id: string, change: TaskChange): Promise<Task> {
  return api.request<Task>("PATCH", `${API}/tasks/${id}`, change);
}

/** Afvinken; een herhalende taak geeft ook de nieuwe voor de volgende keer (next). */
export function setDone(id: string, done: boolean): Promise<{ task: Task; next: Task | null }> {
  return api.request("POST", `${API}/tasks/${id}/done`, { done });
}

export function moveTask(id: string, listId: string): Promise<Task> {
  return api.request<Task>("POST", `${API}/tasks/${id}/move`, { list_id: listId });
}

export function copyTask(id: string, listId: string): Promise<Task> {
  return api.request<Task>("POST", `${API}/tasks/${id}/copy`, { list_id: listId });
}

export function deleteTask(id: string): Promise<void> {
  return api.request<void>("DELETE", `${API}/tasks/${id}`);
}

export function addStep(id: string, title: string): Promise<Task> {
  return api.request<Task>("POST", `${API}/tasks/${id}/steps`, { title });
}

export function editStep(id: string, step: string, change: { title?: string; done?: boolean }): Promise<Task> {
  return api.request<Task>("PATCH", `${API}/tasks/${id}/steps/${step}`, change);
}

export function deleteStep(id: string, step: string): Promise<Task> {
  return api.request<Task>("DELETE", `${API}/tasks/${id}/steps/${step}`);
}

/** Een stap wordt een eigen taak; geeft die nieuwe taak. */
export function promoteStep(id: string, step: string): Promise<Task> {
  return api.request<Task>("POST", `${API}/tasks/${id}/steps/${step}/promote`);
}

export function orderSteps(id: string, ids: string[]): Promise<Task> {
  return api.request<Task>("PUT", `${API}/tasks/${id}/steps/order`, { ids });
}

export function orderList(listId: string, ids: string[]): Promise<void> {
  return api.request<void>("PUT", `${API}/lists/${listId}/order`, { ids });
}

export async function addFile(id: string, file: File): Promise<Task> {
  const res = await api.rawRequest(`${API}/tasks/${id}/files?name=${encodeURIComponent(file.name)}`, {
    method: "POST",
    body: file,
    headers: { "Content-Type": file.type || "application/octet-stream" },
  });
  return (await res.json()) as Task;
}

export function removeFile(id: string, node: string): Promise<Task> {
  return api.request<Task>("DELETE", `${API}/tasks/${id}/files/${node}`);
}

export function suggestions(): Promise<Suggestions> {
  return api.request<Suggestions>("GET", `${API}/suggestions`);
}

export function createList(name: string, color?: string | null, group?: string | null): Promise<TaskList> {
  return api.request<TaskList>("POST", `${API}/lists`, { name, color: color || null, group: group || null });
}

export function editList(id: string, change: { name?: string; color?: string; group?: string | null }): Promise<TaskList> {
  return api.request<TaskList>("PATCH", `${API}/lists/${id}`, change);
}

export function deleteList(id: string): Promise<void> {
  return api.request<void>("DELETE", `${API}/lists/${id}`);
}

export function duplicateList(id: string): Promise<TaskList> {
  return api.request<TaskList>("POST", `${API}/lists/${id}/duplicate`);
}

export function members(id: string): Promise<Person[]> {
  return api.request<Person[]>("GET", `${API}/lists/${id}/members`);
}

export function editPrefs(change: Partial<Omit<Prefs, "sort" | "hide_done">> & { view?: string; sort?: Sort; hide_done?: boolean }): Promise<Prefs> {
  return api.request<Prefs>("PATCH", `${API}/prefs`, change);
}

export function importFile(data: string, name: string, listId?: string | null): Promise<ImportResult> {
  return api.request<ImportResult>("POST", `${API}/import`, { data, name, list_id: listId || null });
}

export function msStart(): Promise<MsState> {
  return api.request<MsState>("POST", `${API}/import/microsoft`);
}

export function msPoll(): Promise<MsState> {
  return api.request<MsState>("GET", `${API}/import/microsoft`);
}

export function msStop(): Promise<void> {
  return api.request<void>("DELETE", `${API}/import/microsoft`);
}

/** Een bestand (export of bijlage) met het token ophalen en bewaren. */
export async function download(path: string, name: string): Promise<void> {
  const res = await api.rawRequest(path);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Een bijlage in een nieuw tabblad openen (afbeeldingen, pdf); de rest wordt een download. */
export async function openFile(task: Task, file: TaskFile): Promise<void> {
  if (!file.node_id) return;
  const path = `${API}/tasks/${task.id}/files/${file.node_id}`;
  const inline = !!file.mime && /^(image\/|application\/pdf$|text\/plain$)/.test(file.mime);
  if (!inline) return download(path, file.name);
  const win = window.open("", "_blank");
  const res = await api.rawRequest(`${path}?inline=true`);
  const url = URL.createObjectURL(await res.blob());
  if (win) win.location.href = url;
  else window.location.href = url;
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
