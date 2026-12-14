// Het rekenwerk van de derde reeks hulpjes uit IT-Tools: JSON vergelijken, SQL opmaken en een
// user-agent lezen. Zonder bibliotheken.

export type JsonChange = { path: string; kind: "added" | "removed" | "changed"; from?: unknown; to?: unknown };

function isObject(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function key(path: string, k: string): string {
  return /^[A-Za-z_$][\w$]*$/.test(k) ? `${path}.${k}` : `${path}[${JSON.stringify(k)}]`;
}

/** De verschillen tussen twee JSON-waarden, met een pad als $.a.b[2]. Volgorde van sleutels telt
 * niet; die van een lijst wel. */
export function jsonDiff(a: unknown, b: unknown, path = "$", out: JsonChange[] = []): JsonChange[] {
  if (Array.isArray(a) && Array.isArray(b)) {
    const n = Math.max(a.length, b.length);
    for (let i = 0; i < n; i++) {
      const p = `${path}[${i}]`;
      if (i >= a.length) out.push({ path: p, kind: "added", to: b[i] });
      else if (i >= b.length) out.push({ path: p, kind: "removed", from: a[i] });
      else jsonDiff(a[i], b[i], p, out);
    }
  } else if (isObject(a) && isObject(b)) {
    for (const k of Object.keys(a)) {
      if (!(k in b)) out.push({ path: key(path, k), kind: "removed", from: a[k] });
      else jsonDiff(a[k], b[k], key(path, k), out);
    }
    for (const k of Object.keys(b)) if (!(k in a)) out.push({ path: key(path, k), kind: "added", to: b[k] });
  } else if (JSON.stringify(a) !== JSON.stringify(b)) {
    out.push({ path, kind: "changed", from: a, to: b });
  }
  return out;
}

const CLAUSES = [
  "SELECT",
  "FROM",
  "WHERE",
  "GROUP BY",
  "ORDER BY",
  "HAVING",
  "LIMIT",
  "OFFSET",
  "UNION ALL",
  "UNION",
  "INSERT INTO",
  "VALUES",
  "UPDATE",
  "SET",
  "DELETE FROM",
  "RETURNING",
  "LEFT OUTER JOIN",
  "RIGHT OUTER JOIN",
  "FULL OUTER JOIN",
  "LEFT JOIN",
  "RIGHT JOIN",
  "INNER JOIN",
  "CROSS JOIN",
  "FULL JOIN",
  "JOIN",
  "WITH",
];
const KEYWORDS = new Set(
  (
    "AND OR NOT NULL IS IN AS ON BY ASC DESC DISTINCT CASE WHEN THEN ELSE END LIKE ILIKE BETWEEN EXISTS " +
    "ALL ANY COUNT SUM AVG MIN MAX COALESCE CAST TRUE FALSE INTO OUTER INNER LEFT RIGHT FULL CROSS JOIN " +
    "SELECT FROM WHERE GROUP ORDER HAVING LIMIT OFFSET UNION INSERT VALUES UPDATE SET DELETE RETURNING WITH " +
    "CREATE TABLE INDEX PRIMARY KEY REFERENCES DEFAULT DROP ALTER ADD COLUMN"
  ).split(" "),
);

const FUNCS = new Set(["COUNT", "SUM", "AVG", "MIN", "MAX", "COALESCE", "CAST"]);

type Tok = { t: "word" | "str" | "comment" | "punct" | "space"; v: string };

function tokens(sql: string): Tok[] {
  const out: Tok[] = [];
  const re = /\s+|--[^\n]*|\/\*[\s\S]*?\*\/|'(?:[^']|'')*'?|"(?:[^"]|"")*"?|`[^`]*`?|[A-Za-z_][\w$]*|\d+(?:\.\d+)?|::|<>|!=|<=|>=|\|\||[^\s]/g;
  for (const m of sql.matchAll(re)) {
    const v = m[0];
    if (/^\s/.test(v)) out.push({ t: "space", v });
    else if (v.startsWith("--") || v.startsWith("/*")) out.push({ t: "comment", v });
    else if (/^['"`]/.test(v)) out.push({ t: "str", v });
    else if (/^[A-Za-z_]/.test(v)) out.push({ t: "word", v });
    else out.push({ t: "punct", v });
  }
  return out;
}

/** SQL leesbaar: hoofdletters voor sleutelwoorden, elke clausule op een eigen regel, de kolommen
 * na SELECT en AND/OR ingesprongen. Strings en commentaar blijven zoals ze zijn. */
export function formatSql(sql: string, indent = 2): string {
  const pad = " ".repeat(indent);
  const toks = tokens(sql).filter((x) => x.t !== "space");
  const lines: string[] = [];
  let line = "";
  let depth = 0;
  let inSelect = false;
  const base = () => pad.repeat(depth);
  const flush = () => {
    if (line.trim()) lines.push(line.replace(/\s+$/, ""));
    line = "";
  };
  for (let i = 0; i < toks.length; i++) {
    const tok = toks[i];
    if (tok.t === "word") {
      // De langste clausule die hier begint
      const ahead = toks
        .slice(i, i + 3)
        .map((x) => (x.t === "word" ? x.v.toUpperCase() : "\u0000"))
        .join(" ");
      const clause = CLAUSES.find((c) => ahead === c || ahead.startsWith(`${c} `));
      if (clause) {
        flush();
        line = base() + clause;
        i += clause.split(" ").length - 1;
        inSelect = clause === "SELECT";
        if (inSelect || clause === "SET" || clause === "VALUES") {
          flush();
          line = base() + pad;
        } else line += " ";
        continue;
      }
      const up = tok.v.toUpperCase();
      if ((up === "AND" || up === "OR") && !inSelect) {
        flush();
        line = `${base() + pad + up} `;
        continue;
      }
      line += `${KEYWORDS.has(up) ? up : tok.v} `;
    } else if (tok.t === "punct") {
      if (tok.v === ",") {
        line = `${line.replace(/\s+$/, "")},`;
        if (inSelect && depth === 0) {
          flush();
          line = base() + pad;
        } else line += " ";
      } else if (tok.v === "(") {
        const prev = toks[i - 1];
        const fn = prev?.t === "word" && (!KEYWORDS.has(prev.v.toUpperCase()) || FUNCS.has(prev.v.toUpperCase()));
        line = `${fn ? line.replace(/\s+$/, "") : line}(`;
        depth++;
      } else if (tok.v === ")") {
        depth = Math.max(0, depth - 1);
        line = `${line.replace(/\s+$/, "")}) `;
      } else if (tok.v === ";") {
        line = `${line.replace(/\s+$/, "")};`;
        flush();
        lines.push("");
        inSelect = false;
      } else if (tok.v === "." || tok.v === "::") {
        line = line.replace(/\s+$/, "") + tok.v;
      } else line += `${tok.v} `;
    } else {
      line += `${tok.v} `;
    }
  }
  flush();
  while (lines.length && lines[lines.length - 1] === "") lines.pop();
  return lines.join("\n");
}

export interface UserAgent {
  browser: string;
  version: string;
  engine: string;
  os: string;
  device: "mobiel" | "tablet" | "computer" | "bot";
}

function pick(ua: string, re: RegExp): string {
  return re.exec(ua)?.[1] ?? "";
}

/** De browser, versie, engine, het besturingssysteem en het soort toestel uit een user-agent. */
export function parseUserAgent(ua: string): UserAgent {
  const browsers: [string, RegExp][] = [
    ["Edge", /Edg(?:e|A|iOS)?\/([\d.]+)/],
    ["Opera", /(?:OPR|Opera)\/([\d.]+)/],
    ["Samsung Internet", /SamsungBrowser\/([\d.]+)/],
    ["Vivaldi", /Vivaldi\/([\d.]+)/],
    ["Firefox", /(?:Firefox|FxiOS)\/([\d.]+)/],
    ["Chrome", /(?:Chrome|CriOS)\/([\d.]+)/],
    ["Safari", /Version\/([\d.]+).*Safari/],
  ];
  const bot = /bot|crawl|spider|slurp|curl\/|wget\//i.test(ua);
  let browser = "";
  let version = "";
  for (const [name, re] of browsers) {
    const v = pick(ua, re);
    if (v) {
      browser = name;
      version = v;
      break;
    }
  }
  if (!browser && /curl\/([\d.]+)/.test(ua)) [browser, version] = ["curl", pick(ua, /curl\/([\d.]+)/)];
  const engine = /Gecko\/\d/.test(ua) && /Firefox/.test(ua)
    ? "Gecko"
    : /AppleWebKit/.test(ua) && /(Chrome|CriOS|Edg|OPR|SamsungBrowser)/.test(ua) && !/(iPhone|iPad|iPod)/.test(ua)
      ? "Blink"
      : /AppleWebKit/.test(ua)
        ? "WebKit"
        : "";
  let os = "";
  if (/Windows NT 10/.test(ua)) os = "Windows 10/11";
  else if (/Windows NT ([\d.]+)/.test(ua)) os = `Windows NT ${pick(ua, /Windows NT ([\d.]+)/)}`;
  else if (/(iPhone|iPad|iPod)/.test(ua)) os = `iOS ${pick(ua, /OS ([\d_]+)/).replace(/_/g, ".")}`.trim();
  else if (/Android/.test(ua)) os = `Android ${pick(ua, /Android ([\d.]+)/)}`.trim();
  else if (/CrOS/.test(ua)) os = "ChromeOS";
  else if (/Mac OS X/.test(ua)) os = `macOS ${pick(ua, /Mac OS X ([\d_]+)/).replace(/_/g, ".")}`.trim();
  else if (/Web0S|webOS/.test(ua)) os = "webOS";
  else if (/Linux/.test(ua)) os = "Linux";
  const device: UserAgent["device"] = bot
    ? "bot"
    : /iPad|Tablet/.test(ua) || (/Android/.test(ua) && !/Mobile/.test(ua))
      ? "tablet"
      : /Mobi|iPhone|iPod/.test(ua)
        ? "mobiel"
        : "computer";
  return { browser, version, engine, os, device };
}

// --- Wachtwoordsterkte ------------------------------------------------------------------------

const COMMON = ["password", "wachtwoord", "welkom", "qwerty", "azerty", "admin", "letmein", "123456", "abc123", "iloveyou", "monkey", "dragon", "football", "voetbal", "zomer", "winter"];

export interface Strength {
  bits: number;
  label: "veryWeak" | "weak" | "fair" | "strong" | "veryStrong";
  seconds: number;
  notes: string[];
}

/** Een ruwe schatting (zoals IT-Tools): de tekens die erin voorkomen en de lengte geven de bits;
 * herhaling, reeksen en bekende woorden halen er af. Seconden: bij 10 miljard pogingen per
 * seconde, de helft van alle mogelijkheden. */
export function passwordStrength(pw: string): Strength {
  const notes: string[] = [];
  let pool = 0;
  if (/[a-z]/.test(pw)) pool += 26;
  if (/[A-Z]/.test(pw)) pool += 26;
  if (/\d/.test(pw)) pool += 10;
  if (/[^A-Za-z0-9]/.test(pw)) pool += 33;
  const chars = [...pw];
  let bits = chars.length && pool ? chars.length * Math.log2(pool) : 0;
  const lower = pw.toLowerCase();
  if (COMMON.some((w) => lower.includes(w))) {
    bits = Math.min(bits, 10 + Math.max(0, chars.length - 8) * 2);
    notes.push("common");
  }
  if (/(.)\1{2,}/.test(pw)) {
    bits *= 0.75;
    notes.push("repeat");
  }
  if (/(?:0123|1234|2345|3456|4567|5678|6789|abcd|bcde|cdef|qwer|asdf|azer)/i.test(pw)) {
    bits *= 0.8;
    notes.push("sequence");
  }
  if (chars.length < 12) notes.push("short");
  bits = Math.round(bits);
  const label = bits < 28 ? "veryWeak" : bits < 40 ? "weak" : bits < 60 ? "fair" : bits < 90 ? "strong" : "veryStrong";
  return { bits, label, seconds: 2 ** bits / 2 / 1e10, notes };
}

// --- Percentage --------------------------------------------------------------------------------

export const percentOf = (pct: number, of: number) => (pct / 100) * of;
export const whatPercent = (part: number, whole: number) => (whole === 0 ? Number.NaN : (part / whole) * 100);
export const percentChange = (from: number, to: number) => (from === 0 ? Number.NaN : ((to - from) / Math.abs(from)) * 100);

// --- IBAN --------------------------------------------------------------------------------------

/** De lengte van een IBAN per land (de gangbare in Europa; een ander land: alleen mod 97). */
const IBAN_LENGTH: Record<string, number> = {
  AD: 24, AT: 20, BE: 16, BG: 22, CH: 21, CY: 28, CZ: 24, DE: 22, DK: 18, EE: 20, ES: 24, FI: 18,
  FR: 27, GB: 22, GR: 27, HR: 21, HU: 28, IE: 22, IS: 26, IT: 27, LI: 21, LT: 20, LU: 20, LV: 21,
  MC: 27, MT: 31, NL: 18, NO: 15, PL: 28, PT: 25, RO: 24, SE: 24, SI: 19, SK: 24, SM: 27, TR: 26,
};

export interface IbanResult {
  ok: boolean;
  country: string;
  formatted: string;
  reason: "" | "chars" | "length" | "checksum";
}

function mod97(digits: string): number {
  let r = 0;
  for (let i = 0; i < digits.length; i += 7) r = Number(String(r) + digits.slice(i, i + 7)) % 97;
  return r;
}

export function checkIban(input: string): IbanResult {
  const iban = input.replace(/[\s-]/g, "").toUpperCase();
  const country = iban.slice(0, 2);
  const formatted = iban.replace(/(.{4})(?=.)/g, "$1 ");
  if (!/^[A-Z]{2}\d{2}[A-Z0-9]{1,30}$/.test(iban)) return { ok: false, country, formatted, reason: "chars" };
  const want = IBAN_LENGTH[country];
  if (want && iban.length !== want) return { ok: false, country, formatted, reason: "length" };
  const moved = iban.slice(4) + iban.slice(0, 4);
  const digits = moved.replace(/[A-Z]/g, (c) => String(c.charCodeAt(0) - 55));
  return mod97(digits) === 1 ? { ok: true, country, formatted, reason: "" } : { ok: false, country, formatted, reason: "checksum" };
}

// --- Lijsten vergelijken -----------------------------------------------------------------------

export interface ListCompare {
  onlyA: string[];
  onlyB: string[];
  both: string[];
  union: string[];
}

/** Twee lijsten (één item per regel): alleen in A, alleen in B, in beide en samen. Lege regels
 * tellen niet; dubbele één keer; de volgorde is die van het eerste voorkomen. */
export function compareLists(a: string, b: string, ignoreCase = false): ListCompare {
  const norm = (s: string) => (ignoreCase ? s.trim().toLowerCase() : s.trim());
  const items = (text: string) => {
    const seen = new Map<string, string>();
    for (const line of text.split(/\r?\n/)) {
      const k = norm(line);
      if (k && !seen.has(k)) seen.set(k, line.trim());
    }
    return seen;
  };
  const A = items(a);
  const B = items(b);
  const onlyA = [...A].filter(([k]) => !B.has(k)).map(([, v]) => v);
  const onlyB = [...B].filter(([k]) => !A.has(k)).map(([, v]) => v);
  const both = [...A].filter(([k]) => B.has(k)).map(([, v]) => v);
  return { onlyA, onlyB, both, union: [...A.values(), ...onlyB] };
}
