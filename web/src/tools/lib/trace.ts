// Foto naar SVG (vectoriseren, potrace/vtracer-achtig, eigen code): de kleuren terugbrengen tot
// een paar (k-means), per kleur de randen van de vlakken volgen langs de pixelranden, de lijnen
// vereenvoudigen (Ramer-Douglas-Peucker) en eventueel afronden (kwadratische bochten door de
// middens). Elke kleur wordt één <path>; gaten volgen vanzelf uit de draairichting (nonzero).

export interface TraceOptions {
  /** Hoeveel kleuren (2..32); 1 = zwart-wit met drempel */
  colors: number;
  /** Zwart-wit: de drempel (0..255) voor de helderheid */
  threshold: number;
  /** Hoe ver een vereenvoudigde lijn van de pixelrand mag liggen (px, 0.2..4) */
  tolerance: number;
  /** Bochten in plaats van rechte stukken */
  smooth: boolean;
  /** Vlakken kleiner dan zoveel pixels weglaten (ruis) */
  minArea: number;
}

export const TRACE_DEFAULTS: TraceOptions = { colors: 8, threshold: 128, tolerance: 1, smooth: true, minArea: 4 };

type Pt = [number, number];
type Rgb = [number, number, number];

const hex = (c: Rgb): string => `#${c.map((v) => Math.round(v).toString(16).padStart(2, "0")).join("")}`;

/** Een eenvoudige, reproduceerbare willekeur (de uitkomst hangt niet van Math.random af). */
function rng(seed: number): () => number {
  let s = seed >>> 0 || 1;
  return () => {
    s ^= s << 13;
    s ^= s >>> 17;
    s ^= s << 5;
    return (s >>> 0) / 4294967296;
  };
}

