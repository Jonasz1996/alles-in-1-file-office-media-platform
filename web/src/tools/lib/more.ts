// Meer hulpjes in de browser (zoals IT-Tools), zonder bibliotheken: TOTP, Basic-auth, cron,
// datums, eenheden, Romeinse cijfers, NATO-alfabet, tekst als bits, JSON naar YAML, XML netjes,
// docker run naar compose, IPv6, MAC-adressen en een rekenmachine. Alles hier is puur rekenwerk
// (getest in more.test.ts); de onderdelen staan in dev/MoreTools.tsx.

import { hmac, utf8 } from "./hash";

// ---------- TOTP (RFC 6238) ----------

const B32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

export function base32Decode(text: string): Uint8Array {
  const clean = text.toUpperCase().replace(/[\s=-]/g, "");
  if (!clean || /[^A-Z2-7]/.test(clean)) throw new Error("base32");
  const out: number[] = [];
  let bits = 0;
  let value = 0;
  for (const ch of clean) {
    value = (value << 5) | B32.indexOf(ch);
    bits += 5;
    if (bits >= 8) {
      out.push((value >>> (bits - 8)) & 0xff);
      bits -= 8;
    }
  }
  return new Uint8Array(out);
}

export function base32Encode(bytes: Uint8Array): string {
  let out = "";
  let bits = 0;
  let value = 0;
  for (const b of bytes) {
    value = (value << 8) | b;
    bits += 8;
    while (bits >= 5) {
      out += B32[(value >>> (bits - 5)) & 31];
      bits -= 5;
    }
  }
  if (bits > 0) out += B32[(value << (5 - bits)) & 31];
  return out;
}

/** De code van een TOTP-geheim (SHA-1, zoals bijna elke authenticator-app) op een moment. */
export function totp(secret: string, ms = Date.now(), digits = 6, period = 30): string {
  const key = base32Decode(secret);
  let counter = Math.floor(ms / 1000 / period);
  const msg = new Uint8Array(8);
  for (let i = 7; i >= 0; i--) {
    msg[i] = counter & 0xff;
    counter = Math.floor(counter / 256);
  }
  const h = hmac("sha1", key, msg);
  const off = h[h.length - 1] & 0x0f;
  const bin = ((h[off] & 0x7f) << 24) | (h[off + 1] << 16) | (h[off + 2] << 8) | h[off + 3];
  return String(bin % 10 ** digits).padStart(digits, "0");
}

export function otpauthUri(secret: string, label: string, issuer: string): string {
  const l = encodeURIComponent(issuer ? `${issuer}:${label}` : label);
  const q = new URLSearchParams({ secret: secret.replace(/\s/g, "").toUpperCase() });
  if (issuer) q.set("issuer", issuer);
  return `otpauth://totp/${l}?${q.toString()}`;
}

// ---------- Basic-auth ----------

export function basicAuth(user: string, pass: string): string {
  const bytes = utf8(`${user}:${pass}`);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return `Basic ${btoa(bin)}`;
}

// ---------- cron ----------

const CRON_FIELDS = [
  { min: 0, max: 59 },
  { min: 0, max: 23 },
  { min: 1, max: 31 },
  { min: 1, max: 12 },
  { min: 0, max: 7 },
] as const;
const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
const DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
const CRON_ALIAS: Record<string, string> = {
  "@yearly": "0 0 1 1 *",
  "@annually": "0 0 1 1 *",
  "@monthly": "0 0 1 * *",
  "@weekly": "0 0 * * 0",
  "@daily": "0 0 * * *",
  "@midnight": "0 0 * * *",
  "@hourly": "0 * * * *",
};

export interface Cron {
  minutes: Set<number>;
  hours: Set<number>;
  days: Set<number>;
  months: Set<number>;
  weekdays: Set<number>;
  /** Dag van de maand en weekdag allebei beperkt: dan telt een van de twee (zoals cron doet) */
  either: boolean;
}

function cronField(text: string, i: number): Set<number> {
  const { min, max } = CRON_FIELDS[i];
  const names = i === 3 ? MONTHS : i === 4 ? DAYS : null;
  const num = (s: string): number => {
    const low = s.toLowerCase();
    if (names && names.includes(low)) return names.indexOf(low) + (i === 3 ? 1 : 0);
    if (!/^\d+$/.test(s)) throw new Error("cron");
    return Number(s);
  };
  const out = new Set<number>();
  for (const part of text.split(",")) {
    const [range, stepText] = part.split("/");
    const step = stepText === undefined ? 1 : Number(stepText);
    if (!Number.isInteger(step) || step < 1) throw new Error("cron");
    let lo: number;
    let hi: number;
    if (range === "*") {
      lo = min;
      hi = max;
    } else if (range.includes("-")) {
      const [a, b] = range.split("-");
      lo = num(a);
      hi = num(b);
    } else {
      lo = num(range);
      hi = stepText === undefined ? lo : max;
    }
    if (lo < min || hi > max || lo > hi) throw new Error("cron");
    for (let v = lo; v <= hi; v += step) out.add(i === 4 && v === 7 ? 0 : v);
  }
  return out;
}

