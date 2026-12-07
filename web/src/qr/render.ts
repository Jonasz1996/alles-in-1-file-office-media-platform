// Een QR-code tekenen als SVG (plugin qr-codes). De server geeft alleen de modules (rijen van
// "0"/"1", zonder rand); hier komen de stijl, de kleuren, de drie "ogen" en het logo erbij.
// Puur (een tekst eruit), zodat het zonder browser te testen is; PNG maakt de pagina met een
// canvas uit deze SVG.

export type DotStyle = "square" | "rounded" | "dots";
export type EyeStyle = "square" | "rounded" | "circle";

export interface Style {
  fg: string;
  /** "" = doorzichtig */
  bg: string;
  eye: string;
  dots: DotStyle;
  eyes: EyeStyle;
  /** Rand in modules (de norm vraagt 4) */
  margin: number;
  /** Logo als data:-adres, of "" */
  logo: string;
  /** Breedte van het logo als deel van de code (0,1-0,3) */
  logoSize: number;
}

export const DEFAULT_STYLE: Style = {
  fg: "#000000",
  bg: "#ffffff",
  eye: "#000000",
  dots: "square",
  eyes: "square",
  margin: 4,
  logo: "",
  logoSize: 0.22,
};

const COLOR = /^#[0-9a-f]{3}([0-9a-f]{3})?$/i;

function color(c: string, fallback: string): string {
  return COLOR.test(c) ? c : fallback;
}

/** Hoort (x, y) bij een van de drie ogen (7×7 in de hoeken)? */
export function inEye(x: number, y: number, n: number): boolean {
  return (x < 7 && y < 7) || (x >= n - 7 && y < 7) || (x < 7 && y >= n - 7);
}

/** Het vlak (in modules, zonder rand) dat vrij blijft voor het logo: midden, oneven breedte. */
export function logoBox(n: number, frac: number): { from: number; to: number } | null {
  if (frac <= 0) return null;
  let w = Math.round(n * Math.min(0.3, Math.max(0.1, frac)));
  if (w % 2 !== n % 2) w += 1;
  const from = (n - w) / 2;
  return { from, to: from + w };
}

const f = (v: number) => (Number.isInteger(v) ? String(v) : v.toFixed(3).replace(/0+$/, ""));

/** Eén module met afgeronde hoeken waar geen buur ligt (de modules lopen zo in elkaar over). */
function roundedModule(x: number, y: number, on: (x: number, y: number) => boolean): string {
  const r = 0.5;
  const up = on(x, y - 1);
  const down = on(x, y + 1);
  const left = on(x - 1, y);
  const right = on(x + 1, y);
  const tl = !up && !left;
  const tr = !up && !right;
  const br = !down && !right;
  const bl = !down && !left;
  let d = `M${f(x + (tl ? r : 0))} ${y}`;
  d += `H${f(x + 1 - (tr ? r : 0))}`;
  if (tr) d += `A${r} ${r} 0 0 1 ${x + 1} ${f(y + r)}`;
  d += `V${f(y + 1 - (br ? r : 0))}`;
  if (br) d += `A${r} ${r} 0 0 1 ${f(x + 1 - r)} ${y + 1}`;
  d += `H${f(x + (bl ? r : 0))}`;
  if (bl) d += `A${r} ${r} 0 0 1 ${x} ${f(y + 1 - r)}`;
  d += `V${f(y + (tl ? r : 0))}`;
  if (tl) d += `A${r} ${r} 0 0 1 ${f(x + r)} ${y}`;
  return `${d}Z`;
}

function eye(x: number, y: number, style: EyeStyle, fill: string): string {
  // Buitenring 7×7 (dikte 1) en kern 3×3, met evenodd
  if (style === "circle") {
    const cx = x + 3.5;
    const cy = y + 3.5;
    const ring = `M${cx - 3.5} ${cy}a3.5 3.5 0 1 0 7 0a3.5 3.5 0 1 0 -7 0ZM${cx - 2.5} ${cy}a2.5 2.5 0 1 1 5 0a2.5 2.5 0 1 1 -5 0Z`;
    return `<path fill="${fill}" fill-rule="evenodd" d="${ring}"/><circle fill="${fill}" cx="${cx}" cy="${cy}" r="1.5"/>`;
  }
  const r1 = style === "rounded" ? 1.6 : 0;
  const r2 = style === "rounded" ? 1 : 0;
  const r3 = style === "rounded" ? 0.8 : 0;
  return (
    `<path fill="${fill}" fill-rule="evenodd" d="${rrect(x, y, 7, 7, r1)}${rrect(x + 1, y + 1, 5, 5, r2)}"/>` +
    `<rect fill="${fill}" x="${x + 2}" y="${y + 2}" width="3" height="3" rx="${r3}"/>`
  );
}

