// Dashboard (plugin dashboard, docs/dashboard.md): de soorten widgets en de indeling. Zuivere
// functies (getest in layout.test.ts); de pagina staat in DashboardPage.tsx.
import type { IconName } from "../ui/Icon";

export type Size = "s" | "m" | "l";

export interface Widget {
  id: string;
  type: string;
  size: Size;
  options: Record<string, string>;
}

export interface Kind {
  type: string;
  icon: IconName;
  size: Size;
  /** Alleen als deze plugin aan staat */
  plugin?: string;
  /** Alleen voor beheerders */
  admin?: boolean;
  /** Niet voor gasten (eigen bestanden, agenda) */
  own?: boolean;
  /** Opties die je in de bewerkmodus invult */
  options?: readonly ("links" | "text" | "title")[];
}

export const KINDS: readonly Kind[] = [
  { type: "clock", icon: "history", size: "s" },
  { type: "continue", icon: "play", size: "l", plugin: "media" },
  { type: "newmedia", icon: "video", size: "l", plugin: "media" },
  { type: "recent", icon: "folder", size: "m", own: true },
  { type: "agenda", icon: "history", size: "m", plugin: "agenda", own: true },
  { type: "tasks", icon: "check", size: "m", plugin: "agenda", own: true },
  { type: "notices", icon: "bell", size: "m" },
  { type: "storage", icon: "archive", size: "s", own: true },
  { type: "links", icon: "link", size: "m", options: ["title", "links"] },
  { type: "note", icon: "comment", size: "m", options: ["title", "text"] },
  { type: "system", icon: "shield", size: "m", admin: true },
  { type: "weer", icon: "sun", size: "m", plugin: "weer" },
];

export interface Context {
  plugins: ReadonlySet<string> | null;
  admin: boolean;
  guest: boolean;
  /** Media aan voor deze gebruiker */
  media: boolean;
}

export function kindOf(type: string): Kind | undefined {
  return KINDS.find((k) => k.type === type);
}

/** Mag deze soort hier? (plugin "media" = media aan.) Onbekend: nee. */
export function allowed(type: string, ctx: Context): boolean {
  const k = kindOf(type);
  if (!k) return false;
  if (k.admin && !ctx.admin) return false;
  if (k.own && ctx.guest) return false;
  if (k.plugin === "media") return ctx.media;
  if (k.plugin && ctx.plugins && !ctx.plugins.has(k.plugin)) return false;
  return true;
}

let counter = 0;
export function newId(): string {
  counter += 1;
  return `w${Date.now().toString(36)}${counter}`;
}

export function make(type: string): Widget {
  return { id: newId(), type, size: kindOf(type)?.size ?? "m", options: {} };
}

/** De standaardindeling als je nog niets bewaarde. */
export function defaults(ctx: Context): Widget[] {
  return ["clock", "weer", "storage", "continue", "agenda", "tasks", "recent", "notices", "system"]
    .filter((type) => allowed(type, ctx))
    .map((type, i) => ({ ...make(type), id: `std${i}` }));
}

/** Wat er getoond wordt: alleen soorten die hier mogen. */
export function visible(list: readonly Widget[], ctx: Context): Widget[] {
  return list.filter((w) => allowed(w.type, ctx));
}

export function move(list: readonly Widget[], id: string, by: -1 | 1): Widget[] {
  const i = list.findIndex((w) => w.id === id);
  const j = i + by;
  if (i < 0 || j < 0 || j >= list.length) return [...list];
  const out = [...list];
  [out[i], out[j]] = [out[j], out[i]];
  return out;
}

/** Gelijke regels (dezelfde zin en link) samen, de nieuwste vooraan, met hoe vaak: twee keer
 * "is weer normaal (19)" onder elkaar oogde als een fout (testronde 8-12). */
export function collapseSame<T>(list: readonly T[], keyOf: (item: T) => string): { item: T; count: number }[] {
  const seen = new Map<string, { item: T; count: number }>();
  for (const item of list) {
    const key = keyOf(item);
    const found = seen.get(key);
    if (found) found.count += 1;
    else seen.set(key, { item, count: 1 });
  }
  return [...seen.values()];
}

/** Snelkoppelingen: één per regel, "Naam | adres" of alleen een adres. Alleen http(s) en
 * paden in de app (beginnend met /). */
export function parseLinks(text: string): { label: string; href: string }[] {
  const out: { label: string; href: string }[] = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const bar = line.lastIndexOf("|");
    const label = (bar >= 0 ? line.slice(0, bar) : "").trim();
    const href = (bar >= 0 ? line.slice(bar + 1) : line).trim();
    if (!/^(https?:\/\/[^\s]+|\/[^\s/][^\s]*|\/)$/i.test(href)) continue;
    out.push({ label: label || href.replace(/^https?:\/\//i, ""), href });
    if (out.length >= 30) break;
  }
  return out;
}
