// Het tekenvlak van Ondertekenen: een handtekening als lijnen (geen pixels), zodat we hem op elke
// grootte opnieuw kunnen tekenen. Bewaren maakt een PNG van EXPORT_W pixels breed met een
// doorzichtige achtergrond en 600 dpi in het bestand (pHYs): sommige systemen weigeren een
// handtekening die te klein of "72 dpi" is. Een ingeladen foto of scan wordt doorzichtig waar
// het papier wit is (whiteToAlpha) en ook naar EXPORT_W pixels gebracht.

/** Het tekenvlak in eigen eenheden (de verhouding van het vlak op het scherm). */
export const PAD_W = 1000;
export const PAD_H = 350;
/** Zo breed wordt de PNG (pixels); de server vraagt er minstens 600 */
export const EXPORT_W = 2400;
/** En hooguit zo hoog */
export const EXPORT_MAX_H = 1600;
export const EXPORT_DPI = 600;
/** Wit rond de handtekening, in eenheden van het vlak */
const MARGIN = 12;

export interface Point {
  x: number;
  y: number;
  /** De dikte van de lijn op dit punt (eenheden van het vlak) */
  w: number;
}

export interface Stroke {
  color: string;
  points: Point[];
}

export interface Box {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

/** De dikte bij dit punt: met een pen de druk, met muis of vinger hoe snel je beweegt (snel =
 * dunner, zoals met inkt). prev is de dikte van het vorige punt (afvlakken). */
export function widthAt(
  base: number,
  input: { pen: boolean; pressure: number; distance: number; ms: number },
  prev: number | null,
): number {
  let factor: number;
  if (input.pen && input.pressure > 0) {
    factor = 0.35 + Math.min(1, input.pressure) * 1.3;
  } else {
    const speed = input.distance / Math.max(1, input.ms); // eenheden per ms
    factor = Math.min(1.25, Math.max(0.55, 1.3 - speed * 0.45));
  }
  const w = base * factor;
  return prev === null ? w : prev * 0.65 + w * 0.35;
}

/** Waar de inkt staat (met de halve lijndikte erbij), of null als er niets getekend is. */
export function inkBounds(strokes: readonly Stroke[]): Box | null {
  let box: Box | null = null;
  for (const s of strokes) {
    for (const p of s.points) {
      const r = p.w / 2;
      if (!box) box = { x0: p.x - r, y0: p.y - r, x1: p.x + r, y1: p.y + r };
      else {
        box.x0 = Math.min(box.x0, p.x - r);
        box.y0 = Math.min(box.y0, p.y - r);
        box.x1 = Math.max(box.x1, p.x + r);
        box.y1 = Math.max(box.y1, p.y + r);
      }
    }
  }
  return box;
}

export interface ExportPlan {
  /** Pixels per eenheid van het vlak */
  scale: number;
  width: number;
  height: number;
  /** Waar de linkerbovenhoek (eenheden) begint */
  x: number;
  y: number;
}

/** Hoe groot de PNG wordt: EXPORT_W breed, tenzij hij dan hoger dan EXPORT_MAX_H wordt. */
export function exportPlan(box: Box): ExportPlan {
  const x = box.x0 - MARGIN;
  const y = box.y0 - MARGIN;
  const w = Math.max(1, box.x1 - box.x0 + 2 * MARGIN);
  const h = Math.max(1, box.y1 - box.y0 + 2 * MARGIN);
  let scale = EXPORT_W / w;
  if (h * scale > EXPORT_MAX_H) scale = EXPORT_MAX_H / h;
  return { scale, width: Math.round(w * scale), height: Math.round(h * scale), x, y };
}

/** Het deel van een canvas dat drawStrokes gebruikt (ook een namaak in tests). */
export interface Ink {
  lineCap: CanvasLineCap;
  lineJoin: CanvasLineJoin;
  lineWidth: number;
  strokeStyle: string | CanvasGradient | CanvasPattern;
  fillStyle: string | CanvasGradient | CanvasPattern;
  beginPath(): void;
  moveTo(x: number, y: number): void;
  quadraticCurveTo(cx: number, cy: number, x: number, y: number): void;
  lineTo(x: number, y: number): void;
  arc(x: number, y: number, r: number, a0: number, a1: number): void;
  fill(): void;
  stroke(): void;
}

/** Een lijn tekenen: vloeiend door de middens (kwadratische bochten), per stuk de dikte van dat
 * punt. scale en (dx, dy): van eenheden naar pixels. from: alleen vanaf dat punt (tijdens het
 * tekenen het laatste stukje). */
export function drawStroke(ctx: Ink, s: Stroke, scale: number, dx = 0, dy = 0, from = 0): void {
  const pts = s.points;
  const X = (p: Point) => (p.x - dx) * scale;
  const Y = (p: Point) => (p.y - dy) * scale;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.strokeStyle = s.color;
  ctx.fillStyle = s.color;
  if (pts.length === 1) {
    // Een punt (een i-puntje)
    ctx.beginPath();
    ctx.arc(X(pts[0]), Y(pts[0]), (pts[0].w * scale) / 2, 0, Math.PI * 2);
    ctx.fill();
    return;
  }
  for (let i = Math.max(1, from); i < pts.length; i++) {
    const a = pts[i - 1];
    const b = pts[i];
    const prev = i >= 2 ? pts[i - 2] : null;
    // Van het midden (prev, a) via a naar het midden (a, b)
    const sx = prev ? (X(prev) + X(a)) / 2 : X(a);
    const sy = prev ? (Y(prev) + Y(a)) / 2 : Y(a);
    const ex = (X(a) + X(b)) / 2;
    const ey = (Y(a) + Y(b)) / 2;
    ctx.beginPath();
    ctx.lineWidth = Math.max(0.5, ((a.w + b.w) / 2) * scale);
    ctx.moveTo(sx, sy);
    ctx.quadraticCurveTo(X(a), Y(a), ex, ey);
    if (i === pts.length - 1) ctx.lineTo(X(b), Y(b));
    ctx.stroke();
  }
}

export function drawStrokes(ctx: Ink, strokes: readonly Stroke[], scale: number, dx = 0, dy = 0): void {
  for (const s of strokes) drawStroke(ctx, s, scale, dx, dy);
}

// --- PNG met dpi ----------------------------------------------------------------------------

let table: Uint32Array | null = null;

export function crc32(bytes: Uint8Array): number {
  if (!table) {
    table = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      table[n] = c >>> 0;
    }
  }
  let crc = 0xffffffff;
  for (const b of bytes) crc = table[(crc ^ b) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}

const SIGNATURE = [137, 80, 78, 71, 13, 10, 26, 10];

/** De PNG met een pHYs-blok (dpi) direct na IHDR; een bestaand pHYs-blok gaat eruit. */
export function withDpi(png: Uint8Array, dpi: number): Uint8Array {
  if (png.length < 33 || SIGNATURE.some((b, i) => png[i] !== b)) throw new Error("geen png");
  const view = new DataView(png.buffer, png.byteOffset, png.byteLength);
  const chunks: Uint8Array[] = [png.subarray(0, 8)];
  let pos = 8;
  let added = false;
  while (pos + 12 <= png.length) {
    const len = view.getUint32(pos);
    const end = pos + 12 + len;
    if (end > png.length) throw new Error("kapotte png");
    const type = String.fromCharCode(...png.subarray(pos + 4, pos + 8));
    if (type !== "pHYs") chunks.push(png.subarray(pos, end));
    if (type === "IHDR" && !added) {
      chunks.push(physChunk(dpi));
      added = true;
    }
    pos = end;
  }
  const out = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0));
  let at = 0;
  for (const c of chunks) {
    out.set(c, at);
    at += c.length;
  }
  return out;
}

