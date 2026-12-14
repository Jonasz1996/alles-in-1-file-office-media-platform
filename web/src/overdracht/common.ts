// Gedeeld door de pagina Overdracht en de publieke pagina /o/<token> (plugin overdracht,
// docs/overdracht.md): de typen van de API, uploaden met tus en kleine hulpjes.

import { ApiError } from "../api";
import { type SendChunk, type TusApi, type UploadStorage, uploadFile, xhrSend } from "../upload";
import { EncryptedFile, type Manifest, RangeBlob, storedName } from "./e2e";

export const API = "/api/v1/overdracht";
const TUS = { "Tus-Resumable": "1.0.0" };

export interface TransferFile {
  id: string;
  path: string;
  size: number;
  mime: string | null;
}

export interface LogEntry {
  at: string;
  event: "open" | "download" | "zip" | "resume" | "upload" | "password";
  name: string | null;
  size: number | null;
  counted: boolean;
  ip: string;
  user_agent: string;
  via: "web" | "direct" | "curl" | "sftp" | "smb" | "ftp" | "nfs";
  link: string | null;
}

export interface TransferLink {
  id: string;
  url: string;
  label: string;
  max_downloads: number | null;
  downloads: number;
  created_at: string;
}

export interface Transfer {
  id: string;
  kind: "send" | "receive";
  url: string;
  title: string;
  message: string;
  folder_id: string | null;
  has_password: boolean;
  expires_at: string | null;
  max_downloads: number | null;
  downloads: number;
  max_files: number | null;
  max_bytes: number | null;
  delete_files: boolean;
  notify: boolean;
  created_at: string;
  ended_at: string | null;
  state: "open" | "expired" | "used_up" | "ended" | "waiting";
  e2e: boolean;
  e2e_meta: string | null;
  allowed_ips: string;
  available_from: string | null;
  rate_kbps: number | null;
  nas: { login: string; password: string | null; paths: Record<string, string> } | null;
  links?: TransferLink[];
  file_count: number;
  total_bytes: number;
  last_event: string | null;
  owner_name: string | null;
  files?: TransferFile[];
  log?: LogEntry[];
}

export interface PublicInfo {
  kind: "send" | "receive";
  title: string;
  message: string;
  owner_name: string;
  expires_at: string | null;
  downloads_left: number | null;
  files: TransferFile[];
  total_bytes: number;
  files_left: number | null;
  bytes_left: number | null;
  e2e: boolean;
  e2e_meta: string | null;
  recipient: string | null;
}

export function tusMeta(values: Record<string, string>): string {
  return Object.entries(values)
    .map(([k, v]) => `${k} ${btoa(String.fromCharCode(...new TextEncoder().encode(v)))}`)
    .join(",");
}

/** Het pad van een bestand binnen een gekozen map ("Vakantie/dag 1/foto.jpg" → "Vakantie/dag 1"). */
export function dirOf(file: File): string {
  const rel = (file as File & { webkitRelativePath?: string }).webkitRelativePath ?? "";
  const i = rel.lastIndexOf("/");
  return i > 0 ? rel.slice(0, i) : "";
}

/** Absoluut adres van een link, om te delen. */
export function absolute(url: string): string {
  return new URL(url, window.location.origin).toString();
}

export async function copy(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

/**
 * Een tus-client die "klaar" zegt zodra de server alle bytes heeft (een link krijgt geen id van
 * het bestand terug). create: maakt de upload aan; status/cancel volgen de Location.
 */
export function tusClient(opts: {
  token: () => string | null;
  refresh: () => Promise<unknown>;
  create: (name: string, size: number, meta: Record<string, string>) => Promise<Response>;
  raw: (url: string, init: RequestInit) => Promise<Response>;
}): TusApi & { send: SendChunk } {
  const lengths = new Map<string, number>();
  return {
    get accessToken() {
      return opts.token();
    },
    refresh: opts.refresh,
    async tusCreate(_parent, name, size, meta) {
      const res = await opts.create(name, size, meta ?? {});
      const url = res.headers.get("Location");
      if (!url) throw new ApiError(res.status, "Geen Location in het antwoord");
      lengths.set(url, size);
      return { url, nodeId: size === 0 ? "klaar" : null };
    },
    async tusStatus(url) {
      const res = await opts.raw(url, { method: "HEAD", headers: TUS });
      const offset = Number(res.headers.get("Upload-Offset") ?? 0);
      return { offset, nodeId: offset >= (lengths.get(url) ?? Infinity) ? "klaar" : null };
    },
    async tusCancel(url) {
      await opts.raw(url, { method: "DELETE", headers: TUS });
    },
    send: async (url, offset, chunk, token, onProgress, signal) => {
      const result = await xhrSend(url, offset, chunk, token, onProgress, signal);
      const done = result.offset >= (lengths.get(url) ?? Infinity);
      return { offset: result.offset, nodeId: done ? "klaar" : result.nodeId };
    },
  };
}

/** Bestanden na elkaar uploaden; progress krijgt (naam, fractie van alles). */
export async function uploadAll(
  client: TusApi & { send: SendChunk },
  files: File[],
  progress: (name: string, fraction: number) => void,
  key: string,
  signal?: AbortSignal,
): Promise<void> {
  const total = files.reduce((n, f) => n + f.size, 0) || 1;
  let done = 0;
  for (const file of files) {
    const dir = dirOf(file);
    const meta: Record<string, string> = { lastmodified: String(file.lastModified) };
    if (dir) meta.path = dir;
    await uploadFile(
      client,
      `${key}/${dir}`,
      file,
      (f) => progress(file.name, (done + f * file.size) / total),
      { send: client.send, meta, signal },
    );
    done += file.size;
  }
  progress("", 1);
}

/** Geen hervatten na herladen: elke poging versleutelt met een nieuwe willekeurige kop. */
const NO_STORAGE: UploadStorage = { getItem: () => null, setItem: () => {}, removeItem: () => {} };

/**
 * Bestanden versleuteld uploaden (eind-tot-eind): elk krijgt een willekeurige opslagnaam; de
 * echte naam, het pad en de grootte komen in de lijst die de aanroeper versleuteld bewaart.
 */
export async function uploadEncrypted(
  client: TusApi & { send: SendChunk },
  files: File[],
  key: CryptoKey,
  progress: (name: string, fraction: number) => void,
  prefix: string,
  signal?: AbortSignal,
): Promise<Manifest> {
  const total = files.reduce((n, f) => n + f.size, 0) || 1;
  const manifest: Manifest = {};
  let done = 0;
  const send: SendChunk = async (url, offset, chunk, token, onProgress, sig) => {
    const real = chunk instanceof RangeBlob ? await chunk.source.bytes(chunk.from, chunk.to) : chunk;
    return client.send(url, offset, real, token, onProgress, sig);
  };
  for (const file of files) {
    const name = storedName();
    const enc = new EncryptedFile(file, key, name);
    const dir = dirOf(file);
    await uploadFile(client, `${prefix}/e2e`, enc as unknown as File, (f) => progress(file.name, (done + f * file.size) / total), {
      send,
      storage: NO_STORAGE,
      meta: { lastmodified: String(file.lastModified) },
      signal,
    });
    manifest[name] = { path: dir ? `${dir}/${file.name}` : file.name, size: file.size, type: file.type };
    done += file.size;
  }
  progress("", 1);
  return manifest;
}

export { TUS };
