import { say } from "./say";
// De rekenkern van de tools in de browser: alles puur (geen DOM), zodat het te testen is
// (conv.test.ts). Geen bibliotheken.

// --- base64 (utf-8, ook url-veilig) ---

export function bytesToBase64(bytes: Uint8Array, urlSafe = false): string {
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  const b = btoa(bin);
  return urlSafe ? b.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "") : b;
}

export function base64ToBytes(text: string): Uint8Array {
  let s = text.replace(/\s+/g, "").replace(/-/g, "+").replace(/_/g, "/");
  if (s.length % 4) s += "=".repeat(4 - (s.length % 4));
  const bin = atob(s); // gooit bij ongeldige invoer
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

export function encodeBase64(text: string, urlSafe = false): string {
  return bytesToBase64(new TextEncoder().encode(text), urlSafe);
}

export function decodeBase64(text: string): string {
  return new TextDecoder("utf-8", { fatal: true }).decode(base64ToBytes(text));
}

// --- HTML-entities ---

const ENT: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const NAMED: Record<string, string> = {
  amp: "&",
  lt: "<",
  gt: ">",
  quot: '"',
  apos: "'",
  nbsp: " ",
  euro: "€",
  copy: "©",
  reg: "®",
  hellip: "…",
  mdash: "—",
  ndash: "–",
  laquo: "«",
  raquo: "»",
  eacute: "é",
  egrave: "è",
  euml: "ë",
  iuml: "ï",
  ouml: "ö",
  uuml: "ü",
  agrave: "à",
  ccedil: "ç",
};

export function encodeEntities(text: string, all = false): string {
  let out = text.replace(/[&<>"']/g, (c) => ENT[c]);
  if (all) out = out.replace(/[^\x20-\x7e\n\r\t]/gu, (c) => `&#${c.codePointAt(0)};`);
  return out;
}

export function decodeEntities(text: string): string {
  return text.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (m, body: string) => {
    if (body[0] === "#") {
      const n = body[1] === "x" || body[1] === "X" ? parseInt(body.slice(2), 16) : parseInt(body.slice(1), 10);
      return Number.isFinite(n) && n <= 0x10ffff ? String.fromCodePoint(n) : m;
    }
    return NAMED[body.toLowerCase()] ?? m;
  });
}

// --- hoofdletters en schrijfwijzen ---

export type CaseKind = "upper" | "lower" | "title" | "sentence" | "camel" | "pascal" | "snake" | "kebab" | "constant" | "slug";
export const CASES: readonly CaseKind[] = ["upper", "lower", "title", "sentence", "camel", "pascal", "snake", "kebab", "constant", "slug"];

function words(text: string): string[] {
  return text
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .split(/[^\p{L}\p{N}]+/u)
    .filter(Boolean);
}

const cap = (w: string) => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase();

export function convertCase(text: string, kind: CaseKind): string {
  switch (kind) {
    case "upper":
      return text.toUpperCase();
    case "lower":
      return text.toLowerCase();
    case "title":
      return text.toLowerCase().replace(/(^|[\s\-(["'])(\p{L})/gu, (_, a: string, b: string) => a + b.toUpperCase());
    case "sentence":
      return text.toLowerCase().replace(/(^\s*|[.!?]\s+)(\p{L})/gu, (_, a: string, b: string) => a + b.toUpperCase());
    case "camel":
      return words(text)
        .map((w, i) => (i ? cap(w) : w.toLowerCase()))
        .join("");
    case "pascal":
      return words(text).map(cap).join("");
    case "snake":
      return words(text).join("_").toLowerCase();
    case "kebab":
      return words(text).join("-").toLowerCase();
    case "constant":
      return words(text).join("_").toUpperCase();
    case "slug":
      return words(text.normalize("NFKD").replace(/[̀-ͯ]/g, ""))
        .join("-")
        .toLowerCase();
  }
}

// --- regels ---

export interface LineOptions {
  trim: boolean;
  unique: boolean;
  sort: "none" | "asc" | "desc" | "natural";
  reverse: boolean;
  dropEmpty: boolean;
}

export function processLines(text: string, o: LineOptions): string {
  let lines = text.split(/\r?\n/);
  if (o.trim) lines = lines.map((l) => l.trim());
  if (o.dropEmpty) lines = lines.filter((l) => l.trim() !== "");
  if (o.unique) lines = [...new Set(lines)];
  if (o.sort !== "none") {
    const coll = new Intl.Collator(undefined, { numeric: o.sort === "natural", sensitivity: "base" });
    lines.sort(coll.compare);
    if (o.sort === "desc") lines.reverse();
  }
  if (o.reverse) lines.reverse();
  return lines.join("\n");
}

export interface TextStats {
  chars: number;
  charsNoSpaces: number;
  words: number;
  lines: number;
  sentences: number;
  paragraphs: number;
  bytes: number;
  readingMinutes: number;
}

export function textStats(text: string): TextStats {
  const w = text.match(/[\p{L}\p{N}'’-]+/gu)?.length ?? 0;
  return {
    chars: [...text].length,
    charsNoSpaces: [...text.replace(/\s/g, "")].length,
    words: w,
    lines: text === "" ? 0 : text.split(/\r?\n/).length,
    sentences: text.match(/[^.!?]+[.!?]+/g)?.length ?? (text.trim() ? 1 : 0),
    paragraphs: text.split(/\n\s*\n/).filter((p) => p.trim()).length,
    bytes: new TextEncoder().encode(text).length,
    readingMinutes: Math.ceil(w / 230),
  };
}

// --- JSON en CSV ---

export function formatJson(text: string, indent: number | "min", sortKeys = false): string {
  let value: unknown = JSON.parse(text);
  if (sortKeys) value = sortDeep(value);
  return indent === "min" ? JSON.stringify(value) : JSON.stringify(value, null, indent);
}

function sortDeep(v: unknown): unknown {
  if (Array.isArray(v)) return v.map(sortDeep);
  if (v && typeof v === "object") {
    const o: Record<string, unknown> = {};
    for (const k of Object.keys(v).sort()) o[k] = sortDeep((v as Record<string, unknown>)[k]);
    return o;
  }
  return v;
}

/** Waar JSON.parse struikelt, als regel en kolom (de foutmelding van de browser zegt een positie). */
export function jsonErrorAt(text: string, err: unknown): { line: number; col: number } | null {
  const m = /position (\d+)/.exec(String((err as Error)?.message ?? err));
  if (!m) return null;
  const pos = Number(m[1]);
  const before = text.slice(0, pos).split("\n");
  return { line: before.length, col: before[before.length - 1].length + 1 };
}

export function parseCsv(text: string, sep = ","): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') {
        cell += '"';
        i++;
      } else if (c === '"') quoted = false;
      else cell += c;
    } else if (c === '"' && cell === "") quoted = true;
    else if (c === sep) {
      row.push(cell);
      cell = "";
    } else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else cell += c;
  }
  if (cell !== "" || row.length) {
    row.push(cell);
    rows.push(row);
  }
  return rows;
}

export function csvToJson(text: string, sep = ","): string {
  const [head, ...rest] = parseCsv(text, sep);
  if (!head) return "[]";
  const out = rest.map((r) => Object.fromEntries(head.map((h, i) => [h, r[i] ?? ""])));
  return JSON.stringify(out, null, 2);
}

export function jsonToCsv(text: string, sep = ","): string {
  const data = JSON.parse(text) as unknown;
  if (!Array.isArray(data)) throw new Error("array");
  const keys: string[] = [];
  for (const r of data) if (r && typeof r === "object") for (const k of Object.keys(r)) if (!keys.includes(k)) keys.push(k);
  const esc = (v: unknown) => {
    const s = v === null || v === undefined ? "" : typeof v === "object" ? JSON.stringify(v) : String(v);
    return /["\n\r]/.test(s) || s.includes(sep) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return [keys.map(esc).join(sep), ...data.map((r) => keys.map((k) => esc((r as Record<string, unknown>)?.[k])).join(sep))].join("\n");
}

// --- willekeurig: UUID, ULID, wachtwoorden ---

function randomBytes(n: number): Uint8Array {
  const b = new Uint8Array(n);
  crypto.getRandomValues(b); // werkt ook op http, anders dan crypto.randomUUID
  return b;
}

export function uuid4(): string {
  const b = randomBytes(16);
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

/** UUID v7: de tijd in ms vooraan, dus sorteerbaar. */
export function uuid7(now = Date.now()): string {
  const b = randomBytes(16);
  let t = BigInt(now);
  for (let i = 5; i >= 0; i--) {
    b[i] = Number(t & 0xffn);
    t >>= 8n;
  }
  b[6] = (b[6] & 0x0f) | 0x70;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

const CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";

export function ulid(now = Date.now()): string {
  let t = now;
  let time = "";
  for (let i = 0; i < 10; i++) {
    time = CROCKFORD[t % 32] + time;
    t = Math.floor(t / 32);
  }
  const r = randomBytes(16);
  let rand = "";
  for (let i = 0; i < 16; i++) rand += CROCKFORD[r[i] & 31];
  return time + rand;
}

export interface PasswordOptions {
  length: number;
  lower: boolean;
  upper: boolean;
  digits: boolean;
  symbols: boolean;
  noLookalikes: boolean;
}

const SETS = {
  lower: "abcdefghijklmnopqrstuvwxyz",
  upper: "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
  digits: "0123456789",
  symbols: "!@#$%^&*()-_=+[]{};:,.?/",
};

export function passwordAlphabet(o: PasswordOptions): string {
  let a = "";
  if (o.lower) a += SETS.lower;
  if (o.upper) a += SETS.upper;
  if (o.digits) a += SETS.digits;
  if (o.symbols) a += SETS.symbols;
  if (o.noLookalikes) a = a.replace(/[Il1O0o]/g, "");
  return a;
}

/** Zonder modulo-scheefheid: wat boven het grootste veelvoud valt, gooien we weg. */
export function password(o: PasswordOptions): string {
  const a = passwordAlphabet(o);
  if (!a) return "";
  const limit = 256 - (256 % a.length);
  let out = "";
  while (out.length < o.length) {
    for (const b of randomBytes(o.length * 2)) {
      if (b < limit) out += a[b % a.length];
      if (out.length === o.length) break;
    }
  }
  return out;
}

export function entropyBits(length: number, alphabet: number): number {
  return alphabet > 1 ? Math.round(length * Math.log2(alphabet)) : 0;
}

// --- JWT ---

export interface Jwt {
  header: unknown;
  payload: unknown;
  signature: string;
}

export function decodeJwt(token: string): Jwt {
  const parts = token.trim().split(".");
  if (parts.length < 2) throw new Error("jwt");
  return {
    header: JSON.parse(decodeBase64(parts[0])),
    payload: JSON.parse(decodeBase64(parts[1])),
    signature: parts[2] ?? "",
  };
}

// --- talstelsels ---

export function parseBig(text: string, base: number): bigint {
  const s = text.trim().replace(/[_\s]/g, "").toLowerCase();
  const neg = s.startsWith("-");
  const body = neg ? s.slice(1) : s;
  if (!body) throw new Error("leeg");
  const digits = "0123456789abcdefghijklmnopqrstuvwxyz".slice(0, base);
  let n = 0n;
  for (const c of body) {
    const d = digits.indexOf(c);
    if (d < 0) throw new Error("teken");
    n = n * BigInt(base) + BigInt(d);
  }
  return neg ? -n : n;
}

// --- IPv4-subnetten ---

export interface Subnet {
  network: string;
  broadcast: string;
  mask: string;
  wildcard: string;
  prefix: number;
  first: string;
  last: string;
  hosts: number;
  total: number;
  cls: string;
  private: boolean;
}

export function ipToInt(ip: string): number {
  const p = ip.trim().split(".");
  if (p.length !== 4) throw new Error("ip");
  return (
    p.reduce((acc, x) => {
      if (!/^\d{1,3}$/.test(x) || Number(x) > 255) throw new Error("ip");
      return acc * 256 + Number(x);
    }, 0) >>> 0
  );
}

export function intToIp(n: number): string {
  return [n >>> 24, (n >>> 16) & 255, (n >>> 8) & 255, n & 255].join(".");
}

/** "192.168.1.0/24", "192.168.10.5 255.255.255.0" of alleen een adres (dan /32). */
export function subnet(input: string): Subnet {
  const s = input.trim();
  let ipPart = s;
  let prefix = 32;
  const slash = s.indexOf("/");
  const space = s.search(/\s/);
  if (slash >= 0) {
    ipPart = s.slice(0, slash);
    const after = s.slice(slash + 1).trim();
    prefix = after.includes(".") ? maskToPrefix(ipToInt(after)) : Number(after);
  } else if (space >= 0) {
    ipPart = s.slice(0, space);
    prefix = maskToPrefix(ipToInt(s.slice(space).trim()));
  }
  if (!Number.isInteger(prefix) || prefix < 0 || prefix > 32) throw new Error("prefix");
  const ip = ipToInt(ipPart);
  const mask = prefix === 0 ? 0 : (0xffffffff << (32 - prefix)) >>> 0;
  const network = (ip & mask) >>> 0;
  const broadcast = (network | ~mask) >>> 0;
  const total = 2 ** (32 - prefix);
  const first = prefix >= 31 ? network : network + 1;
  const last = prefix >= 31 ? broadcast : broadcast - 1;
  const a = ip >>> 24;
  const cls = a < 128 ? "A" : a < 192 ? "B" : a < 224 ? "C" : a < 240 ? "D" : "E";
  const priv =
    a === 10 || (a === 172 && ((ip >>> 16) & 255) >= 16 && ((ip >>> 16) & 255) <= 31) || (a === 192 && ((ip >>> 16) & 255) === 168);
  return {
    network: intToIp(network),
    broadcast: intToIp(broadcast),
    mask: intToIp(mask),
    wildcard: intToIp(~mask >>> 0),
    prefix,
    first: intToIp(first),
    last: intToIp(last),
    hosts: prefix >= 31 ? total : total - 2,
    total,
    cls,
    private: priv,
  };
}

function maskToPrefix(mask: number): number {
  const inv = ~mask >>> 0;
  if ((inv & (inv + 1)) !== 0) throw new Error("mask");
  return 32 - Math.log2(inv + 1);
}

// --- chmod ---

/** [eigenaar, groep, anderen] × [lezen, schrijven, uitvoeren] naar "755" en "rwxr-xr-x". */
export function chmod(bits: boolean[][]): { octal: string; symbolic: string } {
  const octal = bits.map((g) => (g[0] ? 4 : 0) + (g[1] ? 2 : 0) + (g[2] ? 1 : 0)).join("");
  const symbolic = bits.map((g) => (g[0] ? "r" : "-") + (g[1] ? "w" : "-") + (g[2] ? "x" : "-")).join("");
  return { octal, symbolic };
}

export function parseChmod(text: string): boolean[][] | null {
  const s = text.trim();
  if (/^[0-7]{3}$/.test(s)) return [...s].map((d) => [Number(d) & 4, Number(d) & 2, Number(d) & 1].map(Boolean));
  if (/^[r-][w-][x-][r-][w-][x-][r-][w-][x-]$/.test(s))
    return [0, 1, 2].map((g) => [0, 1, 2].map((i) => s[g * 3 + i] !== "-"));
  return null;
}

// --- kleuren ---

export interface Rgb {
  r: number;
  g: number;
  b: number;
  a: number;
}

export function parseColor(text: string): Rgb | null {
  const s = text.trim().toLowerCase();
  let m = /^#?([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/.exec(s);
  if (m) {
    let h = m[1];
    if (h.length <= 4) h = [...h].map((c) => c + c).join("");
    const n = (i: number) => parseInt(h.slice(i, i + 2), 16);
    return { r: n(0), g: n(2), b: n(4), a: h.length === 8 ? Math.round((n(6) / 255) * 100) / 100 : 1 };
  }
  m = /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:[\s,/]+([\d.]+%?))?\s*\)$/.exec(s);
  if (m) return { r: clamp(+m[1]), g: clamp(+m[2]), b: clamp(+m[3]), a: alpha(m[4]) };
  m = /^hsla?\(\s*([\d.]+)(?:deg)?[\s,]+([\d.]+)%[\s,]+([\d.]+)%(?:[\s,/]+([\d.]+%?))?\s*\)$/.exec(s);
  if (m) return { ...hslToRgb(+m[1], +m[2], +m[3]), a: alpha(m[4]) };
  return null;
}

const clamp = (v: number) => Math.max(0, Math.min(255, Math.round(v)));

function alpha(v: string | undefined): number {
  if (!v) return 1;
  const n = v.endsWith("%") ? parseFloat(v) / 100 : parseFloat(v);
  return Math.max(0, Math.min(1, n));
}

function hslToRgb(h: number, s: number, l: number): { r: number; g: number; b: number } {
  s /= 100;
  l /= 100;
  const k = (n: number) => (n + h / 30) % 12;
  const a = s * Math.min(l, 1 - l);
  const f = (n: number) => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  return { r: clamp(f(0) * 255), g: clamp(f(8) * 255), b: clamp(f(4) * 255) };
}

export function rgbToHsl({ r, g, b }: Rgb): { h: number; s: number; l: number } {
  const R = r / 255,
    G = g / 255,
    B = b / 255;
  const max = Math.max(R, G, B),
    min = Math.min(R, G, B);
  const l = (max + min) / 2;
  let h = 0,
    s = 0;
  if (max !== min) {
    const d = max - min;
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    h = max === R ? (G - B) / d + (G < B ? 6 : 0) : max === G ? (B - R) / d + 2 : (R - G) / d + 4;
    h *= 60;
  }
  return { h: Math.round(h), s: Math.round(s * 100), l: Math.round(l * 100) };
}

export function toHex({ r, g, b, a }: Rgb): string {
  const h = (v: number) => v.toString(16).padStart(2, "0");
  return `#${h(r)}${h(g)}${h(b)}${a < 1 ? h(Math.round(a * 255)) : ""}`;
}

/** Het oordeel van WCAG 2.2 bij een contrast: gewone tekst, grote tekst (vanaf 18 pt, of 14 pt vet)
 * en onderdelen zoals knoppen en randen (1.4.11). */
export function wcag(ratio: number): { aa: boolean; aaa: boolean; aaLarge: boolean; aaaLarge: boolean; ui: boolean } {
  return { aa: ratio >= 4.5, aaa: ratio >= 7, aaLarge: ratio >= 3, aaaLarge: ratio >= 4.5, ui: ratio >= 3 };
}

/** Het contrast tussen twee kleuren volgens WCAG 2 (1 tot 21), op 2 decimalen. */
export function contrast(x: Rgb, y: Rgb): number {
  return Math.round(contrastRatio(x, y) * 100) / 100;
}

/** Hetzelfde, niet afgerond: voor het oordeel (4,496 is geen 4,5). */
export function contrastRatio(x: Rgb, y: Rgb): number {
  const lum = ({ r, g, b }: Rgb) => {
    const c = [r, g, b].map((v) => {
      const s = v / 255;
      return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  };
  const [a, b] = [lum(x), lum(y)].sort((p, q) => q - p);
  return (a + 0.05) / (b + 0.05);
}

// --- verschil tussen twee teksten (per regel, LCS) ---

export interface DiffLine {
  kind: "same" | "add" | "del";
  text: string;
}

/** De kortste reeks bewerkingen (LCS) tussen twee rijen; gelijke kop en staart eerst weg, zodat
 * de tabel klein blijft bij een kleine wijziging. Te groot: Error. */
function diffSeq(x: string[], y: string[]): DiffLine[] {
  let start = 0;
  while (start < x.length && start < y.length && x[start] === y[start]) start++;
  let endX = x.length,
    endY = y.length;
  while (endX > start && endY > start && x[endX - 1] === y[endY - 1]) {
    endX--;
    endY--;
  }
  const xs = x.slice(start, endX);
  const ys = y.slice(start, endY);
  if (xs.length * ys.length > 4_000_000) throw new Error(say("te groot", "too large"));
  const n = xs.length,
    m = ys.length;
  const L = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--) L[i][j] = xs[i] === ys[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out: DiffLine[] = x.slice(0, start).map((text) => ({ kind: "same", text }));
  let i = 0,
    j = 0;
  while (i < n && j < m) {
    if (xs[i] === ys[j]) {
      out.push({ kind: "same", text: xs[i] });
      i++;
      j++;
    } else if (L[i + 1][j] >= L[i][j + 1]) out.push({ kind: "del", text: xs[i++] });
    else out.push({ kind: "add", text: ys[j++] });
  }
  while (i < n) out.push({ kind: "del", text: xs[i++] });
  while (j < m) out.push({ kind: "add", text: ys[j++] });
  for (const text of x.slice(endX)) out.push({ kind: "same", text });
  return out;
}

export function diffLines(a: string, b: string): DiffLine[] {
  return diffSeq(a.split(/\r?\n/), b.split(/\r?\n/));
}

/** Per woord: woorden, spaties en leestekens als aparte stukken; aaneengesloten stukken van
 * dezelfde soort samengevoegd. */
export function diffWords(a: string, b: string): DiffLine[] {
  const split = (s: string) => s.match(/\s+|[\p{L}\p{N}_]+|[^\s\p{L}\p{N}_]/gu) ?? [];
  const out: DiffLine[] = [];
  for (const part of diffSeq(split(a), split(b))) {
    const last = out[out.length - 1];
    if (last && last.kind === part.kind) last.text += part.text;
    else out.push({ ...part });
  }
  return out;
}

// --- lorem ipsum ---

const LOREM =
  "lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor incididunt ut labore et dolore magna aliqua ut enim ad minim veniam quis nostrud exercitation ullamco laboris nisi aliquip ex ea commodo consequat duis aute irure in reprehenderit voluptate velit esse cillum fugiat nulla pariatur excepteur sint occaecat cupidatat non proident sunt culpa qui officia deserunt mollit anim id est laborum".split(
    " ",
  );

export function lorem(paragraphs: number, sentences: number, seed = 1): string {
  let s = seed;
  const rnd = () => {
    s = (s * 1103515245 + 12345) & 0x7fffffff;
    return s / 0x7fffffff;
  };
  const out: string[] = [];
  for (let p = 0; p < paragraphs; p++) {
    const sents: string[] = [];
    for (let k = 0; k < sentences; k++) {
      const len = 6 + Math.floor(rnd() * 10);
      const w = Array.from({ length: len }, () => LOREM[Math.floor(rnd() * LOREM.length)]);
      if (p === 0 && k === 0) w.splice(0, 5, ...LOREM.slice(0, 5));
      const t = w.join(" ");
      sents.push(t.charAt(0).toUpperCase() + t.slice(1) + ".");
    }
    out.push(sents.join(" "));
  }
  return out.join("\n\n");
}

// --- tijd ---

/** Een getal als unix-tijd: seconden, of milliseconden als het er zo uitziet. */
export function parseMoment(text: string): Date | null {
  const s = text.trim();
  if (!s) return null;
  if (/^-?\d+(\.\d+)?$/.test(s)) {
    const n = Number(s);
    const ms = Math.abs(n) >= 1e11 ? n : n * 1000;
    const d = new Date(ms);
    return Number.isNaN(d.getTime()) ? null : d;
  }
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? null : d;
}
