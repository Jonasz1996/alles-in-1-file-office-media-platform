// Printers (plugin printserver, docs/printserver.md): de API (app/routers/printserver.py) en wat de
// pagina uitrekent (zonder React, zodat de tests het rechtstreeks nagaan).
import { api } from "../api";

export const API = "/api/v1/printserver";
export const ADMIN = "/api/v1/admin/printserver";

export interface Urls {
  ipp: string;
  ipps: string;
  smb: string;
  lpd: string;
  raw: string;
}

export interface PrinterView {
  name: string;
  info: string;
  location: string;
  state: string;
  state_message: string;
  jobs: number;
  needs_login: boolean;
  may_print: boolean;
  default: boolean;
  color: boolean | null;
  duplex: boolean | null;
  urls: Urls;
}

export interface PrintersView {
  host: string;
  running: boolean;
  cups: boolean;
  printers: PrinterView[];
}

export interface Job {
  id: number;
  name: string;
  printer: string;
  state: string;
  user: string;
  created: string | null;
  size_kb: number;
  pages: number;
  mine: boolean;
}

export type Access = "lan" | "users" | "chosen";
export const MEDIA = [
  "iso_a4_210x297mm",
  "na_letter_8.5x11in",
  "iso_a5_148x210mm",
  "iso_a3_297x420mm",
  "na_legal_8.5x14in",
] as const;
export const SIDES = ["one-sided", "two-sided-long-edge", "two-sided-short-edge"] as const;
export const COLOR = ["auto", "color", "monochrome"] as const;
export const RAW_PORTS = [9100, 9101, 9102, 9103, 9104, 9105, 9106, 9107, 9108, 9109] as const;

/** Een printer zoals Beheer hem bewaart (config.Printer in de API). */
export interface Printer {
  name: string;
  info: string;
  location: string;
  uri: string;
  driver: string;
  ipp: boolean;
  lpd: boolean;
  raw_port: number | null;
  smb: boolean;
  announce: boolean;
  access: Access;
  users: string[];
  groups: string[];
  defaults: { media: string; sides: string; color: string };
  default: boolean;
}

export interface Named {
  id: string;
  name: string;
  email: string;
}

export interface Status {
  running: boolean;
  cups: boolean;
  cups_error: string;
  listening: Record<string, number>;
  listen_errors: Record<string, string>;
  printer_errors: Record<string, string>;
  reconciled_at: number;
  socket: string;
  host: string;
  tls: boolean;
}

export interface AdminView {
  printers: Printer[];
  status: Status;
  users: Named[];
  groups: Named[];
}

export interface Driver {
  driver: string;
  make: string;
  model: string;
  lang: string;
}

export interface Found {
  name: string;
  uri: string;
  make: string;
  driverless: boolean;
  kind: string;
}

export interface Probe {
  reachable: boolean;
  make: string;
  driverless: boolean;
  formats: string[];
  message: string;
}

/** De soort driver in het formulier; "ppd" en "upload" hebben er een naam bij. */
export type DriverKind = "everywhere" | "ppd" | "upload" | "generic-ps" | "generic-pcl" | "raw";

export function driverKind(driver: string): DriverKind {
  if (driver.startsWith("ppd:")) return "ppd";
  if (driver.startsWith("upload:")) return "upload";
  if (driver === "generic-ps" || driver === "generic-pcl" || driver === "raw") return driver;
  return "everywhere";
}

/** Zonder driver (IPP Everywhere) kan alleen met een IPP-adres (zoals de API nagaat). */
export function everywhereFits(uri: string): boolean {
  return /^ipps?:\/\//i.test(uri.trim());
}

/** Een naam voor de wachtrij uit wat een printer over zichzelf zegt ("HP LaserJet M404" → "HP-LaserJet-M404"). */
export function queueName(text: string, taken: readonly string[] = []): string {
  const base =
    text
      .normalize("NFKD")
      .replace(/[̀-ͯ]/g, "")
      .replace(/[^A-Za-z0-9_-]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 40) || "Printer";
  const low = new Set(taken.map((n) => n.toLowerCase()));
  let name = base;
  for (let i = 2; low.has(name.toLowerCase()); i++) name = `${base}-${i}`;
  return name;
}

