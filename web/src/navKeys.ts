// Sneltoetsen overal (UX 1-12): Alt+Shift+letter gaat naar een onderdeel van het menu, op elke
// pagina (ook in een veld: met Alt typt hij geen teken). Geen Alt+cijfer (Linux: tabbladen) en
// geen Alt alleen (Windows: het menu van de browser). Op een Mac Option+Shift; matchKey kijkt dan
// naar de fysieke toets. ? toont ze in de lijst met sneltoetsen.
import type { MessageKey } from "./i18n";

export interface NavKey {
  combo: string;
  to: string;
  label: MessageKey;
}

const ALL: readonly (NavKey & { need?: "own" | "media" | "admin" | `plugin:${string}` })[] = [
  { combo: "alt+shift+v", to: "/vandaag", label: "shell.nav.today", need: "own" },
  { combo: "alt+shift+a", to: "/agenda", label: "shell.nav.agenda", need: "plugin:agenda" },
  { combo: "alt+shift+b", to: "/", label: "shell.nav.files", need: "own" },
  { combo: "alt+shift+f", to: "/fotos", label: "shell.nav.photos", need: "own" },
  { combo: "alt+shift+m", to: "/media", label: "shell.nav.media", need: "media" },
  { combo: "alt+shift+u", to: "/muziek", label: "shell.nav.music", need: "media" },
  { combo: "alt+shift+t", to: "/tools", label: "shell.nav.tools" },
  { combo: "alt+shift+s", to: "/studio", label: "shell.nav.studio", need: "own" },
  { combo: "alt+shift+g", to: "/gedeeld", label: "shell.nav.shared" },
  { combo: "alt+shift+i", to: "/account", label: "shell.account.account" },
  { combo: "alt+shift+h", to: "/beheer", label: "shell.nav.admin", need: "admin" },
];

/** De sneltoetsen voor deze gebruiker: alleen naar wat in zijn menu staat. */
export function navKeys(who: {
  guest: boolean;
  admin: boolean;
  media: boolean;
  plugins: ReadonlySet<string> | null;
}): NavKey[] {
  return ALL.filter(({ need }) => {
    if (!need) return true;
    if (need === "own") return !who.guest;
    if (need === "media") return who.media;
    if (need === "admin") return who.admin;
    return !who.guest && (who.plugins?.has(need.slice(7)) ?? false);
  }).map(({ combo, to, label }) => ({ combo, to, label }));
}