export function parseCron(expr: string): Cron {
  const text = CRON_ALIAS[expr.trim().toLowerCase()] ?? expr.trim();
  const parts = text.split(/\s+/);
  if (parts.length !== 5) throw new Error("cron");
  const [minutes, hours, days, months, weekdays] = parts.map((p, i) => cronField(p, i));
  return { minutes, hours, days, months, weekdays, either: parts[2] !== "*" && parts[4] !== "*" };
}

/** De volgende keren dat de cron-regel afgaat (lokale tijd), vanaf het moment na `from`. */
export function nextRuns(expr: string, from: Date, count = 5): Date[] {
  const c = parseCron(expr);
  const out: Date[] = [];
  const d = new Date(from.getTime());
  d.setSeconds(0, 0);
  d.setMinutes(d.getMinutes() + 1);
  // Hooguit vijf jaar vooruit zoeken (een 30 februari komt nooit)
  const end = from.getTime() + 5 * 366 * 24 * 3600 * 1000;
  while (out.length < count && d.getTime() < end) {
    if (!c.months.has(d.getMonth() + 1)) {
      d.setMonth(d.getMonth() + 1, 1);
      d.setHours(0, 0, 0, 0);
      continue;
    }
    const dom = c.days.has(d.getDate());
    const dow = c.weekdays.has(d.getDay());
    if (!(c.either ? dom || dow : dom && dow)) {
      d.setDate(d.getDate() + 1);
      d.setHours(0, 0, 0, 0);
      continue;
    }
    if (!c.hours.has(d.getHours())) {
      d.setHours(d.getHours() + 1, 0, 0, 0);
      continue;
    }
    if (!c.minutes.has(d.getMinutes())) {
      d.setMinutes(d.getMinutes() + 1, 0, 0);
      continue;
    }
    out.push(new Date(d.getTime()));
    d.setMinutes(d.getMinutes() + 1, 0, 0);
  }
  return out;
}

// ---------- Datums ----------

export interface DateDiff {
  years: number;
  months: number;
  days: number;
  totalDays: number;
  totalHours: number;
  totalMinutes: number;
  weeks: number;
  workdays: number;
  negative: boolean;
}

/** Het verschil tussen twee momenten: in jaren/maanden/dagen en in totalen. */
export function dateDiff(a: Date, b: Date): DateDiff {
  const negative = b.getTime() < a.getTime();
  const [from, to] = negative ? [b, a] : [a, b];
  // Hele maanden erbij tellen (31 januari + 1 maand = eind februari), daarna de dagen
  const plus = (n: number): Date => {
    const d = new Date(from.getTime());
    const day = d.getDate();
    d.setDate(1);
    d.setMonth(d.getMonth() + n);
    d.setDate(Math.min(day, new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate()));
    return d;
  };
  let total = (to.getFullYear() - from.getFullYear()) * 12 + to.getMonth() - from.getMonth();
  if (plus(total).getTime() > to.getTime()) total -= 1;
  const days = Math.floor((to.getTime() - plus(total).getTime()) / 86_400_000);
  const years = Math.floor(total / 12);
  const months = total % 12;
  const ms = to.getTime() - from.getTime();
  const totalDays = Math.floor(ms / 86_400_000);
  let workdays = 0;
  const d = new Date(from.getFullYear(), from.getMonth(), from.getDate());
  const stop = new Date(to.getFullYear(), to.getMonth(), to.getDate());
  for (let n = 0; d < stop && n < 200_000; n++) {
    const w = d.getDay();
    if (w !== 0 && w !== 6) workdays++;
    d.setDate(d.getDate() + 1);
  }
  return {
    years,
    months,
    days,
    totalDays,
    totalHours: Math.floor(ms / 3_600_000),
    totalMinutes: Math.floor(ms / 60_000),
    weeks: Math.floor(totalDays / 7),
    workdays,
    negative,
  };
}

/** ISO-weeknummer (maandag eerste dag, week 1 heeft de eerste donderdag). */
export function isoWeek(d: Date): { year: number; week: number } {
  const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  const day = t.getUTCDay() || 7;
  t.setUTCDate(t.getUTCDate() + 4 - day);
  const start = new Date(Date.UTC(t.getUTCFullYear(), 0, 1));
  return { year: t.getUTCFullYear(), week: Math.ceil(((t.getTime() - start.getTime()) / 86_400_000 + 1) / 7) };
}