/** k-means op (een steekproef van) de niet-doorzichtige pixels; k-means++ om te beginnen. */
export function quantize(data: Uint8ClampedArray, k: number): Rgb[] {
  const pts: Rgb[] = [];
  const total = data.length / 4;
  const step = Math.max(1, Math.floor(total / 20000));
  for (let i = 0; i < total; i += step) {
    if (data[i * 4 + 3] >= 128) pts.push([data[i * 4], data[i * 4 + 1], data[i * 4 + 2]]);
  }
  if (!pts.length) return [];
  const rand = rng(pts.length);
  const d2 = (a: Rgb, b: Rgb) => (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2;
  const centers: Rgb[] = [pts[Math.floor(rand() * pts.length)]];
  const dist = pts.map((p) => d2(p, centers[0]));
  while (centers.length < k) {
    const sum = dist.reduce((a, b) => a + b, 0);
    if (sum === 0) break; // minder verschillende kleuren dan k
    let r = rand() * sum;
    let idx = 0;
    while (idx < pts.length - 1 && (r -= dist[idx]) > 0) idx++;
    centers.push([...pts[idx]] as Rgb);
    for (let i = 0; i < pts.length; i++) dist[i] = Math.min(dist[i], d2(pts[i], centers[centers.length - 1]));
  }
  for (let iter = 0; iter < 12; iter++) {
    const acc = centers.map(() => [0, 0, 0, 0]);
    for (const p of pts) {
      let best = 0;
      let bd = Infinity;
      for (let c = 0; c < centers.length; c++) {
        const d = d2(p, centers[c]);
        if (d < bd) {
          bd = d;
          best = c;
        }
      }
      const a = acc[best];
      a[0] += p[0];
      a[1] += p[1];
      a[2] += p[2];
      a[3]++;
    }
    let moved = 0;
    acc.forEach((a, c) => {
      if (!a[3]) return;
      const next: Rgb = [a[0] / a[3], a[1] / a[3], a[2] / a[3]];
      moved += d2(next, centers[c]);
      centers[c] = next;
    });
    if (moved < 1) break;
  }
  return centers.map((c) => c.map(Math.round) as Rgb);
}

/** Per pixel de index van de dichtstbijzijnde kleur, of -1 (doorzichtig). */
export function labels(data: Uint8ClampedArray, palette: readonly Rgb[]): Int16Array {
  const out = new Int16Array(data.length / 4);
  for (let i = 0; i < out.length; i++) {
    if (data[i * 4 + 3] < 128) {
      out[i] = -1;
      continue;
    }
    let best = 0;
    let bd = Infinity;
    for (let c = 0; c < palette.length; c++) {
      const p = palette[c];
      const d = (data[i * 4] - p[0]) ** 2 + (data[i * 4 + 1] - p[1]) ** 2 + (data[i * 4 + 2] - p[2]) ** 2;
      if (d < bd) {
        bd = d;
        best = c;
      }
    }
    out[i] = best;
  }
  return out;
}

/** Kleine eilandjes (minder dan minArea pixels) krijgen de kleur van een buur: minder ruis. */
export function despeckle(lab: Int16Array, w: number, h: number, minArea: number): void {
  if (minArea <= 1) return;
  const seen = new Uint8Array(lab.length);
  const stack: number[] = [];
  const region: number[] = [];
  for (let start = 0; start < lab.length; start++) {
    if (seen[start]) continue;
    const c = lab[start];
    region.length = 0;
    stack.push(start);
    seen[start] = 1;
    let neighbour = -2;
    while (stack.length) {
      const i = stack.pop() as number;
      region.push(i);
      const x = i % w;
      const y = (i - x) / w;
      for (const j of [x > 0 ? i - 1 : -1, x < w - 1 ? i + 1 : -1, y > 0 ? i - w : -1, y < h - 1 ? i + w : -1]) {
        if (j < 0) continue;
        if (lab[j] === c) {
          if (!seen[j]) {
            seen[j] = 1;
            stack.push(j);
          }
        } else if (neighbour === -2) neighbour = lab[j];
      }
    }
    if (region.length < minArea && neighbour !== -2) for (const i of region) lab[i] = neighbour;
  }
}

/** De randen van de vlakken met `mask[i]` waar, als gesloten lussen langs de pixelranden.
 * Buitenranden lopen met de klok mee (y naar beneden), gaten tegen de klok in. */
export function contours(mask: Uint8Array, w: number, h: number): Pt[][] {
  const W = w + 1;
  const next = new Map<number, number[]>();
  const add = (ax: number, ay: number, bx: number, by: number) => {
    const key = ay * W + ax;
    const list = next.get(key);
    if (list) list.push(by * W + bx);
    else next.set(key, [by * W + bx]);
  };
  const at = (x: number, y: number) => x >= 0 && y >= 0 && x < w && y < h && mask[y * w + x] === 1;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (!at(x, y)) continue;
      if (!at(x, y - 1)) add(x, y, x + 1, y);
      if (!at(x + 1, y)) add(x + 1, y, x + 1, y + 1);
      if (!at(x, y + 1)) add(x + 1, y + 1, x, y + 1);
      if (!at(x - 1, y)) add(x, y + 1, x, y);
    }
  }
  const loops: Pt[][] = [];
  for (const [startKey] of next) {
    while ((next.get(startKey)?.length ?? 0) > 0) {
      const loop: Pt[] = [];
      let key = startKey;
      let prev = -1;
      for (let guard = 0; guard < 4 * (w + 1) * (h + 1); guard++) {
        const list = next.get(key);
        if (!list || !list.length) break;
        // Twee kanten uit één punt (schaakbord): de rechtse bocht, zodat diagonale vlakken los blijven
        let pick = 0;
        if (list.length > 1 && prev >= 0) {
          const px = prev % W;
          const py = (prev - px) / W;
          const kx = key % W;
          const ky = (key - kx) / W;
          const dx = kx - px;
          const dy = ky - py;
          pick = Math.max(
            0,
            list.findIndex((n) => {
              const nx = (n % W) - kx;
              const ny = (n - (n % W)) / W - ky;
              return dx * ny - dy * nx > 0;
            }),
          );
        }
        const to = list.splice(pick, 1)[0];
        loop.push([key % W, (key - (key % W)) / W]);
        prev = key;
        key = to;
        if (key === startKey) break;
      }
      if (loop.length >= 4) loops.push(loop);
    }
  }
  return loops;
}

export function area(loop: readonly Pt[]): number {
  let a = 0;
  for (let i = 0; i < loop.length; i++) {
    const [x1, y1] = loop[i];
    const [x2, y2] = loop[(i + 1) % loop.length];
    a += x1 * y2 - x2 * y1;
  }
  return a / 2;
}

