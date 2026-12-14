// Boeken: de instellingen en de eigen opmaak van de lezer (Reader.tsx; deel 2, 13-12), zonder DOM
// zodat het te testen is (reader.test.ts). De opmaak komt na de CSS van het boek: lettergrootte,
// kleuren (licht, sepia, donker), lettertype en een leesbare breedte. De kleuren gelden alleen
// in het iframe van de lezer (de tokens van de app komen daar niet).

export type ReaderTheme = "light" | "sepia" | "dark";
export type ReaderFont = "serif" | "sans";

export interface ReaderSettings {
  /** Lettergrootte in procent */
  size: number;
  theme: ReaderTheme;
  font: ReaderFont;
}

export const THEMES: readonly ReaderTheme[] = ["light", "sepia", "dark"];
export const FONTS: readonly ReaderFont[] = ["serif", "sans"];
export const SIZES: readonly number[] = [70, 80, 90, 100, 110, 120, 135, 150, 175, 200];
export const SETTINGS_KEY = "boeken:lezer";

const COLORS: Readonly<Record<ReaderTheme, { bg: string; fg: string; link: string }>> = {
  light: { bg: "#ffffff", fg: "#1b1b1b", link: "#1a5fb4" },
  sepia: { bg: "#f4ecd8", fg: "#4a3b2a", link: "#7a4a1e" },
  dark: { bg: "#141414", fg: "#dcdcdc", link: "#8ab4f8" },
};

const FAMILIES: Readonly<Record<ReaderFont, string>> = {
  serif: 'Georgia, "Iowan Old Style", "Palatino Linotype", Palatino, "Noto Serif", serif',
  sans: 'system-ui, -apple-system, "Segoe UI", Roboto, "Noto Sans", sans-serif',
};

/** De bewaarde instellingen (JSON uit localStorage), met wat niet klopt als standaard: 100 %,
 * met schreef, en licht of donker zoals de app. */
export function parseSettings(raw: string | null, dark: boolean): ReaderSettings {
  const fallback: ReaderSettings = { size: 100, theme: dark ? "dark" : "light", font: "serif" };
  let v: unknown = null;
  try {
    v = raw ? JSON.parse(raw) : null;
  } catch {
    return fallback;
  }
  if (!v || typeof v !== "object") return fallback;
  const r = v as Record<string, unknown>;
  return {
    size: typeof r.size === "number" && SIZES.includes(r.size) ? r.size : fallback.size,
    theme: THEMES.find((x) => x === r.theme) ?? fallback.theme,
    font: FONTS.find((x) => x === r.font) ?? fallback.font,
  };
}

/** Een stap groter (+1) of kleiner (-1), binnen SIZES. */
export function stepSize(size: number, step: 1 | -1): number {
  const i = SIZES.indexOf(size);
  const at = i < 0 ? SIZES.indexOf(100) : i;
  return SIZES[Math.max(0, Math.min(SIZES.length - 1, at + step))];
}

/** De eigen opmaak, als laatste stylesheet (na die van het boek). Bij sepia en donker krijgt
 * alle tekst de kleur van het thema (anders zwarte tekst van het boek op een donkere achtergrond). */
export function themeCss(s: ReaderSettings): string {
  const c = COLORS[s.theme];
  const recolor =
    s.theme === "light"
      ? ""
      : `body *:not(img):not(svg):not(svg *):not(video) { color: inherit !important; background-color: transparent !important; border-color: currentColor !important; }\n`;
  return `html { font-size: ${s.size}% !important; background: ${c.bg} !important; color: ${c.fg} !important; }
body { box-sizing: border-box; max-width: 42em; margin: 0 auto !important; padding: 1.5em 1.25em 3em !important; background: ${c.bg} !important; color: ${c.fg} !important; font-family: ${FAMILIES[s.font]} !important; line-height: 1.6; overflow-wrap: break-word; }
body :is(p, div, span, li, blockquote, td, th, dd, dt, a, em, strong, i, b, small, h1, h2, h3, h4, h5, h6) { font-family: inherit !important; }
${recolor}a[data-epub-href], a[data-epub-out] { color: ${c.link} !important; cursor: pointer; text-decoration: underline; }
img, video { max-width: 100% !important; height: auto; max-height: 95vh; object-fit: contain; }
svg { max-width: 100% !important; max-height: 95vh; }
pre { white-space: pre-wrap; }
table { max-width: 100%; }
:focus-visible { outline: 2px solid ${c.link}; outline-offset: 2px; }
`;
}

/** Of twee plekken in het boek dezelfde zijn (om niet elke pixel naar de server te sturen). */
export function placeKey(chapter: number, fraction: number): string {
  return `${chapter}:${Math.round(fraction * 1000)}`;
}