// ---------- Eenheden ----------

export type UnitGroup = "length" | "mass" | "temperature" | "data" | "time" | "speed" | "area" | "volume";
/** Per groep: eenheid → factor naar de basiseenheid (temperatuur rekent apart). */
export const UNITS: Record<UnitGroup, Record<string, number>> = {
  length: { mm: 0.001, cm: 0.01, m: 1, km: 1000, in: 0.0254, ft: 0.3048, yd: 0.9144, mi: 1609.344, nmi: 1852 },
  mass: { mg: 1e-6, g: 0.001, kg: 1, t: 1000, oz: 0.028349523125, lb: 0.45359237, st: 6.35029318 },
  temperature: { C: 1, F: 1, K: 1 },
  data: { B: 1, kB: 1e3, MB: 1e6, GB: 1e9, TB: 1e12, KiB: 1024, MiB: 1024 ** 2, GiB: 1024 ** 3, TiB: 1024 ** 4, bit: 0.125, Mbit: 125_000, Gbit: 125_000_000 },
  time: { ms: 0.001, s: 1, min: 60, h: 3600, d: 86400, wk: 604800, y: 31_557_600 },
  speed: { "m/s": 1, "km/h": 1 / 3.6, mph: 0.44704, kn: 1852 / 3600 },
  area: { "mm²": 1e-6, "cm²": 1e-4, "m²": 1, a: 100, ha: 10_000, "km²": 1e6, "ft²": 0.09290304, ac: 4046.8564224 },
  volume: { ml: 1e-6, cl: 1e-5, l: 0.001, "m³": 1, tsp: 4.92892159375e-6, tbsp: 1.478676478125e-5, cup: 2.365882365e-4, gal: 0.003785411784 },
};

export function convertUnit(group: UnitGroup, value: number, from: string, to: string): number {
  if (group === "temperature") {
    const k = from === "C" ? value + 273.15 : from === "F" ? ((value - 32) * 5) / 9 + 273.15 : value;
    return to === "C" ? k - 273.15 : to === "F" ? ((k - 273.15) * 9) / 5 + 32 : k;
  }
  const u = UNITS[group];
  if (!(from in u) || !(to in u)) throw new Error("unit");
  return (value * u[from]) / u[to];
}

// ---------- Romeinse cijfers ----------

const ROMAN: readonly [number, string][] = [
  [1000, "M"],
  [900, "CM"],
  [500, "D"],
  [400, "CD"],
  [100, "C"],
  [90, "XC"],
  [50, "L"],
  [40, "XL"],
  [10, "X"],
  [9, "IX"],
  [5, "V"],
  [4, "IV"],
  [1, "I"],
];

export function toRoman(n: number): string {
  if (!Number.isInteger(n) || n < 1 || n > 3999) throw new Error("roman");
  let out = "";
  for (const [v, s] of ROMAN) {
    while (n >= v) {
      out += s;
      n -= v;
    }
  }
  return out;
}

export function fromRoman(text: string): number {
  const s = text.trim().toUpperCase();
  if (!/^[MDCLXVI]+$/.test(s)) throw new Error("roman");
  let n = 0;
  let i = 0;
  for (const [v, sym] of ROMAN) {
    while (s.startsWith(sym, i)) {
      n += v;
      i += sym.length;
    }
  }
  if (i !== s.length || toRoman(n) !== s) throw new Error("roman");
  return n;
}

// ---------- NATO-spellingsalfabet ----------

const NATO: Record<string, string> = {
  a: "Alfa", b: "Bravo", c: "Charlie", d: "Delta", e: "Echo", f: "Foxtrot", g: "Golf", h: "Hotel",
  i: "India", j: "Juliett", k: "Kilo", l: "Lima", m: "Mike", n: "November", o: "Oscar", p: "Papa",
  q: "Quebec", r: "Romeo", s: "Sierra", t: "Tango", u: "Uniform", v: "Victor", w: "Whiskey",
  x: "X-ray", y: "Yankee", z: "Zulu", "0": "Zero", "1": "One", "2": "Two", "3": "Three",
  "4": "Four", "5": "Five", "6": "Six", "7": "Seven", "8": "Eight", "9": "Nine",
};

export function nato(text: string): string {
  return [...text]
    .map((ch) => {
      const plain = ch.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
      if (ch === " ") return "·";
      return NATO[plain] ?? ch;
    })
    .join(" ");
}

// ---------- Tekst als bits, hex en codepunten ----------

export type TextForm = "binary" | "hex" | "decimal" | "unicode";