/** Een nieuwe printer: zonder driver als het een IPP-adres is, anders algemeen PostScript. */
export function newPrinter(found?: Partial<Found>, taken: readonly string[] = []): Printer {
  const uri = found?.uri ?? "";
  return {
    name: queueName(found?.name || found?.make || "Printer", taken),
    info: found?.name ?? "",
    location: "",
    uri,
    driver: found?.driverless && everywhereFits(uri) ? "everywhere" : uri ? "generic-ps" : "everywhere",
    ipp: true,
    lpd: false,
    raw_port: null,
    smb: false,
    announce: true,
    access: "users",
    users: [],
    groups: [],
    defaults: { media: "iso_a4_210x297mm", sides: "one-sided", color: "auto" },
    default: taken.length === 0,
  };
}

/** De raw-poorten die nog vrij zijn voor deze printer (de eigen telt als vrij). */
export function freeRawPorts(printers: readonly Printer[], self: string): number[] {
  const used = new Set(printers.filter((p) => p.name !== self && p.raw_port).map((p) => p.raw_port));
  return RAW_PORTS.filter((port) => !used.has(port));
}

/** Kan dit bestand naar de printer zonder het eerst om te zetten (zoals PRINTABLE in de API)? */
export function printable(mime: string | null | undefined): boolean {
  const m = (mime ?? "").split(";")[0].trim().toLowerCase();
  return (
    m === "application/pdf" ||
    m === "application/postscript" ||
    m === "text/plain" ||
    ["image/jpeg", "image/png", "image/gif", "image/tiff", "image/bmp", "image/pwg-raster", "image/urf"].includes(m)
  );
}

/** "1-3, 5" is goed; leeg ook (alles). */
export function pagesOk(text: string): boolean {
  const t = text.replace(/\s+/g, "");
  if (!t) return true;
  return t.split(",").every((part) => {
    const m = /^(\d+)(?:-(\d+))?$/.exec(part);
    return !!m && Number(m[1]) >= 1 && (!m[2] || Number(m[2]) >= Number(m[1]));
  });
}

export const getPrinters = () => api.request<PrintersView>("GET", API);
export const getJobs = (done: boolean, all: boolean) =>
  api.request<Job[]>("GET", `${API}/jobs?done=${done}&all=${all}`);
export const cancelJob = (id: number) => api.request<void>("DELETE", `${API}/jobs/${id}`);
export const printFile = (body: {
  node_id: string;
  printer: string;
  copies: number;
  sides?: string | null;
  color?: string | null;
  pages?: string;
  media?: string | null;
}) => api.request<{ job: number }>("POST", `${API}/print`, body);

export const getAdmin = () => api.request<AdminView>("GET", ADMIN);
export const savePrinter = (oldName: string, p: Printer) =>
  api.request<Printer>("PUT", `${ADMIN}/printers/${encodeURIComponent(oldName || p.name)}`, p);
export const deletePrinter = (name: string) =>
  api.request<void>("DELETE", `${ADMIN}/printers/${encodeURIComponent(name)}`);
export const testPage = (name: string) =>
  api.request<{ job: number }>("POST", `${ADMIN}/printers/${encodeURIComponent(name)}/test`);
export const findDrivers = (q: string) =>
  api.request<Driver[]>("GET", `${ADMIN}/drivers?q=${encodeURIComponent(q)}&limit=50`);
export const discover = () => api.request<Found[]>("POST", `${ADMIN}/discover`);
export const probe = (uri: string) => api.request<Probe>("POST", `${ADMIN}/probe`, { uri });
export const applyAll = () => api.request<void>("POST", `${ADMIN}/apply`);

export async function uploadPpd(file: File): Promise<Driver> {
  const form = new FormData();
  form.append("file", file);
  const res = await api.rawRequest(`${ADMIN}/ppd`, { method: "POST", body: form });
  return (await res.json()) as Driver;
}