function rrect(x: number, y: number, w: number, h: number, r: number): string {
  if (!r) return `M${x} ${y}h${w}v${h}h${-w}Z`;
  return `M${f(x + r)} ${y}h${f(w - 2 * r)}a${r} ${r} 0 0 1 ${r} ${r}v${f(h - 2 * r)}a${r} ${r} 0 0 1 ${-r} ${r}h${f(-(w - 2 * r))}a${r} ${r} 0 0 1 ${-r} ${-r}v${f(-(h - 2 * r))}a${r} ${r} 0 0 1 ${r} ${-r}Z`;
}

function escAttr(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");
}

/** De SVG van een QR-code. `px` is de breedte en hoogte in pixels (de viewBox blijft in modules). */
export function toSvg(rows: readonly string[], style: Style, px = 512): string {
  const n = rows.length;
  const m = Math.max(0, Math.min(10, Math.round(style.margin)));
  const total = n + 2 * m;
  const fg = color(style.fg, "#000000");
  const eyeFill = color(style.eye, fg);
  const box = style.logo ? logoBox(n, style.logoSize) : null;
  const free = (x: number, y: number) => !!box && x >= box.from && x < box.to && y >= box.from && y < box.to;
  const on = (x: number, y: number) => y >= 0 && y < n && x >= 0 && x < n && rows[y][x] === "1" && !inEye(x, y, n) && !free(x, y);

  const parts: string[] = [];
  for (let y = 0; y < n; y++) {
    for (let x = 0; x < n; x++) {
      if (!on(x, y)) continue;
      if (style.dots === "dots") parts.push(`M${f(x + 0.08)} ${f(y + 0.5)}a0.42 0.42 0 1 0 0.84 0a0.42 0.42 0 1 0 -0.84 0Z`);
      else if (style.dots === "rounded") parts.push(roundedModule(x, y, on));
      else parts.push(`M${x} ${y}h1v1h-1Z`);
    }
  }
  const bg = style.bg && COLOR.test(style.bg) ? `<rect width="${total}" height="${total}" fill="${style.bg}"/>` : "";
  let logo = "";
  if (box && style.logo) {
    const w = box.to - box.from;
    const pad = 0.6;
    const back = style.bg && COLOR.test(style.bg) ? style.bg : "#ffffff";
    logo =
      `<rect x="${f(box.from + pad / 2)}" y="${f(box.from + pad / 2)}" width="${f(w - pad)}" height="${f(w - pad)}" rx="1" fill="${back}"/>` +
      `<image href="${escAttr(style.logo)}" x="${f(box.from + pad)}" y="${f(box.from + pad)}" width="${f(w - 2 * pad)}" height="${f(w - 2 * pad)}" preserveAspectRatio="xMidYMid meet"/>`;
  }
  const eyes = eye(0, 0, style.eyes, eyeFill) + eye(n - 7, 0, style.eyes, eyeFill) + eye(0, n - 7, style.eyes, eyeFill);
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" width="${px}" height="${px}" viewBox="0 0 ${total} ${total}" shape-rendering="${style.dots === "square" ? "crispEdges" : "geometricPrecision"}">` +
    bg +
    `<g transform="translate(${m} ${m})"><path fill="${fg}" d="${parts.join("")}"/>${eyes}${logo}</g></svg>`
  );
}

/** Contrast tussen twee kleuren (WCAG), om te waarschuwen als een scanner het niet leest. */
export function contrast(a: string, b: string): number {
  const lum = (hex: string) => {
    const h = hex.length === 4 ? hex.replace(/^#(.)(.)(.)$/, "#$1$1$2$2$3$3") : hex;
    const c = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  };
  if (!COLOR.test(a) || !COLOR.test(b)) return 21;
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}