export function textTo(form: TextForm, text: string): string {
  if (form === "unicode") return [...text].map((c) => `U+${c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, "0")}`).join(" ");
  const bytes = utf8(text);
  const base = form === "binary" ? 2 : form === "hex" ? 16 : 10;
  const width = form === "binary" ? 8 : form === "hex" ? 2 : 0;
  return [...bytes].map((b) => b.toString(base).padStart(width, "0")).join(" ");
}

export function textFrom(form: TextForm, input: string): string {
  const parts = input.trim().split(/[\s,]+/).filter(Boolean);
  if (form === "unicode") {
    return parts
      .map((p) => {
        const m = /^(?:U\+|0x|\\u)?([0-9a-f]{1,6})$/i.exec(p);
        if (!m) throw new Error("text");
        return String.fromCodePoint(parseInt(m[1], 16));
      })
      .join("");
  }
  const base = form === "binary" ? 2 : form === "hex" ? 16 : 10;
  const re = form === "binary" ? /^[01]{1,8}$/ : form === "hex" ? /^[0-9a-f]{1,2}$/i : /^\d{1,3}$/;
  // Hex zonder spaties ("48656c6c6f") of bits zonder spaties mag ook
  let list = parts;
  if (parts.length === 1 && form !== "decimal") {
    const w = form === "binary" ? 8 : 2;
    if (parts[0].length > w && parts[0].length % w === 0) list = parts[0].match(new RegExp(`.{${w}}`, "g")) ?? [];
  }
  const bytes = list.map((p) => {
    if (!re.test(p)) throw new Error("text");
    const n = parseInt(p, base);
    if (n > 255) throw new Error("text");
    return n;
  });
  return new TextDecoder("utf-8", { fatal: true }).decode(new Uint8Array(bytes));
}

// ---------- JSON naar YAML ----------

