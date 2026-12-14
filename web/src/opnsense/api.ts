// OPNsense (plugin opnsense): de API (app/routers/opnsense.py) en wat de pagina uitrekent.
import { api, type FileNode } from "../api";

export const API = "/api/v1/opnsense";

export interface Status {
  configured: boolean;
  url: string;
  verify_tls: boolean;
  interval_hours: number;
  keep: number;
  last_run_at: string | null;
  last_ok_at: string | null;
  last_error: string | null;
  last_error_code: string | null;
  next_run_at: string | null;
  count: number;
  hostname: string;
}

export type Source = "auto" | "manual" | "import";

export interface Version {
  id: string;
  created_at: string;
  source: Source;
  hostname: string;
  revision_at: string | null;
  revision_user: string;
  revision_desc: string;
  size: number;
  note: string;
  pinned: boolean;
}

export interface Taken {
  version: Version;
  new: boolean;
}

export interface Diff {
  from: Version | null;
  to: Version;
  lines: string[];
  cut: boolean;
  added: number;
  removed: number;
}

export interface RestoreOptions {
  url: string;
  verify_tls: boolean;
  api: { possible: boolean; code?: string; reason?: string };
}

export interface RestoreIn {
  method: "api" | "login";
  reboot: boolean;
  keep_console: boolean;
  url?: string;
  username?: string;
  password?: string;
  verify_tls?: boolean;
}

const one = (id: string) => `${API}/versions/${encodeURIComponent(id)}`;

export const getStatus = () => api.request<Status>("GET", `${API}/status`);
export const testConnection = () => api.request<{ ok: boolean }>("POST", `${API}/test`);
export const backupNow = () => api.request<Taken>("POST", `${API}/backup`);
export const listVersions = () => api.request<{ items: Version[] }>("GET", `${API}/versions`);
export const changeVersion = (id: string, body: { note?: string; pinned?: boolean }) =>
  api.request<Version>("PATCH", one(id), body);
export const removeVersion = (id: string) => api.request<void>("DELETE", one(id));
export const getDiff = (id: string) => api.request<Diff>("GET", `${one(id)}/diff`);
export const restoreOptions = (id: string) => api.request<RestoreOptions>("GET", `${one(id)}/restore`);
export const restore = (id: string, body: RestoreIn) =>
  api.request<{ message: string }>("POST", `${one(id)}/restore`, body);
export const toFiles = (id: string, password: string) =>
  api.request<FileNode>("POST", `${one(id)}/bestanden`, { password });
export const importNode = (fileId: string, password: string, note: string) =>
  api.request<Taken>("POST", `${API}/import/bestand`, { file_id: fileId, password, note });

export async function importFile(file: File, password: string, note: string): Promise<Taken> {
  const form = new FormData();
  form.append("file", file);
  form.append("password", password);
  form.append("note", note);
  const res = await api.rawRequest(`${API}/import`, { method: "POST", body: form });
  return (await res.json()) as Taken;
}

/** De bestandsnaam uit Content-Disposition (zoals OPNsense ze noemt). */
export function fileNameOf(header: string | null, fallback = "config.xml"): string {
  const m = /filename="?([^";]+)"?/i.exec(header ?? "");
  return m ? m[1] : fallback;
}

/** Een versie bewaren op de computer: gewoon, of versleuteld (met wachtwoord). */
export async function download(id: string, password?: string): Promise<void> {
  const res = password
    ? await api.rawRequest(`${one(id)}/download`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      })
    : await api.rawRequest(`${one(id)}/download`);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = fileNameOf(res.headers.get("content-disposition"));
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Hoe een regel van de diff eruitziet. */
export function lineKind(line: string): "add" | "del" | "hunk" | "file" | "same" {
  if (line.startsWith("+++") || line.startsWith("---")) return "file";
  if (line.startsWith("@@")) return "hunk";
  if (line.startsWith("+")) return "add";
  if (line.startsWith("-")) return "del";
  return "same";
}
