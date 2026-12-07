// De tools van de assistent uitvoeren (docs/assistent.md): met de sessie van de gebruiker, via
// de eigen API, zoals de server ze beschrijft (app/assistent_tools.py). Een schrijfactie gaat
// alleen na een klik op Toestaan (Assistent.tsx); dat is hier niet te omzeilen: run() krijgt
// de bevestiging als functie en vraagt die bij elke tool met write.
//
// Veiligheid: elk id in een pad moet een uuid zijn (anders kan "../" naar een ander adres
// leiden), ga_naar opent alleen een pad van het platform zelf, en het model ziet alleen een
// ingekorte versie van het antwoord.

import { api, ApiError } from "../api";
import { errorText, t } from "../i18n";
import { navigate } from "../router";
import type { ChatImage, ToolSpec } from "./types";

export const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
/** Zoveel tekens van een antwoord gaan naar het model */
export const MAX_RESULT = 8000;
const MAX_TEXT_BYTES = 200_000;
const PLACEHOLDER = /\{(\w+)\}/g;

export class ToolError extends Error {}

export interface Request {
  method: ToolSpec["method"];
  url: string;
  json?: Record<string, unknown>;
  text?: string;
}

function present(v: unknown): boolean {
  return v !== undefined && v !== null && v !== "";
}

/** De aanvraag voor deze tool met deze argumenten. Gooit ToolError bij een ongeldig id. */
export function buildRequest(spec: ToolSpec, args: Record<string, unknown>): Request {
  const names = [...spec.path.matchAll(PLACEHOLDER)].map((m) => m[1]);
  let path = spec.path;
  if (spec.alt_path && names.some((n) => !present(args[n]))) path = spec.alt_path;
  else {
    for (const n of names) {
      const v = String(args[n] ?? "").trim();
      if (!UUID.test(v)) throw new ToolError(t("assistent.result.badId"));
      path = path.replace(`{${n}}`, encodeURIComponent(v.toLowerCase()));
    }
  }
  const query = new URLSearchParams();
  for (const q of spec.query) {
    if (present(args[q])) query.set(q, String(args[q]));
  }
  const url = query.size ? `${path}?${query}` : path;
  const req: Request = { method: spec.method, url };
  if (spec.raw_body) req.text = String(args[spec.raw_body] ?? "");
  else if (spec.body.length) {
    const json: Record<string, unknown> = {};
    for (const b of spec.body) {
      if (!present(args[b])) continue;
      const v = args[b];
      json[b] = b.endsWith("_id") ? String(v).trim().toLowerCase() : v;
      if (b.endsWith("_id") && !UUID.test(String(json[b]))) throw new ToolError(t("assistent.result.badId"));
    }
    req.json = json;
  }
  return req;
}

/** Een pad binnen het platform (geen ander adres, niet de API), of null. */
export function safePath(p: unknown): string | null {
  if (typeof p !== "string") return null;
  const s = p.trim();
  if (!s.startsWith("/") || s.startsWith("//") || s.includes("\\") || s.length > 500) return null;
  try {
    const url = new URL(s, "https://platform.invalid");
    if (url.origin !== "https://platform.invalid") return null;
    if (/^\/(api|dav|remote\.php|ocs|o|websites\/api)(\/|$)/.test(url.pathname)) return null;
    return url.pathname + url.search + url.hash;
  } catch {
    return null;
  }
}

/** Sleutels die het model niet helpen en veel ruimte kosten (adressen van previews, handtekeningen). */
const NOISE = new Set([
  "preview",
  "previews",
  "thumb",
  "thumbnail",
  "sig",
  "exp",
  "etag",
  "blurhash",
  "url",
  "urls",
  "icon",
]);

/** Een antwoord kleiner maken voor het model: geen ruis, lange tekst en lange lijsten ingekort. */
export function compact(v: unknown, depth = 0): unknown {
  if (typeof v === "string") return v.length > 600 ? `${v.slice(0, 600)}…` : v;
  if (v === null || typeof v !== "object") return v;
  if (depth > 6) return "…";
  if (Array.isArray(v)) {
    const items = v.slice(0, 40).map((x) => compact(x, depth + 1));
    return v.length > 40 ? [...items, `… nog ${v.length - 40}`] : items;
  }
  const out: Record<string, unknown> = {};
  for (const [k, x] of Object.entries(v)) {
    if (NOISE.has(k) || x === null || x === undefined) continue;
    out[k] = compact(x, depth + 1);
  }
  return out;
}

export function clip(s: string, n = MAX_RESULT): string {
  return s.length > n ? `${s.slice(0, n)}… ${t("assistent.result.cut")}` : s;
}

/** De tools met een eigen naam in het woordenboek (assistent.tools.*); assistent.test.ts houdt
 * deze lijst gelijk met het woordenboek en met de server. */