function yamlScalar(v: unknown): string {
  if (v === null) return "null";
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  const s = String(v);
  const plain =
    s !== "" &&
    !/^[\s\-?:,[\]{}#&*!|>'"%@`]/.test(s) &&
    !/[:#]\s|\s$|\n|: |\t/.test(s) &&
    !/:$/.test(s) &&
    !/^(true|false|null|yes|no|on|off|~|[-+]?(\d|\.\d))/i.test(s);
  return plain ? s : JSON.stringify(s);
}

/** Een JSON-waarde als YAML (blokstijl, twee spaties). */
export function toYaml(v: unknown, indent = 0): string {
  const pad = " ".repeat(indent);
  if (Array.isArray(v)) {
    if (!v.length) return "[]";
    return v
      .map((x) => {
        if (x && typeof x === "object" && Object.keys(x).length) {
          const inner = toYaml(x, indent + 2);
          return `${pad}- ${inner.slice(indent + 2)}`;
        }
        return `${pad}- ${toYaml(x, indent + 2).trimStart()}`;
      })
      .join("\n");
  }
  if (v && typeof v === "object") {
    const entries = Object.entries(v as Record<string, unknown>);
    if (!entries.length) return "{}";
    return entries
      .map(([k, x]) => {
        const key = yamlScalar(k);
        if (x && typeof x === "object" && (Array.isArray(x) ? x.length : Object.keys(x).length)) {
          return `${pad}${key}:\n${toYaml(x, Array.isArray(x) ? indent : indent + 2)}`;
        }
        return `${pad}${key}: ${toYaml(x, indent + 2).trimStart()}`;
      })
      .join("\n");
  }
  return pad + yamlScalar(v);
}

// ---------- XML netjes of op één regel ----------

/** XML inspringen (of met indent 0 alles op één regel). Gooit bij ongelijke tags. */
export function formatXml(text: string, indent = 2): string {
  const tokens = text.match(/<!\[CDATA\[[\s\S]*?\]\]>|<!--[\s\S]*?-->|<[^>]+>|[^<]+/g) ?? [];
  const out: string[] = [];
  const stack: string[] = [];
  const pad = () => (indent ? " ".repeat(indent * stack.length) : "");
  for (let i = 0; i < tokens.length; i++) {
    const tok = tokens[i];
    if (!tok.startsWith("<")) {
      const s = tok.trim();
      if (s) out.push(pad() + s);
      continue;
    }
    if (tok.startsWith("</")) {
      const name = tok.slice(2, -1).trim();
      if (stack.pop() !== name) throw new Error("xml");
      out.push(pad() + tok);
      continue;
    }
    if (tok.startsWith("<?") || tok.startsWith("<!") || tok.endsWith("/>")) {
      out.push(pad() + tok);
      continue;
    }
    const name = /^<([^\s/>]+)/.exec(tok)?.[1];
    if (!name) throw new Error("xml");
    // <a>tekst</a> op één regel houden
    const next = tokens[i + 1];
    const after = tokens[i + 2];
    if (next && !next.startsWith("<") && after === `</${name}>`) {
      out.push(`${pad()}${tok}${next.trim()}${after}`);
      i += 2;
      continue;
    }
    if (next === `</${name}>`) {
      out.push(`${pad()}${tok}${next}`);
      i += 1;
      continue;
    }
    out.push(pad() + tok);
    stack.push(name);
  }
  if (stack.length) throw new Error("xml");
  return out.join(indent ? "\n" : "");
}

// ---------- docker run naar compose ----------

/** Een shell-regel in woorden, met '…', "…" en \ zoals een shell (zonder variabelen). */
export function shellWords(line: string): string[] {
  const words: string[] = [];
  let cur = "";
  let has = false;
  let q: string | null = null;
  const s = line.replace(/\\\r?\n/g, " ");
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (q) {
      if (c === q) q = null;
      else if (c === "\\" && q === '"' && i + 1 < s.length) cur += s[++i];
      else cur += c;
    } else if (c === "'" || c === '"') {
      q = c;
      has = true;
    } else if (c === "\\" && i + 1 < s.length) {
      cur += s[++i];
      has = true;
    } else if (/\s/.test(c)) {
      if (has || cur) words.push(cur);
      cur = "";
      has = false;
    } else cur += c;
  }
  if (q) throw new Error("quote");
  if (has || cur) words.push(cur);
  return words;
}

const LIST_FLAGS: Record<string, string> = {
  "-p": "ports",
  "--publish": "ports",
  "-v": "volumes",
  "--volume": "volumes",
  "-e": "environment",
  "--env": "environment",
  "--env-file": "env_file",
  "-l": "labels",
  "--label": "labels",
  "--cap-add": "cap_add",
  "--cap-drop": "cap_drop",
  "--device": "devices",
  "--dns": "dns",
  "--add-host": "extra_hosts",
  "--tmpfs": "tmpfs",
  "--security-opt": "security_opt",
  "--group-add": "group_add",
  "--sysctl": "sysctls",
  "--ulimit": "ulimits",
  "--mount": "volumes",
};
const VALUE_FLAGS: Record<string, string> = {
  "--name": "container_name",
  "--restart": "restart",
  "--network": "network_mode",
  "--net": "network_mode",
  "-h": "hostname",
  "--hostname": "hostname",
  "-u": "user",
  "--user": "user",
  "-w": "working_dir",
  "--workdir": "working_dir",
  "--entrypoint": "entrypoint",
  "--memory": "mem_limit",
  "-m": "mem_limit",
  "--cpus": "cpus",
  "--shm-size": "shm_size",
  "--pid": "pid",
  "--ipc": "ipc",
  "--log-driver": "logging.driver",
  "--platform": "platform",
  "--stop-signal": "stop_signal",
  "--gpus": "gpus",
};
const BOOL_FLAGS: Record<string, string> = {
  "--privileged": "privileged",
  "--init": "init",
  "--read-only": "read_only",
  "-t": "tty",
  "--tty": "tty",
  "-i": "stdin_open",
  "--interactive": "stdin_open",
};
const IGNORED = new Set(["-d", "--detach", "--rm", "-it", "-ti", "--pull"]);

export interface ComposeResult {
  yaml: string;
  /** Opties die niet vertaald zijn (staan als commentaar in de uitvoer) */
  skipped: string[];
}

/** `docker run …` als een docker-compose.yml met één dienst. */
export function dockerRunToCompose(line: string): ComposeResult {
  let words = shellWords(line.trim());
  if (words[0] === "sudo") words = words.slice(1);
  if (words[0] === "docker" && (words[1] === "run" || words[1] === "create")) words = words.slice(2);
  else if (words[0] === "docker" && words[1] === "container" && words[2] === "run") words = words.slice(3);
  else throw new Error("docker");
  const svc: Record<string, unknown> = {};
  const skipped: string[] = [];
  let i = 0;
  for (; i < words.length; i++) {
    const w = words[i];
    if (!w.startsWith("-")) break;
    let flag = w;
    let val: string | undefined;
    const eq = w.indexOf("=");
    if (w.startsWith("--") && eq > 0) {
      flag = w.slice(0, eq);
      val = w.slice(eq + 1);
    }
    if (IGNORED.has(flag)) {
      if (flag === "--pull" && val === undefined) i++;
      continue;
    }
    if (flag in BOOL_FLAGS) {
      svc[BOOL_FLAGS[flag]] = true;
      continue;
    }
    // Korte vlag met waarde eraan vast: -p8080:80
    if (val === undefined && /^-[a-z]./i.test(flag) && !flag.startsWith("--")) {
      const short = flag.slice(0, 2);
      if (short in LIST_FLAGS || short in VALUE_FLAGS) {
        val = flag.slice(2);
        flag = short;
      }
    }
    if (val === undefined) val = words[++i];
    if (val === undefined) throw new Error("docker");
    if (flag in LIST_FLAGS) {
      const key = LIST_FLAGS[flag];
      const list = (svc[key] as string[] | undefined) ?? [];
      list.push(val);
      svc[key] = list;
    } else if (flag in VALUE_FLAGS) {
      const key = VALUE_FLAGS[flag];
      if (key === "logging.driver") svc.logging = { driver: val };
      else if (key === "network_mode" && !/^(host|none|bridge|container:)/.test(val)) svc.networks = [val];
      else if (key === "gpus") svc.deploy = { resources: { reservations: { devices: [{ driver: "nvidia", count: val === "all" ? "all" : Number(val) || val, capabilities: ["gpu"] }] } } };
      else svc[key] = val;
    } else {
      skipped.push(`${flag} ${val}`);
    }
  }
  const image = words[i];
  if (!image) throw new Error("docker");
  const command = words.slice(i + 1);
  const name = (svc.container_name as string | undefined) ?? image.split("/").pop()!.split(":")[0].replace(/[^a-z0-9_-]/gi, "-");
  const ordered: Record<string, unknown> = { image };
  for (const [k, v] of Object.entries(svc)) ordered[k] = v;
  if (command.length) ordered.command = command;
  const doc: Record<string, unknown> = { services: { [name || "app"]: ordered } };
  const nets = svc.networks as string[] | undefined;
  if (nets) doc.networks = { [nets[0]]: { external: true } };
  let yaml = toYaml(doc);
  if (skipped.length) yaml += `\n# Niet omgezet: ${skipped.join("; ")}`;
  return { yaml, skipped };
}

// ---------- IPv6 ----------

/** Een IPv6-adres als acht groepen van 16 bits. */
export function parseIpv6(text: string): number[] {
  let s = text.trim().toLowerCase().replace(/^\[|\]$/g, "").split("%")[0];
  const tail: number[] = [];
  const v4 = /(\d+\.\d+\.\d+\.\d+)$/.exec(s);
  if (v4) {
    const p = v4[1].split(".").map(Number);
    if (p.some((x) => x > 255)) throw new Error("ipv6");
    tail.push((p[0] << 8) | p[1], (p[2] << 8) | p[3]);
    s = s.slice(0, -v4[1].length).replace(/:$/, ":0").replace(/::0$/, "::");
    if (s.endsWith(":0") && !s.endsWith("::0")) s = s.slice(0, -2);
  }
  const halves = s.split("::");
  if (halves.length > 2) throw new Error("ipv6");
  const part = (h: string) => (h ? h.split(":") : []);
  const head = part(halves[0]);
  const rest = halves.length === 2 ? part(halves[1]) : [];
  const want = 8 - tail.length;
  const groups = [...head];
  if (halves.length === 2) {
    const fill = want - head.length - rest.length;
    if (fill < 1) throw new Error("ipv6");
    for (let i = 0; i < fill; i++) groups.push("0");
    groups.push(...rest);
  }
  if (groups.length !== want) throw new Error("ipv6");
  const nums = groups.map((g) => {
    if (!/^[0-9a-f]{1,4}$/.test(g)) throw new Error("ipv6");
    return parseInt(g, 16);
  });
  return [...nums, ...tail];
}

export function ipv6Expand(g: number[]): string {
  return g.map((x) => x.toString(16).padStart(4, "0")).join(":");
}

/** De korte vorm (RFC 5952): de langste reeks nullen (minstens twee) wordt ::. */
export function ipv6Compress(g: number[]): string {
  let best = -1;
  let len = 0;
  for (let i = 0; i < 8; ) {
    if (g[i] !== 0) {
      i++;
      continue;
    }
    let j = i;
    while (j < 8 && g[j] === 0) j++;
    if (j - i > len && j - i >= 2) {
      best = i;
      len = j - i;
    }
    i = j;
  }
  const hex = g.map((x) => x.toString(16));
  if (best < 0) return hex.join(":");
  return `${hex.slice(0, best).join(":")}::${hex.slice(best + len).join(":")}`;
}

export type Ipv6Kind = "unspecified" | "loopback" | "linkLocal" | "uniqueLocal" | "multicast" | "mapped" | "documentation" | "global" | "unknown";

export function ipv6Kind(g: number[]): Ipv6Kind {
  if (g.every((x) => x === 0)) return "unspecified";
  if (g.slice(0, 7).every((x) => x === 0) && g[7] === 1) return "loopback";
  if ((g[0] & 0xffc0) === 0xfe80) return "linkLocal";
  if ((g[0] & 0xfe00) === 0xfc00) return "uniqueLocal";
  if ((g[0] & 0xff00) === 0xff00) return "multicast";
  if (g.slice(0, 5).every((x) => x === 0) && g[5] === 0xffff) return "mapped";
  if (g[0] === 0x2001 && g[1] === 0x0db8) return "documentation";
  if ((g[0] & 0xe000) === 0x2000) return "global";
  return "unknown";
}

/** Een willekeurig ULA-prefix (fd00::/8 met 40 willekeurige bits, RFC 4193) als /48. */
export function randomUla(rand: (n: number) => Uint8Array = (n) => crypto.getRandomValues(new Uint8Array(n))): string {
  const r = rand(5);
  const g = [0xfd00 | r[0], (r[1] << 8) | r[2], (r[3] << 8) | r[4], 0, 0, 0, 0, 0];
  return `${ipv6Compress(g).replace(/::$/, "::")}/48`;
}

// ---------- MAC-adressen ----------

export function parseMac(text: string): Uint8Array {
  const hex = text.trim().replace(/[\s:.-]/g, "");
  if (!/^[0-9a-f]{12}$/i.test(hex)) throw new Error("mac");
  return new Uint8Array(hex.match(/../g)!.map((h) => parseInt(h, 16)));
}

export type MacStyle = "colon" | "dash" | "dot" | "plain";

export function formatMac(b: Uint8Array, style: MacStyle = "colon", upper = false): string {
  const h = [...b].map((x) => x.toString(16).padStart(2, "0"));
  let s: string;
  if (style === "dot") s = [h[0] + h[1], h[2] + h[3], h[4] + h[5]].join(".");
  else if (style === "plain") s = h.join("");
  else s = h.join(style === "dash" ? "-" : ":");
  return upper ? s.toUpperCase() : s;
}

/** Een willekeurig, lokaal beheerd unicast-adres (bit 1 aan, bit 0 uit in de eerste byte). */
export function randomMac(prefix?: Uint8Array): Uint8Array {
  const b = crypto.getRandomValues(new Uint8Array(6));
  if (prefix?.length) b.set(prefix.slice(0, 6));
  else b[0] = (b[0] & 0xfc) | 0x02;
  return b;
}

// ---------- Rekenmachine ----------

const FUNCS: Record<string, (x: number) => number> = {
  sqrt: Math.sqrt,
  abs: Math.abs,
  round: Math.round,
  floor: Math.floor,
  ceil: Math.ceil,
  sin: Math.sin,
  cos: Math.cos,
  tan: Math.tan,
  asin: Math.asin,
  acos: Math.acos,
  atan: Math.atan,
  ln: Math.log,
  log: Math.log10,
  log2: Math.log2,
  exp: Math.exp,
};
const CONSTS: Record<string, number> = { pi: Math.PI, e: Math.E, tau: 2 * Math.PI };

/** Een rekensom zonder eval: + - * / % ^ (machten), haakjes, functies en pi/e. 2,5 mag als 2.5. */
export function calc(expr: string): number {
  const src = expr.replace(/(\d),(\d)/g, "$1.$2").replace(/×/g, "*").replace(/÷/g, "/").replace(/−/g, "-");
  let pos = 0;
  const peek = () => {
    while (src[pos] === " ") pos++;
    return src[pos];
  };
  const fail = (): never => {
    throw new Error("calc");
  };
  function primary(): number {
    const c = peek();
    if (c === "(") {
      pos++;
      const v = sum();
      if (peek() !== ")") fail();
      pos++;
      return v;
    }
    if (c === "-" || c === "+") {
      pos++;
      const v = power();
      return c === "-" ? -v : v;
    }
    const num = /^(\d+\.?\d*|\.\d+)(e[+-]?\d+)?/i.exec(src.slice(pos));
    if (num) {
      pos += num[0].length;
      let v = Number(num[0]);
      // 50% is een procent; 10 % 4 is de rest na delen
      if (peek() === "%" && !/^%\s*[\d.(a-z]/i.test(src.slice(pos))) {
        pos++;
        v /= 100;
      }
      return v;
    }
    const id = /^[a-z][a-z0-9]*/i.exec(src.slice(pos));
    if (id) {
      pos += id[0].length;
      const name = id[0].toLowerCase();
      if (name in CONSTS) return CONSTS[name];
      if (name in FUNCS && peek() === "(") return FUNCS[name](primary());
    }
    return fail();
  }
  function power(): number {
    const base = primary();
    if (peek() === "^" || src.startsWith("**", pos)) {
      pos += src[pos] === "^" ? 1 : 2;
      return base ** unaryPower();
    }
    return base;
  }
  function unaryPower(): number {
    const c = peek();
    if (c === "-" || c === "+") {
      pos++;
      const v = unaryPower();
      return c === "-" ? -v : v;
    }
    return power();
  }
  function product(): number {
    let v = power();
    for (;;) {
      const c = peek();
      if (c === "*" && src[pos + 1] !== "*") {
        pos++;
        v *= power();
      } else if (c === "/") {
        pos++;
        v /= power();
      } else if (c === "%") {
        pos++;
        v %= power();
      } else return v;
    }
  }
  function sum(): number {
    let v = product();
    for (;;) {
      const c = peek();
      if (c === "+") {
        pos++;
        v += product();
      } else if (c === "-") {
        pos++;
        v -= product();
      } else return v;
    }
  }
  if (!src.trim()) fail();
  const v = sum();
  if (peek() !== undefined) fail();
  return v;
}

// ---------- HTTP-statuscodes ----------

export const HTTP_STATUS: readonly [number, string][] = [
  [100, "Continue"], [101, "Switching Protocols"], [103, "Early Hints"],
  [200, "OK"], [201, "Created"], [202, "Accepted"], [204, "No Content"], [206, "Partial Content"], [207, "Multi-Status"],
  [301, "Moved Permanently"], [302, "Found"], [303, "See Other"], [304, "Not Modified"], [307, "Temporary Redirect"], [308, "Permanent Redirect"],
  [400, "Bad Request"], [401, "Unauthorized"], [403, "Forbidden"], [404, "Not Found"], [405, "Method Not Allowed"], [406, "Not Acceptable"],
  [408, "Request Timeout"], [409, "Conflict"], [410, "Gone"], [411, "Length Required"], [412, "Precondition Failed"], [413, "Content Too Large"],
  [414, "URI Too Long"], [415, "Unsupported Media Type"], [416, "Range Not Satisfiable"], [418, "I'm a teapot"], [422, "Unprocessable Content"],
  [423, "Locked"], [425, "Too Early"], [426, "Upgrade Required"], [428, "Precondition Required"], [429, "Too Many Requests"],
  [431, "Request Header Fields Too Large"], [451, "Unavailable For Legal Reasons"],
  [500, "Internal Server Error"], [501, "Not Implemented"], [502, "Bad Gateway"], [503, "Service Unavailable"], [504, "Gateway Timeout"],
  [505, "HTTP Version Not Supported"], [507, "Insufficient Storage"], [508, "Loop Detected"], [511, "Network Authentication Required"],
];

// ---------- MIME-types ----------

export const MIME: Record<string, string> = {
  aac: "audio/aac", avif: "image/avif", avi: "video/x-msvideo", bmp: "image/bmp", css: "text/css", csv: "text/csv",
  doc: "application/msword", docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  epub: "application/epub+zip", flac: "audio/flac", gif: "image/gif", gz: "application/gzip", heic: "image/heic",
  htm: "text/html", html: "text/html", ico: "image/vnd.microsoft.icon", ics: "text/calendar", jpeg: "image/jpeg", jpg: "image/jpeg",
  js: "text/javascript", json: "application/json", m4a: "audio/mp4", md: "text/markdown", mjs: "text/javascript", mkv: "video/x-matroska",
  mov: "video/quicktime", mp3: "audio/mpeg", mp4: "video/mp4", mpeg: "video/mpeg", odp: "application/vnd.oasis.opendocument.presentation",
  ods: "application/vnd.oasis.opendocument.spreadsheet", odt: "application/vnd.oasis.opendocument.text", oga: "audio/ogg", ogg: "audio/ogg",
  ogv: "video/ogg", opus: "audio/opus", otf: "font/otf", pdf: "application/pdf", png: "image/png", ppt: "application/vnd.ms-powerpoint",
  pptx: "application/vnd.openxmlformats-officedocument.presentationml.presentation", rar: "application/vnd.rar", rtf: "application/rtf",
  sh: "application/x-sh", srt: "application/x-subrip", svg: "image/svg+xml", tar: "application/x-tar", tif: "image/tiff", tiff: "image/tiff",
  ts: "video/mp2t", ttf: "font/ttf", txt: "text/plain", vtt: "text/vtt", wav: "audio/wav", weba: "audio/webm", webm: "video/webm",
  webp: "image/webp", woff: "font/woff", woff2: "font/woff2", xls: "application/vnd.ms-excel",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", xml: "application/xml", yaml: "application/yaml",
  yml: "application/yaml", zip: "application/zip", "7z": "application/x-7z-compressed",
};
