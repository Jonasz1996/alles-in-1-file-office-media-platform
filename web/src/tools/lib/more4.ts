// De vierde reeks hulpjes uit IT-Tools (7-12): lijsten omzetten, URL's ontleden, Outlook-
// Safelinks, e-mailadressen gelijkmaken, een willekeurige poort, IPv4 omzetten en een bereik in
// CIDR's, ETA, telefoonnummers, SVG-placeholders, metatags, ASCII-art en benchmarks. Alles in de
// browser.

import { intToIp, ipToInt } from "./conv";

// --- Lijst omzetten -------------------------------------------------------------------------

export interface ListOptions {
  trim: boolean;
  unique: boolean;
  removeEmpty: boolean;
  sort: "" | "asc" | "desc";
  reverse: boolean;
  lower: boolean;
  upper: boolean;
  prefix: string;
  suffix: string;
  wrap: string; // bijv. ' of "
  separator: string; // tussen de items ("\n" = één per regel)
  splitOn: string; // waarop de invoer splitst ("" = regels)
}

export const LIST_DEFAULTS: ListOptions = {
  trim: true,
  unique: false,
  removeEmpty: true,
  sort: "",
  reverse: false,
  lower: false,
  upper: false,
  prefix: "",
  suffix: "",
  wrap: "",
  separator: ", ",
  splitOn: "",
};

export function convertList(text: string, o: ListOptions): string {
  let items = o.splitOn ? text.split(o.splitOn) : text.split(/\r?\n/);
  if (o.trim) items = items.map((x) => x.trim());
  if (o.removeEmpty) items = items.filter((x) => x !== "");
  if (o.lower) items = items.map((x) => x.toLowerCase());
  if (o.upper) items = items.map((x) => x.toUpperCase());
  if (o.unique) items = [...new Set(items)];
  if (o.sort) items.sort((a, b) => a.localeCompare(b, undefined, { numeric: true }) * (o.sort === "desc" ? -1 : 1));
  if (o.reverse) items.reverse();
  return items.map((x) => `${o.prefix}${o.wrap}${x}${o.wrap}${o.suffix}`).join(o.separator.replace(/\\n/g, "\n").replace(/\\t/g, "\t"));
}

// --- URL ------------------------------------------------------------------------------------

export interface UrlParts {
  protocol: string;
  username: string;
  password: string;
  hostname: string;
  port: string;
  pathname: string;
  search: string;
  hash: string;
  origin: string;
  params: [string, string][];
}

export function parseUrl(text: string): UrlParts {
  const u = new URL(text.trim());
  return {
    protocol: u.protocol,
    username: decodeURIComponent(u.username),
    password: decodeURIComponent(u.password),
    hostname: u.hostname,
    port: u.port,
    pathname: decodeURIComponent(u.pathname),
    search: u.search,
    hash: u.hash,
    origin: u.origin,
    params: [...u.searchParams.entries()],
  };
}

/** Een Outlook Safelink (…safelinks.protection.outlook.com/?url=…) naar het echte adres. */
export function decodeSafelink(text: string): string | null {
  try {
    const u = new URL(text.trim());
    if (!/safelinks\.protection\.outlook\.com$/i.test(u.hostname)) return null;
    return u.searchParams.get("url");
  } catch {
    return null;
  }
}

// --- E-mail ---------------------------------------------------------------------------------

