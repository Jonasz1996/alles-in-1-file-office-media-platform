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
