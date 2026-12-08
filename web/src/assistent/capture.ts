// Wat de pagina van de server laadde, voor de assistent (Jonas 8-12, docs/assistent.md): niet de
// pixels van het scherm maar de gegevens zelf, met hun ids (de inhoud van een map, de afspraken,
// de taken). api.ts meldt elk JSON-antwoord op GET (watchJson); hier blijven de laatste per
// pagina bewaard, en toLines() maakt er korte regels van die het model goedkoop kan lezen.
//
// Niet van de pagina: wat de schil overal vraagt (meldingen, menu, plugins, de assistent zelf).
// Dat staat in SKIP; een adres dat op drie of meer pagina's opduikt, telt ook als schil.

import { watchJson } from "../api";

interface Seen {
  path: string;
  value: unknown;
  /** Het pad van de app toen het antwoord binnenkwam */
  page: string;
  at: number;
}

const MAX_SEEN = 40;
const SHELL_PAGES = 3;
const SKIP =
  /^\/api\/v1\/(assistent|auth|plugins|branding|menu|notifications|events|i18n|uitleg|meldingen\/teller|office\/status|media\/?(\?|$)|media\/(prefs|status|profiles)|arr\/torrents\/downloads|account\/(me|prefs))/;

let seen: Seen[] = [];
const pagesOf = new Map<string, Set<string>>();
let started = false;
let last = 0;

function bare(path: string): string {
  return path.split("?")[0];
}

export function record(path: string, value: unknown, page: string, at = Date.now()): void {
  last = Date.now();
  if (SKIP.test(path) || value === undefined || value === null) return;
  const key = bare(path);
  const pages = pagesOf.get(key) ?? new Set<string>();
  pages.add(page);
  pagesOf.set(key, pages);
  if (pages.size >= SHELL_PAGES) {
    seen = seen.filter((s) => bare(s.path) !== key);
    return;
  }
  seen = seen.filter((s) => !(s.path === path && s.page === page));
  seen.push({ path, value, page, at });
  if (seen.length > MAX_SEEN) seen = seen.slice(-MAX_SEEN);
}

/** Begin met meekijken (één keer), met wat er bij het opstarten al binnenkwam. */
export function startCapture(): void {
  if (started) return;
  started = true;
  for (const [path, value, page, at] of watchJson((path, value) => record(path, value, location.pathname))) {
    record(path, value, page, at);
  }
}

/** Wanneer het laatste JSON-antwoord binnenkwam (ms): na ga_naar wachten tot het stil is. */
export function lastSeen(): number {
  return last;
}

/** Voor de tests. */
export function resetCapture(): void {
  seen = [];
  pagesOf.clear();
}

/** Wat deze pagina laadde, het nieuwste eerst. */
export function pageData(page: string): { path: string; value: unknown }[] {
  return seen
    .filter((s) => s.page === page)
    .reverse()
    .map(({ path, value }) => ({ path, value }));
}

// --- korte regels voor het model ---------------------------------------------------------------

/** Sleutels die het model niet helpen of niet mag zien (adressen van previews, handtekeningen,
 * tokens en wachtwoorden). */
const DROP =
  /^(etag|blurhash|sig|exp|icon\w*|thumb\w*|preview\w*|poster\w*|backdrop\w*|avatar\w*|image|images|url|urls|href|src|color|colour|checksum|sha\d*|md5|version_id|blob_id|sort\w*)$|_url$|token|secret|password|passwd|api_?key|signature/i;
/** Deze sleutels eerst: daaraan herkent het model een rij */
const FIRST = ["id", "name", "naam", "title", "titel", "summary", "label", "kind", "type"];
const ISO = /^(\d{4}-\d\d-\d\d)T(\d\d:\d\d)(:\d\d(\.\d+)?)?(Z|[+-]\d\d:?\d\d)?$/;
const MAX_ITEMS = 60;
const MAX_STR = 160;

function size(n: number): string {
  if (n < 1024) return `${n} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(v < 10 ? 1 : 0)} ${units[i]}`;
}

