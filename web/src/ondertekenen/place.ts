// Waar een handtekening op een pagina staat: als deel van de pagina zoals je hem ziet (x, y, w,
// h tussen 0 en 1, linksboven = 0,0), op elke zoom hetzelfde. De server rekent dat om naar de
// PDF, ook voor een gedraaide pagina (app/ondertekenen/work.py, user_rect).

export interface Placement {
  id: string;
  /** Vanaf 1 */
  page: number;
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Zoveel cm breed is een nieuwe handtekening (afbeelding) of een eID-veld. */
export const IMAGE_CM = 5;
export const FIELD_CM = 6.5;
/** Het eID-veld: hoogte / breedte (de tekst en eventueel de afbeelding erboven) */
export const FIELD_ASPECT = 0.38;
const CM = 72 / 2.54;
/** Kleiner dan dit (deel van de pagina) wordt een vak niet */
const MIN = 0.02;

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** Een vak binnen de pagina houden (eerst de grootte, dan de plek). */
export function clampBox<T extends Omit<Placement, "id" | "page">>(b: T): T {
  const w = clamp(b.w, MIN, 1);
  const h = clamp(b.h, MIN, 1);
  return { ...b, w, h, x: clamp(b.x, 0, 1 - w), y: clamp(b.y, 0, 1 - h) };
}

/**
 * Een nieuw vak met het midden op (cx, cy): widthCm breed op een pagina van size punten
 * ([breedte, hoogte] zoals je hem ziet), met aspect = hoogte / breedte zoals op papier.
 */
export function newBox(
  size: readonly [number, number],
  cx: number,
  cy: number,
  widthCm: number,
  aspect: number,
): Omit<Placement, "id" | "page"> {
  const [pw, ph] = size;
  let w = Math.min(0.9, (widthCm * CM) / Math.max(1, pw));
  let h = (w * pw * aspect) / Math.max(1, ph);
  if (h > 0.9) {
    // Een smalle, hoge pagina: dan past de hoogte
    w *= 0.9 / h;
    h = 0.9;
  }
  return clampBox({ x: cx - w / 2, y: cy - h / 2, w, h });
}

export function moveBox<T extends Omit<Placement, "id" | "page">>(b: T, dx: number, dy: number): T {
  return clampBox({ ...b, x: b.x + dx, y: b.y + dy });
}

/**
 * Groter of kleiner vanuit de hoek rechtsonder, dw als deel van de paginabreedte. Met aspect
 * (hoogte / breedte op papier) blijft de verhouding; size = de pagina in punten.
 */
export function resizeBox<T extends Omit<Placement, "id" | "page">>(
  b: T,
  dw: number,
  dh: number,
  size: readonly [number, number],
  aspect: number | null,
): T {
  const [pw, ph] = size;
  let w = clamp(b.w + dw, MIN, 1 - b.x);
  let h = aspect === null ? clamp(b.h + dh, MIN, 1 - b.y) : (w * pw * aspect) / Math.max(1, ph);
  if (aspect !== null && b.y + h > 1) {
    h = 1 - b.y;
    w = (h * ph) / Math.max(1, pw * aspect);
  }
  return { ...b, w: Math.max(MIN, w), h: Math.max(MIN, h) };
}

/** Wat de server krijgt (zonder id). */
export function forServer(p: Placement): { page: number; x: number; y: number; w: number; h: number } {
  const r = (v: number) => Math.round(v * 10000) / 10000;
  const b = clampBox(p);
  return { page: p.page, x: r(b.x), y: r(b.y), w: r(b.w), h: r(b.h) };
}
