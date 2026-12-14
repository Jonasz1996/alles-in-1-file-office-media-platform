// De tools van de assistent uitvoeren (docs/assistent.md): met de sessie van de gebruiker, via
// de eigen API, zoals de server ze beschrijft (app/assistent_tools.py). Een schrijfactie gaat
// alleen na een klik op Toestaan (Assistent.tsx); dat is hier niet te omzeilen: run() krijgt
// de bevestiging als functie en vraagt die bij elke tool met write.
//
// Veiligheid: elk id in een pad moet een uuid zijn en elke andere padparameter een eenvoudige
// naam (anders kan "../" naar een ander adres leiden), ga_naar opent alleen een pad van het
// platform zelf, en het model ziet alleen een ingekorte versie van het antwoord.

import { api, ApiError, type FileNode } from "../api";
import { errorText, t } from "../i18n";
import { nodeHref } from "../links";
import { navigate } from "../router";
import { toLines } from "./capture";
import { pageReport, type Role } from "./context";
import { byName, exists, names, type Page, pageAt } from "./pages";
import { isIdArg, type Refs, UUID } from "./refs";
import type { ChatImage, PageContext, ToolSpec } from "./types";

export { UUID };
/** Zoveel tekens van een antwoord gaan naar het model */
export const MAX_RESULT = 8000;
const MAX_TEXT_BYTES = 200_000;
const PLACEHOLDER = /\{(\w+)\}/g;
/** Een padparameter die geen id is (de id van een camera): letters, cijfers, - en _ */
const SLUG = /^[A-Za-z0-9][\w-]{0,63}$/;
/** Zo groot gaat een afbeelding van het platform (camera) hoogstens naar het model */
const IMAGE_PX = 1280;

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

/** Een id (uuid) zoals de API het wil, of ToolError. */
function idOf(v: unknown): string {
  const s = String(v ?? "").trim().toLowerCase();
  if (!UUID.test(s)) throw new ToolError(t("assistent.result.badId"));
  return s;
}

/** "x=y" in query of body: parameter x gaat als y mee (de server: assistent_tools.py). */
function mapping(entry: string): [param: string, key: string] {
  const [param, key] = entry.split("=", 2);
  return [param, key || param];
}

/** Een padparameter, veilig voor in een pad: een uuid als het een id is, anders een naam. */
function pathValue(name: string, v: unknown): string {
  if (isIdArg(name)) return encodeURIComponent(idOf(v));
  const s = String(v ?? "").trim();
  if (!SLUG.test(s)) throw new ToolError(t("assistent.result.badName"));
  return encodeURIComponent(s);
}

/** Een pad met de parameters ingevuld ({x}). */
export function fillPath(template: string, args: Record<string, unknown>): string {
  let path = template;
  for (const n of [...template.matchAll(PLACEHOLDER)].map((m) => m[1])) path = path.replace(`{${n}}`, pathValue(n, args[n]));
  return path;
}

/** De aanvraag voor deze tool met deze argumenten. Gooit ToolError bij een ongeldig id. */
export function buildRequest(spec: ToolSpec, args: Record<string, unknown>): Request {
  const names = [...spec.path.matchAll(PLACEHOLDER)].map((m) => m[1]);
  const path =
    spec.alt_path && names.some((n) => !present(args[n])) ? spec.alt_path : fillPath(spec.path, args);
  const query = new URLSearchParams();
  for (const entry of spec.query) {
    const [param, key] = mapping(entry);
    if (present(args[param])) query.set(key, isIdArg(param) ? idOf(args[param]) : String(args[param]));
  }
  const url = query.size ? `${path}?${query}` : path;
  const req: Request = { method: spec.method, url };
  if (spec.raw_body) req.text = String(args[spec.raw_body] ?? "");
  else if (spec.body.length) {
    const json: Record<string, unknown> = {};
    for (const entry of spec.body) {
      const [param, key] = mapping(entry);
      if (!present(args[param])) continue;
      json[key] = isIdArg(param) ? idOf(args[param]) : args[param];
    }
    req.json = json;
  }
  return req;
}

const PICK = /^(\w*)(?:\[([\w,]+)\])?(?::(\d+))?$/;

function only(v: unknown, fields: string[] | null): unknown {
  if (!fields || v === null || typeof v !== "object") return v;
  const keep = (o: Record<string, unknown>) => {
    const out: Record<string, unknown> = {};
    for (const f of fields) if (f in o) out[f] = o[f];
    return out;
  };
  return Array.isArray(v)
    ? v.map((x) => (x !== null && typeof x === "object" && !Array.isArray(x) ? keep(x as Record<string, unknown>) : x))
    : keep(v as Record<string, unknown>);
}

/** Van een antwoord alleen wat de tool vraagt (pick, assistent_tools.py): "sleutel",
 * "sleutel:N" (een lijst hoogstens N lang), "sleutel[a,b]" (alleen die velden; bij een lijst per
 * item). Een lege sleutel is het antwoord zelf. Zonder pick het hele antwoord. */