function rdp(pts: readonly Pt[], tol: number): Pt[] {
  if (pts.length < 3) return [...pts];
  const [ax, ay] = pts[0];
  const [bx, by] = pts[pts.length - 1];
  const len = Math.hypot(bx - ax, by - ay) || 1;
  let far = 0;
  let idx = 0;
  for (let i = 1; i < pts.length - 1; i++) {
    const d = Math.abs((by - ay) * pts[i][0] - (bx - ax) * pts[i][1] + bx * ay - by * ax) / len;
    if (d > far) {
      far = d;
      idx = i;
    }
  }
  if (far <= tol) return [pts[0], pts[pts.length - 1]];
  return [...rdp(pts.slice(0, idx + 1), tol).slice(0, -1), ...rdp(pts.slice(idx), tol)];
}

/** Een gesloten lus vereenvoudigen: knippen bij het punt dat het verst van het begin ligt. */
export function simplify(loop: readonly Pt[], tol: number): Pt[] {
  if (loop.length < 4) return [...loop];
  let idx = 0;
  let far = -1;
  for (let i = 1; i < loop.length; i++) {
    const d = (loop[i][0] - loop[0][0]) ** 2 + (loop[i][1] - loop[0][1]) ** 2;
    if (d > far) {
      far = d;
      idx = i;
    }
  }
  const a = rdp(loop.slice(0, idx + 1), tol);
  const b = rdp([...loop.slice(idx), loop[0]], tol);
  return [...a.slice(0, -1), ...b.slice(0, -1)];
}

const n = (v: number): string => String(Math.round(v * 100) / 100);

/** Het pad van één lus: rechte stukken, of kwadratische bochten door de middens van de stukken. */
export function pathOf(loop: readonly Pt[], smooth: boolean): string {
  if (loop.length < 3) return "";
  if (!smooth) return `M${loop.map(([x, y]) => `${n(x)} ${n(y)}`).join("L")}Z`;
  const mid = (a: Pt, b: Pt): Pt => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  const m0 = mid(loop[loop.length - 1], loop[0]);
  let d = `M${n(m0[0])} ${n(m0[1])}`;
  for (let i = 0; i < loop.length; i++) {
    const p = loop[i];
    const m = mid(p, loop[(i + 1) % loop.length]);
    d += `Q${n(p[0])} ${n(p[1])} ${n(m[0])} ${n(m[1])}`;
  }
  return `${d}Z`;
}

export interface TraceResult {
  svg: string;
  colors: string[];
  paths: number;
}

/** Het hele beeld (RGBA, w×h) als SVG van width×height (de maat van het origineel). */
export function trace(data: Uint8ClampedArray, w: number, h: number, o: TraceOptions, width = w, height = h): TraceResult {
  let palette: Rgb[];
  let lab: Int16Array;
  if (o.colors <= 1) {
    palette = [[0, 0, 0]];
    lab = new Int16Array(w * h);
    for (let i = 0; i < lab.length; i++) {
      const lum = 0.299 * data[i * 4] + 0.587 * data[i * 4 + 1] + 0.114 * data[i * 4 + 2];
      lab[i] = data[i * 4 + 3] >= 128 && lum < o.threshold ? 0 : -1;
    }
  } else {
    palette = quantize(data, Math.max(2, Math.min(32, o.colors)));
    lab = labels(data, palette);
  }
  despeckle(lab, w, h, o.minArea);
  // De grootste vlakken eerst: kleine kleuren komen erbovenop
  const count = palette.map((_, c) => lab.reduce((a, v) => a + (v === c ? 1 : 0), 0));
  const order = palette.map((_, c) => c).sort((a, b) => count[b] - count[a]);
  const parts: string[] = [];
  const used: string[] = [];
  let paths = 0;
  const mask = new Uint8Array(w * h);
  for (const c of order) {
    if (!count[c]) continue;
    for (let i = 0; i < mask.length; i++) mask[i] = lab[i] === c ? 1 : 0;
    const d = contours(mask, w, h)
      .map((loop) => pathOf(simplify(loop, o.tolerance), o.smooth))
      .filter(Boolean)
      .join("");
    if (!d) continue;
    const color = hex(palette[c]);
    used.push(color);
    paths++;
    // Een dunne rand in dezelfde kleur dicht de haarscheurtjes tussen buurvlakken
    parts.push(`<path fill="${color}" stroke="${color}" stroke-width="0.5" d="${d}"/>`);
  }
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${w} ${h}">` +
    parts.join("") +
    "</svg>";
  return { svg, colors: used, paths };
}