function physChunk(dpi: number): Uint8Array {
  const perMeter = Math.round(dpi / 0.0254);
  const chunk = new Uint8Array(21);
  const v = new DataView(chunk.buffer);
  v.setUint32(0, 9);
  chunk.set([0x70, 0x48, 0x59, 0x73], 4); // "pHYs"
  v.setUint32(8, perMeter);
  v.setUint32(12, perMeter);
  chunk[16] = 1; // per meter
  v.setUint32(17, crc32(chunk.subarray(4, 17)));
  return chunk;
}

/** De dpi in een PNG (pHYs), of null. */
export function dpiOf(png: Uint8Array): number | null {
  const view = new DataView(png.buffer, png.byteOffset, png.byteLength);
  let pos = 8;
  while (pos + 12 <= png.length) {
    const len = view.getUint32(pos);
    const type = String.fromCharCode(...png.subarray(pos + 4, pos + 8));
    if (type === "pHYs" && len === 9 && png[pos + 16] === 1) return Math.round(view.getUint32(pos + 8) * 0.0254);
    if (type === "IDAT") return null;
    pos += 12 + len;
  }
  return null;
}

// --- een foto of scan ------------------------------------------------------------------------

/** Wit papier doorzichtig maken (RGBA in place): helder = weg, donker = inkt, ertussen half.
 * Geeft het vak met de inkt (pixels) of null als alles wit was. */
export function whiteToAlpha(data: Uint8ClampedArray, width: number, height: number, light = 225, dark = 120): Box | null {
  let box: Box | null = null;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = (y * width + x) * 4;
      const l = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
      const keep = l >= light ? 0 : l <= dark ? 1 : (light - l) / (light - dark);
      const a = Math.round(data[i + 3] * keep);
      data[i + 3] = a;
      if (a > 24) {
        if (!box) box = { x0: x, y0: y, x1: x + 1, y1: y + 1 };
        else {
          if (x < box.x0) box.x0 = x;
          if (y < box.y0) box.y0 = y;
          if (x + 1 > box.x1) box.x1 = x + 1;
          if (y + 1 > box.y1) box.y1 = y + 1;
        }
      }
    }
  }
  return box;
}

/** De grootte van een ingeladen afbeelding na bijsnijden: EXPORT_W breed (groter of kleiner),
 * hooguit EXPORT_MAX_H hoog. */
export function rasterSize(w: number, h: number): { width: number; height: number } {
  let scale = EXPORT_W / Math.max(1, w);
  if (h * scale > EXPORT_MAX_H) scale = EXPORT_MAX_H / Math.max(1, h);
  return { width: Math.max(1, Math.round(w * scale)), height: Math.max(1, Math.round(h * scale)) };
}