export function shape(value: unknown, pick: readonly string[] | undefined): unknown {
  if (!pick?.length || value === null || typeof value !== "object") return value;
  const one = (v: unknown, fields: string | undefined, n: string | undefined): unknown => {
    let out = only(v, fields ? fields.split(",") : null);
    if (n && Array.isArray(out)) out = out.slice(0, Number(n));
    return out;
  };
  const out: Record<string, unknown> = {};
  for (const entry of pick) {
    const m = PICK.exec(entry);
    if (!m) continue;
    const [, key, fields, n] = m;
    if (!key) return one(value, fields, n);
    if (Array.isArray(value)) continue;
    const v = (value as Record<string, unknown>)[key];
    if (v !== undefined && v !== null) out[key] = one(v, fields, n);
  }
  return out;
}

/** Een afbeelding van het platform (bv. een camera) als JPEG voor het model, hoogstens 1280 px. */
async function imageOf(url: string): Promise<string> {
  const res = await api.rawRequest(url);
  const blob = await res.blob();
  if (!blob.type.startsWith("image/")) throw new ToolError(t("assistent.result.notImage"));
  const bitmap = await createImageBitmap(blob);
  try {
    const scale = Math.min(1, IMAGE_PX / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    const g = canvas.getContext("2d");
    if (!g) throw new ToolError(t("assistent.result.notImage"));
    g.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", 0.85);
  } finally {
    bitmap.close();
  }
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
  "huidige_pagina",
  "zoeken",
  "map_inhoud",
  "bestand_info",
  "tekst_lezen",
  "bekijk_bestand",
  "ga_naar",
  "kennisbank",
  "map_maken",
  "hernoemen",
  "verplaatsen",
  "kopieren",
  "naar_prullenbak",
  "tekstbestand_maken",
  "agenda_overzicht",
  "agenda_afspraken",
  "agenda_afspraak_maken",
  "taken_lijsten",
  "taken_bekijken",
  "taak_info",
  "taak_maken",
  "taak_afvinken",
  "weer_nu",
  "weer_voorspelling",
  "cameras",
  "camera_beeld",
  "camera_tijdlijn",
  "meldingen",
  "meldingscentrum",
  "meldingscentrum_problemen",
  "media_overzicht",
  "media_zoeken",
  "media_info",
  "film_online_zoeken",
  "verzoek_doen",
  "mijn_verzoeken",
  "downloads",
  "systeemstatus",
  "achtergrondtaken",
  "plugins_overzicht",
  "gebruikers",
  "opslag",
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

/** De naam van wat de tool wijzigt, via spec.lookup (bv. de titel van een taak). */
async function lookupName(spec: ToolSpec, args: Record<string, unknown>): Promise<string | null> {
  if (!spec.lookup) return null;
  try {
    const o = await api.request<Record<string, unknown>>("GET", fillPath(spec.lookup, args));
    const name = o.title ?? o.name ?? o.summary;
    return typeof name === "string" && name ? name : null;
  } catch {
    return null;
  }
}

/** De naam van een takenlijst (voor de bevestiging), of het id. */
async function listName(id: unknown): Promise<string> {
  try {
    const o = await api.request<{ lists: { id: string; name: string }[] }>("GET", "/api/v1/taken/overview");
    return o.lists.find((l) => l.id === String(id))?.name ?? String(id);
  } catch {
    return String(id);
  }
}

export async function describe(spec: ToolSpec, args: Record<string, unknown>): Promise<Preview> {
  const lines: string[] = [];
  const looked = present(args.id) ? await lookupName(spec, args) : null;
  if (looked) lines.push(t("assistent.confirm.target", { name: looked }));
  else if (present(args.id)) lines.push(t("assistent.confirm.target", { name: await nameOf(args.id) }));
  if (present(args.title)) lines.push(t("assistent.confirm.named", { name: String(args.title) }));
  if (present(args.list_id)) lines.push(t("assistent.confirm.list", { name: await listName(args.list_id) }));
  if (present(args.due)) lines.push(t("assistent.confirm.due", { when: String(args.due) }));
  if (args.done === true) lines.push(t("assistent.confirm.done"));
  if (args.done === false) lines.push(t("assistent.confirm.undone"));
  if (args.important === true) lines.push(t("assistent.confirm.important"));
  if (args.myday === true) lines.push(t("assistent.confirm.myday"));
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
      : present(args.note)
        ? String(args.note)
        : undefined;
  return { title: toolLabel(spec.name), lines, text: text ? clip(text, 1500) : undefined };
}

export interface Outcome {
  content: string;
  images?: ChatImage[];
  ok: boolean;
}

/** Wat run() nodig heeft buiten de tool zelf. */
export interface RunEnv {
  /** De pagina nu, voor het model (korte ids): huidige_pagina */
  page: () => Promise<PageContext>;
  /** De pagina's van deze gebruiker (pages.ts): ga_naar */
  pages: readonly Page[];
  role: Role;
  /** Korte ids (refs.ts): terug naar uuids in de argumenten, naar korte ids in het antwoord */
  refs: Refs;
  /** Hoeveel tekens het antwoord hoogstens is (status.result_chars) */
  max: number;
}

const TEXT_TYPES = /^(text\/|application\/(json|xml|javascript|x-ndjson|x-yaml|yaml|csv|x-sh|sql|toml))/;
const SHORT_ID = /^n\d+$/;

/** Waar ga_naar heen gaat: een naam van een onderdeel, een adres van het platform of een map of
 * bestand (uuid). Een adres dat niet bestaat (/bestanden) kan nog de naam van een onderdeel zijn;
 * anders een fout met de namen die wel bestaan. */
export async function whereTo(
  input: unknown,
  pages: readonly Page[],
  role: Role,
): Promise<{ to: string; name?: string } | { error: string }> {
  const s = typeof input === "string" ? input.trim() : "";
  const none = () => ({ error: t("assistent.result.noPage", { name: s, pages: names(pages).join(", ") }) });
  if (!s) return none();
  if (UUID.test(s)) {
    try {
      const n = await api.request<FileNode>("GET", `/api/v1/files/${s.toLowerCase()}`);
      return { to: nodeHref(n), name: n.name || t("assistent.root") };
    } catch {
      return { error: t("assistent.result.badId") };
    }
  }
  if (s.startsWith("/")) {
    const path = safePath(s);
    if (!path) return { error: t("assistent.result.badPath") };
    const bare = path.split(/[?#]/)[0];
    if (exists(bare, role)) return { to: path, name: pageAt(pages, bare)?.name };
    const named = byName(pages, bare.split("/").filter(Boolean).join(" "));
    return named ? { to: named.to, name: named.name } : none();
  }
  const named = byName(pages, s);
  return named ? { to: named.to, name: named.name } : none();
}

/** Voert één tool uit. confirm() vraagt de gebruiker (alleen bij schrijven), met de argumenten
 * zoals ze uitgevoerd worden (met de echte ids). */
export async function run(
  spec: ToolSpec,
  modelArgs: Record<string, unknown>,
  confirm: (args: Record<string, unknown>) => Promise<boolean>,
  env: RunEnv,
): Promise<Outcome> {
  const answer = (content: string, ok: boolean, images?: ChatImage[]): Outcome => ({
    content: clip(env.refs.short(content), env.max),
    ok,
    ...(images ? { images } : {}),
  });
  try {
    const args = env.refs.args(modelArgs ?? {});
    // Een kort id dat we niet kennen (verzonnen, of uit een gesprek van een andere keer)
    for (const [k, v] of Object.entries(args)) {
      if (isIdArg(k) && typeof v === "string" && SHORT_ID.test(v.trim())) {
        return answer(t("assistent.result.unknownId", { id: v.trim() }), false);
      }
    }
    if (spec.kind === "page") return answer(pageReport(await env.page(), env.max), true);
    if (spec.kind === "navigate") {
      const where = await whereTo(args.pagina ?? args.pad, env.pages, env.role);
      if ("error" in where) return answer(where.error, false);
      navigate(where.to);
      const shown = where.name ? `${where.name} (${where.to})` : where.to;
      return answer(t("assistent.result.navigated", { path: shown }), true);
    }
    if (spec.kind === "image" && spec.path) {
      // Een afbeelding van het platform zelf (camera_beeld): de browser haalt ze met de sessie
      const req = buildRequest(spec, args);
      const label = [toolLabel(spec.name), ...spec.params.map((p) => args[p]).filter(present).map(String)].join(": ");
      return answer(t("assistent.result.image", { name: label }), true, [{ data: await imageOf(req.url), label }]);
    }
    if (spec.kind === "image") {
      const id = String(args.id ?? "")
        .trim()
        .toLowerCase();
      if (!UUID.test(id)) return answer(t("assistent.result.badId"), false);
      const name = await nameOf(id);
      return answer(t("assistent.result.image", { name }), true, [{ file_id: id, label: name }]);
    }
    const req = buildRequest(spec, args);
    if (spec.write && !(await confirm(args))) return answer(t("assistent.result.denied"), false);
    if (spec.kind === "text" && req.method === "GET") {
      const res = await api.rawRequest(req.url, { headers: { Range: `bytes=0-${MAX_TEXT_BYTES - 1}` } });
      const type = (res.headers.get("Content-Type") ?? "").split(";")[0].trim();
      if (type && !TEXT_TYPES.test(type)) {
        await res.body?.cancel();
        return answer(t("assistent.result.notText", { type }), false);
      }
      return answer(await res.text(), true);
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
    if (value === undefined || value === null) return answer("OK", true);
    const kept = shape(value, spec.pick);
    return answer(toLines(kept) || JSON.stringify(compact(kept)), true);
  } catch (e) {
    if (e instanceof ToolError) return answer(e.message, false);
    if (e instanceof ApiError || e instanceof Error) return answer(`Fout: ${errorText(e)}`, false);
    throw e;
  }
}
