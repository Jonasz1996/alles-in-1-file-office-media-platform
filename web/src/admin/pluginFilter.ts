// Beheer → Plugins (testronde 8/12): zoeken, filteren en sorteren in de lijst van ±80 plugins.
// Zuivere functies (getest in pluginFilter.test.ts); de pagina staat in PluginsTab.tsx.

/** De categorieën van het hoofdmenu, plus "systeem" (geen eigen plek in het menu); zoals
 * catalog.Menu in api/app/plugins/catalog.py, in de volgorde van het menu. */
export const MENUS = ["start", "bestanden", "communicatie", "media", "camera", "thuis", "studio", "tools", "browser", "jarvis", "systeem"] as const;
export type PluginMenu = (typeof MENUS)[number];

export type StateFilter = "all" | "on" | "off";
export type SortBy = "menu" | "name" | "state";

/** Wat de filters nodig hebben van een plugin (AdminPlugin in PluginsTab.tsx). */
export interface Filterable {
  id: string;
  menu?: PluginMenu;
  name: string;
  name_en: string;
  description: string;
  description_en: string;
  installed: boolean;
  enabled: boolean;
  active: boolean;
}

export interface PluginFilter {
  q: string;
  state: StateFilter;
  menu: PluginMenu | "all";
  sort: SortBy;
}

export const NO_FILTER: PluginFilter = { q: "", state: "all", menu: "all", sort: "menu" };

/** Kleine letters, zonder accenten: "geïnstalleerd" vindt "geinstalleerd". */
export function fold(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

/** Een oude server zonder menu: dan staat hij bij Systeem. */
export function menuOf(p: Filterable): PluginMenu {
  return p.menu && (MENUS as readonly string[]).includes(p.menu) ? p.menu : "systeem";
}

/** Aan = aangezet (ook als hij nog wacht op een andere plugin). */
export function isOn(p: Filterable): boolean {
  return p.installed && p.enabled;
}

/** Elk getypt woord staat in de naam, de beschrijving of het id (beide talen). */
export function matches(p: Filterable, q: string): boolean {
  const words = fold(q).split(/\s+/).filter(Boolean);
  if (words.length === 0) return true;
  const hay = fold([p.name, p.name_en, p.description, p.description_en, p.id.replace(/-/g, " ")].join(" "));
  return words.every((w) => hay.includes(w));
}

/** Aan en in gebruik eerst, dan aan maar wachtend, dan uit, dan niet geïnstalleerd. */
function rank(p: Filterable): number {
  if (p.active) return 0;
  if (isOn(p)) return 1;
  return p.installed ? 2 : 3;
}

/** De plugins die bij het filter passen, gesorteerd. name geeft de naam in de taal van nu. */
export function applyFilter<T extends Filterable>(list: readonly T[], f: PluginFilter, name: (p: T) => string): T[] {
  const byName = (a: T, b: T) => name(a).localeCompare(name(b));
  const out = list.filter(
    (p) =>
      matches(p, f.q) &&
      (f.state === "all" || isOn(p) === (f.state === "on")) &&
      (f.menu === "all" || menuOf(p) === f.menu),
  );
  if (f.sort === "name") return out.sort(byName);
  if (f.sort === "state") return out.sort((a, b) => rank(a) - rank(b) || byName(a, b));
  return out.sort((a, b) => MENUS.indexOf(menuOf(a)) - MENUS.indexOf(menuOf(b)) || byName(a, b));
}

/** Per categorie van het menu, in de volgorde van het menu (lege weg). */
export function byMenu<T extends Filterable>(list: readonly T[]): [PluginMenu, T[]][] {
  return MENUS.map((m) => [m, list.filter((p) => menuOf(p) === m)] as [PluginMenu, T[]]).filter(([, l]) => l.length > 0);
}

/** De plugin uit het adres (Ga naar → Plugin …: /beheer/plugins#plugin-<id>), of null. */
export function pluginFromHash(hash: string): string | null {
  const m = /^#plugin-([a-z0-9-]+)$/.exec(hash);
  return m ? m[1] : null;
}