export const KNOWN_TOOLS = [
  "zoeken",
  "map_inhoud",
  "bestand_info",
  "tekst_lezen",
  "bekijk_bestand",
  "ga_naar",
  "map_maken",
  "hernoemen",
  "verplaatsen",
  "kopieren",
  "naar_prullenbak",
  "tekstbestand_maken",
  "agenda_overzicht",
  "agenda_afspraken",
  "agenda_afspraak_maken",
] as const;

export function toolLabel(name: string): string {
  if (!(KNOWN_TOOLS as readonly string[]).includes(name)) return name;
  return t(`assistent.tools.${name}` as Parameters<typeof t>[0]);
}

/** Wat er gebeurt als de gebruiker toestaat, met namen in plaats van id's. */
export interface Preview {
  title: string;
  lines: string[];
  text?: string;
}

const nameCache = new Map<string, string>();

/** De naam van een map of bestand (voor de bevestiging); bij een fout het id zelf. */
export async function nameOf(id: unknown): Promise<string> {
  const s = String(id ?? "");
  if (!UUID.test(s)) return s;
  const hit = nameCache.get(s);
  if (hit) return hit;
  try {
    const n = await api.request<{ name: string; parent_id?: string | null }>("GET", `/api/v1/files/${s}`);
    // De hoofdmap heeft geen naam
    const name = n.parent_id ? n.name : n.name || t("assistent.root");
    nameCache.set(s, name);
    return name;
  } catch {
    return s;
  }
}

export async function describe(spec: ToolSpec, args: Record<string, unknown>): Promise<Preview> {
  const lines: string[] = [];
  if (present(args.id)) lines.push(t("assistent.confirm.target", { name: await nameOf(args.id) }));
  if (present(args.map_id)) lines.push(t("assistent.confirm.into", { name: await nameOf(args.map_id) }));
  if (present(args.parent_id)) lines.push(t("assistent.confirm.into", { name: await nameOf(args.parent_id) }));
  if (present(args.name)) lines.push(t("assistent.confirm.newName", { name: String(args.name) }));
  if (present(args.summary)) lines.push(String(args.summary));
  if (present(args.start)) {
    lines.push(t("assistent.confirm.when", { when: [args.start, args.end].filter(present).map(String).join(" – ") }));
  }
  if (present(args.location)) lines.push(String(args.location));
  const text = spec.raw_body
    ? String(args[spec.raw_body] ?? "")
    : present(args.description)
      ? String(args.description)
      : undefined;
  return { title: toolLabel(spec.name), lines, text: text ? clip(text, 1500) : undefined };
}

export interface Outcome {
  content: string;
  images?: ChatImage[];
  ok: boolean;
}

const TEXT_TYPES = /^(text\/|application\/(json|xml|javascript|x-ndjson|x-yaml|yaml|csv|x-sh|sql|toml))/;

/** Voert één tool uit. confirm() vraagt de gebruiker (alleen bij schrijven). */
export async function run(
  spec: ToolSpec,
  args: Record<string, unknown>,
  confirm: () => Promise<boolean>,
): Promise<Outcome> {
  try {
    if (spec.kind === "navigate") {
      const path = safePath(args.pad);
      if (!path) return { content: t("assistent.result.badPath"), ok: false };
      navigate(path);
      return { content: t("assistent.result.navigated", { path }), ok: true };
    }
    if (spec.kind === "image") {
      const id = String(args.id ?? "")
        .trim()
        .toLowerCase();
      if (!UUID.test(id)) return { content: t("assistent.result.badId"), ok: false };
      const name = await nameOf(id);
      return { content: t("assistent.result.image", { name }), images: [{ file_id: id, label: name }], ok: true };
    }
    const req = buildRequest(spec, args);
    if (spec.write && !(await confirm())) return { content: t("assistent.result.denied"), ok: false };
    if (spec.kind === "text" && req.method === "GET") {
      const res = await api.rawRequest(req.url, { headers: { Range: `bytes=0-${MAX_TEXT_BYTES - 1}` } });
      const type = (res.headers.get("Content-Type") ?? "").split(";")[0].trim();
      if (type && !TEXT_TYPES.test(type)) {
        await res.body?.cancel();
        return { content: t("assistent.result.notText", { type }), ok: false };
      }
      return { content: clip(await res.text()), ok: true };
    }
    let value: unknown;
    if (req.text !== undefined) {
      const res = await api.rawRequest(req.url, {
        method: req.method,
        body: req.text,
        headers: { "Content-Type": "text/plain; charset=utf-8" },
      });
      value = res.status === 204 ? null : await res.json();
    } else {
      value = await api.request<unknown>(req.method, req.url, req.json);
    }
    const content = value === undefined || value === null ? "OK" : JSON.stringify(compact(value));
    return { content: clip(content), ok: true };
  } catch (e) {
    if (e instanceof ToolError) return { content: e.message, ok: false };
    if (e instanceof ApiError || e instanceof Error) return { content: `Fout: ${errorText(e)}`, ok: false };
    throw e;
  }
}