const GMAIL = new Set(["gmail.com", "googlemail.com"]);
const PLUS = new Set(["gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "icloud.com", "me.com", "protonmail.com", "proton.me", "fastmail.com", "yahoo.com"]);

/** Een e-mailadres gelijkgemaakt: kleine letters, zonder +label en (Gmail) zonder punten. */
export function normalizeEmail(email: string): string | null {
  const m = /^\s*([^@\s]+)@([^@\s]+\.[^@\s]+)\s*$/.exec(email);
  if (!m) return null;
  let local = m[1].toLowerCase();
  let domain = m[2].toLowerCase();
  if (PLUS.has(domain)) local = local.split("+")[0];
  if (domain === "yahoo.com") local = local.split("-")[0];
  if (GMAIL.has(domain)) {
    local = local.replace(/\./g, "");
    domain = "gmail.com";
  }
  return `${local}@${domain}`;
}

// --- Poorten --------------------------------------------------------------------------------

/** Een willekeurige vrije poort buiten de bekende (1024–49151 zonder de gangbare, of 49152+). */
export function randomPort(rand: () => number = Math.random, dynamic = false): number {
  const busy = new Set([1433, 1521, 1883, 2049, 2121, 2222, 2375, 2376, 3000, 3306, 3389, 4443, 5000, 5432, 5672, 5900, 6379, 6443, 8000, 8008, 8080, 8081, 8088, 8443, 8888, 9000, 9090, 9200, 9443, 11211, 27017]);
  const [lo, hi] = dynamic ? [49152, 65535] : [1024, 49151];
  for (;;) {
    const p = lo + Math.floor(rand() * (hi - lo + 1));
    if (!busy.has(p)) return p;
  }
}

// --- IPv4 -----------------------------------------------------------------------------------

export interface Ipv4Forms {
  dotted: string;
  decimal: string;
  hex: string;
  binary: string;
  octal: string;
  ipv6: string;
}

/** Een IPv4-adres in elke vorm (punten, getal, 0x…, binair) naar alle vormen. */
export function ipv4Forms(text: string): Ipv4Forms {
  const s = text.trim();
  let n: number;
  if (/^\d+\.\d+\.\d+\.\d+$/.test(s)) n = ipToInt(s);
  else if (/^0x[0-9a-f]{1,8}$/i.test(s)) n = parseInt(s, 16);
  else if (/^[01]{32}$/.test(s.replace(/[.\s]/g, ""))) n = parseInt(s.replace(/[.\s]/g, ""), 2);
  else if (/^\d+$/.test(s) && Number(s) <= 0xffffffff) n = Number(s);
  else throw new Error("ipv4");
  const dotted = intToIp(n);
  const hex = n.toString(16).padStart(8, "0");
  return {
    dotted,
    decimal: String(n),
    hex: `0x${hex.toUpperCase()}`,
    binary: n
      .toString(2)
      .padStart(32, "0")
      .replace(/(.{8})(?!$)/g, "$1."),
    octal: dotted
      .split(".")
      .map((x) => `0${Number(x).toString(8)}`)
      .join("."),
    ipv6: `::ffff:${hex.slice(0, 4)}:${hex.slice(4)}`,
  };
}

/** Het kleinste stel CIDR-blokken dat precies van start tot en met end loopt. */
export function rangeToCidrs(start: string, end: string): string[] {
  let a = ipToInt(start);
  const b = ipToInt(end);
  if (a > b) throw new Error("bereik");
  const out: string[] = [];
  while (a <= b) {
    let size = 32;
    while (size > 0) {
      const block = 2 ** (32 - (size - 1));
      if (a % block !== 0 || a + block - 1 > b) break;
      size--;
    }
    out.push(`${intToIp(a)}/${size}`);
    a += 2 ** (32 - size);
  }
  return out;
}

// --- ETA ------------------------------------------------------------------------------------

/** Hoe lang nog: total stuks, done klaar na elapsedS seconden. null als nog niets klaar is. */
export function eta(total: number, done: number, elapsedS: number, now = new Date()): { leftS: number; perS: number; at: Date } | null {
  if (done <= 0 || elapsedS <= 0 || total <= 0) return null;
  const perS = done / elapsedS;
  const leftS = Math.max(0, (total - done) / perS);
  return { leftS, perS, at: new Date(now.getTime() + leftS * 1000) };
}

export function duration(s: number): string {
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = Math.round(s % 60);
  return [d ? `${d}d` : "", h ? `${h}u` : "", m ? `${m}m` : "", `${sec}s`].filter(Boolean).join(" ");
}

// --- Telefoonnummers ------------------------------------------------------------------------

/** Landcodes en de lengte van het nationale nummer (zonder 0), voor de landen die we vaak zien. */
export const PHONE_COUNTRIES: Record<string, { code: string; min: number; max: number; name: string }> = {
  BE: { code: "32", min: 8, max: 9, name: "België" },
  NL: { code: "31", min: 9, max: 9, name: "Nederland" },
  FR: { code: "33", min: 9, max: 9, name: "Frankrijk" },
  DE: { code: "49", min: 6, max: 13, name: "Duitsland" },
  LU: { code: "352", min: 4, max: 11, name: "Luxemburg" },
  GB: { code: "44", min: 9, max: 10, name: "Verenigd Koninkrijk" },
  ES: { code: "34", min: 9, max: 9, name: "Spanje" },
  IT: { code: "39", min: 6, max: 11, name: "Italië" },
  PT: { code: "351", min: 9, max: 9, name: "Portugal" },
  CH: { code: "41", min: 9, max: 9, name: "Zwitserland" },
  AT: { code: "43", min: 4, max: 13, name: "Oostenrijk" },
  PL: { code: "48", min: 9, max: 9, name: "Polen" },
  US: { code: "1", min: 10, max: 10, name: "Verenigde Staten / Canada" },
};

export interface Phone {
  country: string | null;
  e164: string;
  international: string;
  national: string;
  mobile: boolean | null;
  valid: boolean;
}

function group(digits: string, sizes: number[]): string {
  const out: string[] = [];
  let i = 0;
  for (const n of sizes) {
    if (i >= digits.length) break;
    out.push(digits.slice(i, i + n));
    i += n;
  }
  if (i < digits.length) out.push(digits.slice(i));
  return out.join(" ");
}

/** Een telefoonnummer ontleden: met +landcode of 00, of nationaal met het standaardland. */
export function parsePhone(text: string, defaultCountry = "BE"): Phone {
  let s = text.replace(/[\s().\-/]/g, "");
  if (s.startsWith("00")) s = `+${s.slice(2)}`;
  let country: string | null = null;
  let national = "";
  if (s.startsWith("+")) {
    const digits = s.slice(1);
    for (const [cc, c] of Object.entries(PHONE_COUNTRIES).sort((a, b) => b[1].code.length - a[1].code.length)) {
      if (digits.startsWith(c.code)) {
        country = cc;
        national = digits.slice(c.code.length);
        break;
      }
    }
    if (!country) return { country: null, e164: s, international: s, national: s, mobile: null, valid: /^\+\d{7,15}$/.test(s) };
  } else {
    country = defaultCountry;
    national = s.replace(/^0/, "");
  }
  if (!/^\d+$/.test(national)) return { country, e164: s, international: s, national: s, mobile: null, valid: false };
  const c = PHONE_COUNTRIES[country];
  const valid = national.length >= c.min && national.length <= c.max;
  let mobile: boolean | null = null;
  let nat = `0${national}`;
  let intl = `+${c.code} ${national}`;
  if (country === "BE") {
    mobile = national.length === 9 && national.startsWith("4");
    nat = mobile ? `0${group(national, [3, 2, 2, 2])}` : /^[2349]/.test(national) ? `0${group(national, [1, 3, 2, 2])}` : `0${group(national, [2, 2, 2, 2])}`;
    intl = `+32 ${mobile ? group(national, [3, 2, 2, 2]) : /^[2349]/.test(national) ? group(national, [1, 3, 2, 2]) : group(national, [2, 2, 2, 2])}`;
  } else if (country === "NL") {
    mobile = national.startsWith("6");
    nat = mobile ? `06 ${group(national.slice(1), [2, 2, 2, 2])}` : `0${group(national, [2, 3, 4])}`;
    intl = mobile ? `+31 6 ${group(national.slice(1), [2, 2, 2, 2])}` : `+31 ${group(national, [2, 3, 4])}`;
  } else if (country === "FR") {
    mobile = /^[67]/.test(national);
    nat = `0${group(national, [1, 2, 2, 2, 2])}`;
    intl = `+33 ${group(national, [1, 2, 2, 2, 2])}`;
  } else if (country === "US") {
    nat = `(${national.slice(0, 3)}) ${national.slice(3, 6)}-${national.slice(6)}`;
    intl = `+1 ${national.slice(0, 3)} ${national.slice(3, 6)} ${national.slice(6)}`;
  }
  return { country, e164: `+${c.code}${national}`, international: intl, national: nat, mobile, valid };
}

// --- SVG-placeholder ------------------------------------------------------------------------

export function svgPlaceholder(o: { width: number; height: number; bg: string; fg: string; text: string; fontSize: number }): string {
  const text = (o.text || `${o.width}×${o.height}`).replace(/&/g, "&amp;").replace(/</g, "&lt;");
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${o.width}" height="${o.height}" viewBox="0 0 ${o.width} ${o.height}"><rect width="100%" height="100%" fill="${o.bg}"/><text x="50%" y="50%" fill="${o.fg}" font-family="sans-serif" font-size="${o.fontSize}" text-anchor="middle" dominant-baseline="middle">${text}</text></svg>`;
}

// --- Metatags -------------------------------------------------------------------------------

export interface MetaInput {
  title: string;
  description: string;
  url: string;
  image: string;
  siteName: string;
  type: "website" | "article";
  twitter: string;
  themeColor: string;
}

export function metaTags(m: MetaInput): string {
  const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");
  const out: string[] = [];
  if (m.title) out.push(`<title>${esc(m.title)}</title>`, `<meta property="og:title" content="${esc(m.title)}">`, `<meta name="twitter:title" content="${esc(m.title)}">`);
  if (m.description)
    out.push(`<meta name="description" content="${esc(m.description)}">`, `<meta property="og:description" content="${esc(m.description)}">`, `<meta name="twitter:description" content="${esc(m.description)}">`);
  out.push(`<meta property="og:type" content="${m.type}">`);
  if (m.url) out.push(`<meta property="og:url" content="${esc(m.url)}">`, `<link rel="canonical" href="${esc(m.url)}">`);
  if (m.siteName) out.push(`<meta property="og:site_name" content="${esc(m.siteName)}">`);
  if (m.image) out.push(`<meta property="og:image" content="${esc(m.image)}">`, `<meta name="twitter:image" content="${esc(m.image)}">`);
  out.push(`<meta name="twitter:card" content="${m.image ? "summary_large_image" : "summary"}">`);
  if (m.twitter) out.push(`<meta name="twitter:site" content="${esc(m.twitter.startsWith("@") ? m.twitter : `@${m.twitter}`)}">`);
  if (m.themeColor) out.push(`<meta name="theme-color" content="${esc(m.themeColor)}">`);
  return out.join("\n");
}

// --- ASCII-art (eigen blokletters, 5 regels hoog) -------------------------------------------

const FONT: Record<string, string[]> = {
  A: [" ### ", "#   #", "#####", "#   #", "#   #"],
  B: ["#### ", "#   #", "#### ", "#   #", "#### "],
  C: [" ####", "#    ", "#    ", "#    ", " ####"],
  D: ["#### ", "#   #", "#   #", "#   #", "#### "],
  E: ["#####", "#    ", "#### ", "#    ", "#####"],
  F: ["#####", "#    ", "#### ", "#    ", "#    "],
  G: [" ####", "#    ", "#  ##", "#   #", " ####"],
  H: ["#   #", "#   #", "#####", "#   #", "#   #"],
  I: ["#####", "  #  ", "  #  ", "  #  ", "#####"],
  J: ["#####", "    #", "    #", "#   #", " ### "],
  K: ["#   #", "#  # ", "###  ", "#  # ", "#   #"],
  L: ["#    ", "#    ", "#    ", "#    ", "#####"],
  M: ["#   #", "## ##", "# # #", "#   #", "#   #"],
  N: ["#   #", "##  #", "# # #", "#  ##", "#   #"],
  O: [" ### ", "#   #", "#   #", "#   #", " ### "],
  P: ["#### ", "#   #", "#### ", "#    ", "#    "],
  Q: [" ### ", "#   #", "# # #", "#  # ", " ## #"],
  R: ["#### ", "#   #", "#### ", "#  # ", "#   #"],
  S: [" ####", "#    ", " ### ", "    #", "#### "],
  T: ["#####", "  #  ", "  #  ", "  #  ", "  #  "],
  U: ["#   #", "#   #", "#   #", "#   #", " ### "],
  V: ["#   #", "#   #", "#   #", " # # ", "  #  "],
  W: ["#   #", "#   #", "# # #", "## ##", "#   #"],
  X: ["#   #", " # # ", "  #  ", " # # ", "#   #"],
  Y: ["#   #", " # # ", "  #  ", "  #  ", "  #  "],
  Z: ["#####", "   # ", "  #  ", " #   ", "#####"],
  "0": [" ### ", "#  ##", "# # #", "##  #", " ### "],
  "1": ["  #  ", " ##  ", "  #  ", "  #  ", " ### "],
  "2": [" ### ", "#   #", "  ## ", " #   ", "#####"],
  "3": ["#### ", "    #", " ### ", "    #", "#### "],
  "4": ["#   #", "#   #", "#####", "    #", "    #"],
  "5": ["#####", "#    ", "#### ", "    #", "#### "],
  "6": [" ### ", "#    ", "#### ", "#   #", " ### "],
  "7": ["#####", "    #", "   # ", "  #  ", "  #  "],
  "8": [" ### ", "#   #", " ### ", "#   #", " ### "],
  "9": [" ### ", "#   #", " ####", "    #", " ### "],
  " ": ["   ", "   ", "   ", "   ", "   "],
  ".": ["  ", "  ", "  ", "  ", "# "],
  ",": ["  ", "  ", "  ", " #", "# "],
  "!": ["#", "#", "#", " ", "#"],
  "?": [" ### ", "#   #", "  ## ", "     ", "  #  "],
  "-": ["    ", "    ", "####", "    ", "    "],
  ":": [" ", "#", " ", "#", " "],
};

export function asciiArt(text: string, char = "#"): string {
  const rows = ["", "", "", "", ""];
  for (const ch of text.toUpperCase().normalize("NFKD").replace(/[̀-ͯ]/g, "")) {
    const glyph = FONT[ch] ?? FONT["?"];
    for (let r = 0; r < 5; r++) rows[r] += `${glyph[r]} `;
  }
  return rows
    .map((r) => (char === "#" ? r : r.replace(/#/g, char)).trimEnd())
    .join("\n");
}

// --- Benchmark ------------------------------------------------------------------------------

export interface BenchStats {
  name: string;
  n: number;
  mean: number;
  median: number;
  min: number;
  max: number;
  stdev: number;
  vsBest: number; // × trager dan de snelste (1 = de snelste)
}

/** Statistiek per reeks metingen (getallen gescheiden door komma, spatie of regel). */
export function benchmark(series: { name: string; values: string }[]): BenchStats[] {
  const parsed = series
    .map((s) => ({ name: s.name, v: s.values.split(/[\s,;]+/).filter(Boolean).map(Number).filter(Number.isFinite) }))
    .filter((s) => s.v.length);
  const stats = parsed.map(({ name, v }) => {
    const sorted = [...v].sort((a, b) => a - b);
    const n = v.length;
    const mean = v.reduce((a, b) => a + b, 0) / n;
    const median = n % 2 ? sorted[(n - 1) / 2] : (sorted[n / 2 - 1] + sorted[n / 2]) / 2;
    const stdev = n > 1 ? Math.sqrt(v.reduce((a, b) => a + (b - mean) ** 2, 0) / (n - 1)) : 0;
    return { name, n, mean, median, min: sorted[0], max: sorted[n - 1], stdev, vsBest: 1 };
  });
  const best = Math.min(...stats.map((s) => s.mean));
  for (const s of stats) s.vsBest = best > 0 ? s.mean / best : 1;
  return stats.sort((a, b) => a.mean - b.mean);
}