/** Een datum en tijd van de server in de tijd van de gebruiker, kort. */
function when(s: string): string {
  const m = ISO.exec(s);
  if (!m) return s;
  if (!m[5]) return m[2] === "00:00" ? m[1] : `${m[1]} ${m[2]}`;
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return s;
  const pad = (x: number) => String(x).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** Een tijdstip in Unix-seconden (camera's): een sleutel als start, end, at, ..._at of ..._since
 * met een getal tussen 2001 en 2096. */
const UNIX_KEY = /^(start|end|at|time|first|since)$|_(at|since)$/;

function unix(key: string, v: number): string | null {
  if (!UNIX_KEY.test(key) || v < 1e9 || v > 4e9) return null;
  return when(new Date(v * 1000).toISOString());
}

function scalar(key: string, v: unknown): string | null {
  if (v === null || v === undefined || v === "") return null;
  if (typeof v === "number") return /(^|_)(size|bytes)$/.test(key) ? size(v) : (unix(key, v) ?? String(v));
  if (typeof v === "boolean") return v ? "ja" : "nee";
  if (typeof v !== "string") return null;
  const s = when(v.replace(/\s+/g, " ").trim());
  if (!s) return null;
  return s.length > MAX_STR ? `${s.slice(0, MAX_STR)}…` : s;
}

function ordered(o: Record<string, unknown>): [string, unknown][] {
  const keys = Object.keys(o).filter((k) => !DROP.test(k));
  const first = FIRST.filter((k) => keys.includes(k));
  return [...first, ...keys.filter((k) => !first.includes(k))].map((k) => [k, o[k]]);
}

function nameOf(v: unknown): string | null {
  if (v && typeof v === "object" && !Array.isArray(v)) {
    const o = v as Record<string, unknown>;
    for (const k of ["name", "naam", "title", "titel", "label", "summary"]) {
      if (typeof o[k] === "string" && o[k]) return scalar(k, o[k]);
    }
  }
  return null;
}

/** Eén object als paren voor één regel: k=v, een genest object als k.sub=v, een lijst als namen. */
function pairs(o: Record<string, unknown>): [string, string][] {
  const out: [string, string][] = [];
  for (const [k, v] of ordered(o)) {
    if (Array.isArray(v)) {
      if (!v.length) continue;
      const names = v.slice(0, 5).map((x) => (typeof x === "object" ? nameOf(x) : scalar(k, x)));
      const shown = names.filter((x): x is string => !!x);
      out.push([k, shown.length ? `${shown.join(", ")}${v.length > 5 ? ", …" : ""}` : `(${v.length})`]);
    } else if (v && typeof v === "object") {
      for (const [k2, v2] of ordered(v as Record<string, unknown>)) {
        const s = typeof v2 === "object" ? null : scalar(k2, v2);
        if (s !== null) out.push([`${k}.${k2}`, s]);
      }
    } else {
      const s = scalar(k, v);
      if (s !== null) out.push([k, s]);
    }
  }
  return out;
}

const line = (ps: [string, string][]) => ps.map(([k, v]) => `${k}=${v}`).join(" ");

function row(o: Record<string, unknown>): string {
  return line(pairs(o));
}

function list(key: string, v: unknown[], out: string[]): void {
  if (!v.length) return;
  if (v.every((x) => x === null || typeof x !== "object")) {
    const vals = v.slice(0, 24).map((x) => scalar(key, x) ?? "-");
    out.push(`${key}: ${vals.join(", ")}${v.length > 24 ? `, … (${v.length})` : ""}`);
    return;
  }
  const rows = v
    .slice(0, MAX_ITEMS)
    .filter((x): x is Record<string, unknown> => !!x && typeof x === "object" && !Array.isArray(x))
    .map(pairs);
  // Wat in elke rij hetzelfde is (de eigenaar, de rechten, de map erboven): één keer
  const same = new Map<string, string>();
  if (rows.length >= 3) {
    for (const [k, val] of rows[0]) {
      if (k !== "id" && rows.every((r) => r.some(([k2, v2]) => k2 === k && v2 === val))) same.set(k, val);
    }
  }
  out.push(`${key} (${v.length})${same.size ? `, allemaal ${line([...same])}` : ""}:`);
  for (const r of rows) out.push(`- ${line(r.filter(([k]) => !same.has(k)))}`);
  if (v.length > MAX_ITEMS) out.push(`- … nog ${v.length - MAX_ITEMS}`);
}

/** Een object: de losse waarden op één regel, lijsten en geneste objecten eronder (tot twee
 * niveaus diep; dieper wordt één regel). */
function section(key: string, o: Record<string, unknown>, depth: number, out: string[]): void {
  const loose: string[] = [];
  const at = out.length;
  for (const [k, v] of ordered(o)) {
    const name = key ? `${key}.${k}` : k;
    if (Array.isArray(v)) list(name, v, out);
    else if (v && typeof v === "object") {
      if (depth < 2) section(name, v as Record<string, unknown>, depth + 1, out);
      else {
        const r = row(v as Record<string, unknown>);
        if (r) out.push(`${name}: ${r}`);
      }
    } else {
      const s = scalar(k, v);
      if (s !== null) loose.push(`${k}=${s}`);
    }
  }
  if (loose.length) out.splice(at, 0, key ? `${key}: ${loose.join(" ")}` : loose.join(" "));
}

/** Een JSON-antwoord als korte regels: lijsten van objecten als één regel per object, de rest
 * als sleutel=waarde. Zonder ruis (adressen van previews, tokens). */
export function toLines(value: unknown): string {
  const out: string[] = [];
  if (Array.isArray(value)) list("lijst", value, out);
  else if (value && typeof value === "object") section("", value as Record<string, unknown>, 0, out);
  else {
    const s = scalar("", value);
    if (s !== null) out.push(s);
  }
  return out.join("\n");
}

/** De gegevens van deze pagina als tekst, hoogstens max tekens: eerst wat een lijst is (de inhoud
 * van de map, de afspraken: daar gaat de pagina over), dan de rest; telkens het nieuwste eerst. */
export function describeData(page: string, max: number): string {
  const parts: string[] = [];
  let used = 0;
  const texts = pageData(page)
    .map(({ path, value }) => ({ path, text: toLines(value) }))
    .filter((x) => x.text);
  const rows = (x: { text: string }) => (/^- /m.test(x.text) ? 1 : 0);
  texts.sort((a, b) => rows(b) - rows(a));
  for (const { path, text } of texts) {
    const part = `[${path.length > 120 ? `${path.slice(0, 120)}…` : path}]\n${text}`;
    if (used + part.length > max) {
      if (max - used > 300) parts.push(`${part.slice(0, max - used - 1)}…`);
      break;
    }
    parts.push(part);
    used += part.length + 1;
  }
  return parts.join("\n");
}
