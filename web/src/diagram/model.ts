// Diagrammen (plugin diagrammen, docs/diagrammen.md): het model van een diagram, de meetkunde
// van vormen en verbindingen, SVG maken, en draw.io-bestanden inlezen. Puur (geen React, geen
// DOM), zodat de tests alles nakijken. De editor zelf: DiagramEditor.tsx.

export type ShapeType =
  | "rect"
  | "rounded"
  | "ellipse"
  | "diamond"
  | "parallelogram"
  | "hexagon"
  | "triangle"
  | "cylinder"
  | "document"
  | "note"
  | "text"
  | "actor"
  | "container"
  | "cloud";

export const SHAPE_TYPES: readonly ShapeType[] = [
  "rect",
  "rounded",
  "ellipse",
  "diamond",
  "parallelogram",
  "hexagon",
  "triangle",
  "cylinder",
  "document",
  "note",
  "cloud",
  "actor",
  "container",
  "text",
];

export interface Shape {
  id: string;
  type: ShapeType;
  x: number;
  y: number;
  w: number;
  h: number;
  text: string;
  fill: string;
  stroke: string;
  textColor: string;
  fontSize: number;
  strokeWidth: number;
  dash: boolean;
  bold?: boolean;
  align?: "left" | "center" | "right";
}

export type ArrowHead = "none" | "arrow" | "open" | "diamond" | "circle";
export type LinkStyle = "straight" | "orthogonal" | "curved";

export interface End {
  shape?: string;
  x: number;
  y: number;
}

export interface Link {
  id: string;
  from: End;
  to: End;
  style: LinkStyle;
  start: ArrowHead;
  end: ArrowHead;
  text: string;
  stroke: string;
  strokeWidth: number;
  dash: boolean;
}

export interface Page {
  name: string;
  shapes: Shape[];
  links: Link[];
}

export interface Diagram {
  format: "platform-diagram";
  version: 1;
  pages: Page[];
}

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Pt {
  x: number;
  y: number;
}

export const DEFAULT_SIZE: Record<ShapeType, [number, number]> = {
  rect: [140, 70],
  rounded: [140, 70],
  ellipse: [120, 80],
  diamond: [120, 100],
  parallelogram: [150, 70],
  hexagon: [140, 80],
  triangle: [110, 100],
  cylinder: [100, 110],
  document: [130, 90],
  note: [140, 110],
  cloud: [160, 100],
  actor: [50, 90],
  container: [320, 220],
  text: [140, 40],
};

export function emptyDiagram(pageName = "Pagina 1"): Diagram {
  return { format: "platform-diagram", version: 1, pages: [{ name: pageName, shapes: [], links: [] }] };
}

let counter = 0;
export function newId(prefix = "s"): string {
  counter = (counter + 1) % 1_000_000;
  return `${prefix}${Date.now().toString(36)}${counter.toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
}

export function makeShape(type: ShapeType, x: number, y: number, text = ""): Shape {
  const [w, h] = DEFAULT_SIZE[type];
  const plain = type === "text";
  return {
    id: newId("s"),
    type,
    x: Math.round(x - w / 2),
    y: Math.round(y - h / 2),
    w,
    h,
    text,
    fill: plain ? "none" : type === "note" ? "#fff4a8" : type === "container" ? "#f4f6fa" : "#ffffff",
    stroke: plain ? "none" : "#334155",
    textColor: "#111827",
    fontSize: 14,
    strokeWidth: plain ? 0 : 1.5,
    dash: type === "container",
  };
}

export function makeLink(from: End, to: End): Link {
  return { id: newId("l"), from, to, style: "orthogonal", start: "none", end: "arrow", text: "", stroke: "#334155", strokeWidth: 1.5, dash: false };
}

// --- meetkunde -----------------------------------------------------------------------------

export function center(b: Box): Pt {
  return { x: b.x + b.w / 2, y: b.y + b.h / 2 };
}

export function inside(p: Pt, b: Box, pad = 0): boolean {
  return p.x >= b.x - pad && p.x <= b.x + b.w + pad && p.y >= b.y - pad && p.y <= b.y + b.h + pad;
}

export function intersects(a: Box, b: Box): boolean {
  return a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
}

/** Een rechthoek uit twee punten (slepen in elke richting). */
export function boxOf(a: Pt, b: Pt): Box {
  return { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y) };
}

export function bounds(boxes: readonly Box[]): Box | null {
  if (!boxes.length) return null;
  const x = Math.min(...boxes.map((b) => b.x));
  const y = Math.min(...boxes.map((b) => b.y));
  const r = Math.max(...boxes.map((b) => b.x + b.w));
  const btm = Math.max(...boxes.map((b) => b.y + b.h));
  return { x, y, w: r - x, h: btm - y };
}

export function snap(v: number, grid: number): number {
  return grid > 0 ? Math.round(v / grid) * grid : v;
}

/** Waar de lijn van het midden van de vorm naar `toward` de rand raakt (ellips, ruit of rechthoek). */
export function boundaryPoint(s: Shape, toward: Pt): Pt {
  const c = center(s);
  const dx = toward.x - c.x;
  const dy = toward.y - c.y;
  if (dx === 0 && dy === 0) return c;
  const a = s.w / 2;
  const b = s.h / 2;
  let t: number;
  if (s.type === "ellipse" || s.type === "cloud") {
    t = 1 / Math.sqrt((dx * dx) / (a * a) + (dy * dy) / (b * b));
  } else if (s.type === "diamond") {
    t = 1 / (Math.abs(dx) / a + Math.abs(dy) / b);
  } else {
    t = Math.min(a / Math.abs(dx || 1e-9), b / Math.abs(dy || 1e-9));
  }
  return { x: c.x + dx * t, y: c.y + dy * t };
}

export type Side = "top" | "right" | "bottom" | "left";

/** De vier aanknopingspunten (midden van elke zijde). */
export function ports(b: Box): Record<Side, Pt> {
  return {
    top: { x: b.x + b.w / 2, y: b.y },
    right: { x: b.x + b.w, y: b.y + b.h / 2 },
    bottom: { x: b.x + b.w / 2, y: b.y + b.h },
    left: { x: b.x, y: b.y + b.h / 2 },
  };
}

/** De zijde van de vorm die naar het andere punt kijkt. */
export function facing(b: Box, other: Pt): Side {
  const c = center(b);
  const dx = (other.x - c.x) / (b.w || 1);
  const dy = (other.y - c.y) / (b.h || 1);
  if (Math.abs(dx) >= Math.abs(dy)) return dx >= 0 ? "right" : "left";
  return dy >= 0 ? "bottom" : "top";
}

/** De punten van een verbinding: begin, eventuele knikken, einde. */
export function route(link: Link, shapes: ReadonlyMap<string, Shape>): Pt[] {
  const a = link.from.shape ? shapes.get(link.from.shape) : undefined;
  const b = link.to.shape ? shapes.get(link.to.shape) : undefined;
  const pa: Pt = a ? center(a) : { x: link.from.x, y: link.from.y };
  const pb: Pt = b ? center(b) : { x: link.to.x, y: link.to.y };
  if (link.style !== "orthogonal") {
    const start = a ? boundaryPoint(a, pb) : pa;
    const end = b ? boundaryPoint(b, pa) : pb;
    return [start, end];
  }
  const sa: Side = a ? facing(a, pb) : Math.abs(pb.x - pa.x) >= Math.abs(pb.y - pa.y) ? (pb.x >= pa.x ? "right" : "left") : pb.y >= pa.y ? "bottom" : "top";
  const sb: Side = b ? facing(b, pa) : opposite(sa);
  const start = a ? ports(a)[sa] : pa;
  const end = b ? ports(b)[sb] : pb;
  const horizontal = (s: Side) => s === "left" || s === "right";
  if (horizontal(sa) && horizontal(sb)) {
    const mx = (start.x + end.x) / 2;
    return simplify([start, { x: mx, y: start.y }, { x: mx, y: end.y }, end]);
  }
  if (!horizontal(sa) && !horizontal(sb)) {
    const my = (start.y + end.y) / 2;
    return simplify([start, { x: start.x, y: my }, { x: end.x, y: my }, end]);
  }
  // Eén knik
  return simplify(horizontal(sa) ? [start, { x: end.x, y: start.y }, end] : [start, { x: start.x, y: end.y }, end]);
}

function opposite(s: Side): Side {
  return s === "left" ? "right" : s === "right" ? "left" : s === "top" ? "bottom" : "top";
}

/** Punten die niets toevoegen (op één lijn, of dubbel) eruit. */
export function simplify(pts: Pt[]): Pt[] {
  const out: Pt[] = [];
  for (const p of pts) {
    const last = out[out.length - 1];
    if (last && Math.abs(last.x - p.x) < 0.01 && Math.abs(last.y - p.y) < 0.01) continue;
    if (out.length >= 2) {
      const q = out[out.length - 2];
      const collinear = (Math.abs(q.x - last.x) < 0.01 && Math.abs(last.x - p.x) < 0.01) || (Math.abs(q.y - last.y) < 0.01 && Math.abs(last.y - p.y) < 0.01);
      if (collinear) out.pop();
    }
    out.push(p);
  }
  return out;
}

/** Het midden van een verbinding (voor het label): halverwege de lengte. */
export function midpoint(pts: readonly Pt[]): Pt {
  const seg = pts.slice(1).map((p, i) => Math.hypot(p.x - pts[i].x, p.y - pts[i].y));
  let half = seg.reduce((s, l) => s + l, 0) / 2;
  for (let i = 0; i < seg.length; i++) {
    if (half <= seg[i] || i === seg.length - 1) {
      const f = seg[i] ? half / seg[i] : 0;
      return { x: pts[i].x + (pts[i + 1].x - pts[i].x) * f, y: pts[i].y + (pts[i + 1].y - pts[i].y) * f };
    }
    half -= seg[i];
  }
  return pts[0];
}

/** Het pad (SVG d) van een verbinding. */
export function linkPath(pts: readonly Pt[], style: LinkStyle): string {
  if (style === "curved" && pts.length === 2) {
    const [a, b] = pts;
    const dx = (b.x - a.x) / 2;
    return `M${r(a.x)} ${r(a.y)}C${r(a.x + dx)} ${r(a.y)} ${r(b.x - dx)} ${r(b.y)} ${r(b.x)} ${r(b.y)}`;
  }
  return pts.map((p, i) => `${i ? "L" : "M"}${r(p.x)} ${r(p.y)}`).join("");
}

const r = (v: number) => Math.round(v * 10) / 10;

/** Het pad (SVG d) van de omtrek van een vorm, in zijn eigen vak. */
export function shapePath(s: Shape): string {
  const { x, y, w, h } = s;
  switch (s.type) {
    case "rect":
    case "container":
    case "text":
      return `M${x} ${y}h${w}v${h}h${-w}Z`;
    case "rounded": {
      const k = Math.min(12, w / 4, h / 4);
      return `M${x + k} ${y}h${w - 2 * k}a${k} ${k} 0 0 1 ${k} ${k}v${h - 2 * k}a${k} ${k} 0 0 1 ${-k} ${k}h${-(w - 2 * k)}a${k} ${k} 0 0 1 ${-k} ${-k}v${-(h - 2 * k)}a${k} ${k} 0 0 1 ${k} ${-k}Z`;
    }
    case "ellipse":
      return `M${x} ${y + h / 2}a${w / 2} ${h / 2} 0 1 0 ${w} 0a${w / 2} ${h / 2} 0 1 0 ${-w} 0Z`;
    case "diamond":
      return `M${x + w / 2} ${y}L${x + w} ${y + h / 2}L${x + w / 2} ${y + h}L${x} ${y + h / 2}Z`;
    case "parallelogram": {
      const k = Math.min(w / 4, 24);
      return `M${x + k} ${y}H${x + w}L${x + w - k} ${y + h}H${x}Z`;
    }
    case "hexagon": {
      const k = Math.min(w / 4, 24);
      return `M${x + k} ${y}H${x + w - k}L${x + w} ${y + h / 2}L${x + w - k} ${y + h}H${x + k}L${x} ${y + h / 2}Z`;
    }
    case "triangle":
      return `M${x + w / 2} ${y}L${x + w} ${y + h}H${x}Z`;
    case "cylinder": {
      const e = Math.min(h / 6, 14);
      return `M${x} ${y + e}a${w / 2} ${e} 0 0 1 ${w} 0v${h - 2 * e}a${w / 2} ${e} 0 0 1 ${-w} 0Z M${x} ${y + e}a${w / 2} ${e} 0 0 0 ${w} 0`;
    }
    case "document": {
      const k = Math.min(h / 6, 12);
      return `M${x} ${y}h${w}v${h - k}c${-w / 4} ${-2 * k} ${-w / 2} ${2 * k} ${-w / 2} 0s${-w / 4} ${-2 * k} ${-w / 2} 0Z`;
    }
    case "note": {
      const k = Math.min(18, w / 5, h / 5);
      return `M${x} ${y}h${w - k}l${k} ${k}v${h - k}h${-w}Z M${x + w - k} ${y}v${k}h${k}`;
    }
    case "cloud": {
      const cx = x + w / 2;
      const cy = y + h / 2;
      const rx = w / 2;
      const ry = h / 2;
      const bumps = 8;
      let d = "";
      for (let i = 0; i <= bumps; i++) {
        const a = (i / bumps) * Math.PI * 2;
        const px = cx + rx * 0.85 * Math.cos(a);
        const py = cy + ry * 0.8 * Math.sin(a);
        if (i === 0) d += `M${r(px)} ${r(py)}`;
        else d += `A${r(rx * 0.3)} ${r(ry * 0.35)} 0 0 1 ${r(px)} ${r(py)}`;
      }
      return `${d}Z`;
    }
    case "actor": {
      const hr = Math.min(w, h) * 0.2;
      const hx = x + w / 2;
      const neck = y + 2 * hr;
      const hip = y + h * 0.62;
      return `M${hx - hr} ${y + hr}a${hr} ${hr} 0 1 0 ${2 * hr} 0a${hr} ${hr} 0 1 0 ${-2 * hr} 0 M${hx} ${neck}V${hip} M${x} ${neck + h * 0.12}H${x + w} M${hx} ${hip}L${x + w * 0.1} ${y + h} M${hx} ${hip}L${x + w * 0.9} ${y + h}`;
    }
  }
}

// --- SVG -----------------------------------------------------------------------------------

function esc(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

const COLOR = /^(#[0-9a-f]{3,8}|none|transparent|[a-z]{3,20})$/i;
export function safeColor(c: string, fallback: string): string {
  return COLOR.test(c) ? c : fallback;
}

/** De regels tekst van een vorm, binnen zijn breedte (ruwe schatting: 0,55 em per teken). */
export function wrapText(text: string, width: number, fontSize: number): string[] {
  const max = Math.max(1, Math.floor((width - 8) / (fontSize * 0.55)));
  const out: string[] = [];
  for (const para of text.split("\n")) {
    let line = "";
    for (const word of para.split(/\s+/)) {
      if (!word) continue;
      if (!line) line = word;
      else if ((line + " " + word).length <= max) line += ` ${word}`;
      else {
        out.push(line);
        line = word;
      }
      while (line.length > max) {
        out.push(line.slice(0, max));
        line = line.slice(max);
      }
    }
    out.push(line);
  }
  return out;
}

export function textSvg(s: Shape): string {
  if (!s.text) return "";
  const lines = wrapText(s.text, s.w, s.fontSize);
  const lh = s.fontSize * 1.25;
  const anchor = s.align === "left" ? "start" : s.align === "right" ? "end" : "middle";
  const tx = s.align === "left" ? s.x + 6 : s.align === "right" ? s.x + s.w - 6 : s.x + s.w / 2;
  // Een container en een acteur: de tekst bovenaan of eronder
  const top = s.type === "container" ? s.y + 8 + lh / 2 : s.type === "actor" ? s.y + s.h + 4 + lh / 2 : s.y + s.h / 2 - ((lines.length - 1) * lh) / 2;
  const fill = safeColor(s.textColor, "#111827");
  const weight = s.bold || s.type === "container" ? ' font-weight="600"' : "";
  return lines
    .map((l, i) => `<text x="${r(tx)}" y="${r(top + i * lh)}" font-size="${s.fontSize}"${weight} fill="${fill}" text-anchor="${anchor}" dominant-baseline="central">${esc(l)}</text>`)
    .join("");
}

export function shapeSvg(s: Shape): string {
  const dash = s.dash ? ' stroke-dasharray="6 4"' : "";
  const fill = s.type === "actor" ? "none" : safeColor(s.fill, "#ffffff");
  return `<path d="${shapePath(s)}" fill="${fill}" stroke="${safeColor(s.stroke, "#334155")}" stroke-width="${s.strokeWidth}"${dash} stroke-linejoin="round"/>${textSvg(s)}`;
}

/** De markers (pijlpunten) voor één kleur; ids per kleur zodat een rode pijl een rode punt heeft. */
export function markerId(head: ArrowHead, color: string): string {
  return `m-${head}-${color.replace(/[^a-z0-9]/gi, "")}`;
}

export function markerDefs(links: readonly Link[]): string {
  const seen = new Set<string>();
  let out = "";
  for (const l of links) {
    for (const head of [l.start, l.end]) {
      if (head === "none") continue;
      const color = safeColor(l.stroke, "#334155");
      const id = markerId(head, color);
      if (seen.has(id)) continue;
      seen.add(id);
      const shape =
        head === "arrow"
          ? `<path d="M0 0L10 5L0 10Z" fill="${color}"/>`
          : head === "open"
            ? `<path d="M0 0L10 5L0 10" fill="none" stroke="${color}" stroke-width="1.5"/>`
            : head === "diamond"
              ? `<path d="M0 5L5 0L10 5L5 10Z" fill="${color}"/>`
              : `<circle cx="5" cy="5" r="4" fill="#fff" stroke="${color}" stroke-width="1.5"/>`;
      out += `<marker id="${id}" viewBox="0 0 10 10" refX="${head === "arrow" || head === "open" ? 9 : 5}" refY="5" markerWidth="10" markerHeight="10" markerUnits="userSpaceOnUse" orient="auto-start-reverse">${shape}</marker>`;
    }
  }
  return out;
}

export function linkSvg(l: Link, shapes: ReadonlyMap<string, Shape>): string {
  const pts = route(l, shapes);
  const color = safeColor(l.stroke, "#334155");
  const ms = l.start !== "none" ? ` marker-start="url(#${markerId(l.start, color)})"` : "";
  const me = l.end !== "none" ? ` marker-end="url(#${markerId(l.end, color)})"` : "";
  const dash = l.dash ? ' stroke-dasharray="6 4"' : "";
  let label = "";
  if (l.text) {
    const m = midpoint(pts);
    const w = l.text.length * 7 + 10;
    label = `<rect x="${r(m.x - w / 2)}" y="${r(m.y - 10)}" width="${r(w)}" height="20" rx="4" fill="#ffffff"/><text x="${r(m.x)}" y="${r(m.y)}" font-size="12" fill="${color}" text-anchor="middle" dominant-baseline="central">${esc(l.text)}</text>`;
  }
  return `<path d="${linkPath(pts, l.style)}" fill="none" stroke="${color}" stroke-width="${l.strokeWidth}"${dash}${ms}${me} stroke-linejoin="round"/>${label}`;
}

export function pageBounds(p: Page): Box {
  const shapes = new Map(p.shapes.map((s) => [s.id, s]));
  const boxes: Box[] = [...p.shapes.map((s) => (s.type === "actor" ? { ...s, h: s.h + 24 } : s))];
  for (const l of p.links) {
    const pts = route(l, shapes);
    boxes.push(...pts.map((q) => ({ x: q.x, y: q.y, w: 1, h: 1 })));
  }
  return bounds(boxes) ?? { x: 0, y: 0, w: 400, h: 300 };
}

/** Een hele pagina als losse SVG (exporteren), met een rand eromheen. */
export function pageSvg(p: Page, margin = 20, background = "#ffffff"): string {
  const b = pageBounds(p);
  const shapes = new Map(p.shapes.map((s) => [s.id, s]));
  const vb = `${r(b.x - margin)} ${r(b.y - margin)} ${r(b.w + 2 * margin)} ${r(b.h + 2 * margin)}`;
  const bg = background ? `<rect x="${r(b.x - margin)}" y="${r(b.y - margin)}" width="${r(b.w + 2 * margin)}" height="${r(b.h + 2 * margin)}" fill="${background}"/>` : "";
  // Containers eerst (achteraan), dan de verbindingen, dan de rest
  const back = p.shapes.filter((s) => s.type === "container");
  const front = p.shapes.filter((s) => s.type !== "container");
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" width="${r(b.w + 2 * margin)}" height="${r(b.h + 2 * margin)}" viewBox="${vb}" font-family="system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif">` +
    `<defs>${markerDefs(p.links)}</defs>${bg}` +
    back.map(shapeSvg).join("") +
    p.links.map((l) => linkSvg(l, shapes)).join("") +
    front.map(shapeSvg).join("") +
    "</svg>"
  );
}

// --- inlezen -------------------------------------------------------------------------------

/** Een .diagram-bestand (JSON) nakijken; gooit bij iets wat geen diagram is. */
/** De naam van een pagina zonder naam; de editor geeft die in de taal van de app. */
export type PageName = (n: number) => string;
const PAGE_NL: PageName = (n) => `Pagina ${n}`;

export function parseDiagram(text: string, pageName: PageName = PAGE_NL): Diagram {
  const d = JSON.parse(text) as Partial<Diagram>;
  if (d?.format !== "platform-diagram" || !Array.isArray(d.pages) || d.pages.length === 0) throw new Error("not-a-diagram");
  return {
    format: "platform-diagram",
    version: 1,
    pages: d.pages.map((p, i) => ({
      name: typeof p.name === "string" ? p.name : pageName(i + 1),
      shapes: Array.isArray(p.shapes) ? p.shapes.filter((s) => s && typeof s.id === "string" && SHAPE_TYPES.includes(s.type)) : [],
      links: Array.isArray(p.links) ? p.links.filter((l) => l && typeof l.id === "string" && l.from && l.to) : [],
    })),
  };
}

function attrs(tag: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const m of tag.matchAll(/([\w:-]+)="([^"]*)"/g)) out[m[1]] = unxml(m[2]);
  return out;
}

function unxml(s: string): string {
  return s
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#xa;|&#10;/gi, "\n")
    .replace(/&#(\d+);/g, (_, n) => String.fromCharCode(Number(n)))
    .replace(/&amp;/g, "&");
}

function styleOf(s: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const part of s.split(";")) {
    if (!part) continue;
    const [k, v] = part.split("=");
    out[k] = v ?? "1";
  }
  return out;
}

/** HTML-labels van draw.io ("<b>a</b><br>b") naar platte tekst. */
export function plainLabel(v: string): string {
  return v
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/<\/?(div|p)\b[^>]*>/gi, "\n")
    .replace(/<[^>]+>/g, "")
    .replace(/&nbsp;/g, " ")
    .replace(/\n{2,}/g, "\n")
    .trim();
}

function drawioType(st: Record<string, string>): ShapeType {
  const shape = st.shape ?? "";
  if ("ellipse" in st || shape === "ellipse") return "ellipse";
  if ("rhombus" in st || shape === "rhombus") return "diamond";
  if ("text" in st) return "text";
  if (shape === "parallelogram") return "parallelogram";
  if (shape === "hexagon") return "hexagon";
  if (shape === "triangle") return "triangle";
  if (shape === "cylinder" || shape === "cylinder3" || shape === "datastore") return "cylinder";
  if (shape === "document") return "document";
  if (shape === "note") return "note";
  if (shape === "cloud") return "cloud";
  if (shape === "umlActor") return "actor";
  if ("swimlane" in st || st.container === "1") return "container";
  if (st.rounded === "1") return "rounded";
  return "rect";
}

function color(v: string | undefined, fallback: string): string {
  if (!v || v === "default") return fallback;
  return safeColor(v, fallback);
}

/** Eén <diagram> van draw.io: platte XML, of gecomprimeerd (deflate-raw + base64 + URI). */
async function diagramXml(inner: string): Promise<string> {
  const t = inner.trim();
  if (t.startsWith("<")) return t;
  const bin = Uint8Array.from(atob(t), (c) => c.charCodeAt(0));
  const stream = new Blob([bin]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
  const text = await new Response(stream).text();
  return decodeURIComponent(text);
}

/** Een draw.io-bestand (.drawio of .xml) als diagram: vormen, verbindingen, tekst en kleuren. */
export async function fromDrawio(xml: string, pageName: PageName = PAGE_NL): Promise<Diagram> {
  const pages: Page[] = [];
  const blocks = [...xml.matchAll(/<diagram\b([^>]*)>([\s\S]*?)<\/diagram>/g)];
  const sources = blocks.length ? blocks.map((m) => ({ name: attrs(m[1]).name, body: m[2] })) : [{ name: undefined, body: xml }];
  for (const [i, src] of sources.entries()) {
    const body = await diagramXml(src.body);
    const shapes: Shape[] = [];
    const links: Link[] = [];
    const ids = new Map<string, string>();
    const cells = [...body.matchAll(/<mxCell\b([^>]*?)(\/>|>([\s\S]*?)<\/mxCell>)/g)];
    const edges: { a: Record<string, string>; geo: string }[] = [];
    for (const m of cells) {
      const a = attrs(m[1]);
      const geoTag = /<mxGeometry\b([^>]*)/.exec(m[3] ?? "")?.[1] ?? "";
      if (a.vertex === "1") {
        const g = attrs(geoTag);
        const st = styleOf(a.style ?? "");
        const type = drawioType(st);
        const s = makeShape(type, 0, 0, plainLabel(a.value ?? ""));
        s.x = Number(g.x ?? 0);
        s.y = Number(g.y ?? 0);
        s.w = Number(g.width ?? s.w);
        s.h = Number(g.height ?? s.h);
        s.fill = type === "text" ? "none" : color(st.fillColor, s.fill);
        s.stroke = type === "text" ? "none" : color(st.strokeColor, s.stroke);
        s.textColor = color(st.fontColor, s.textColor);
        s.fontSize = Number(st.fontSize) || 12;
        s.dash = st.dashed === "1";
        s.bold = (Number(st.fontStyle) & 1) === 1;
        if (st.align === "left" || st.align === "right") s.align = st.align;
        ids.set(a.id, s.id);
        shapes.push(s);
      } else if (a.edge === "1") {
        edges.push({ a, geo: m[3] ?? "" });
      }
    }
    // Een vorm in een groep (parent): draw.io zet x/y ten opzichte van die ouder
    const byDrawio = new Map(cells.map((m) => attrs(m[1])).filter((a) => a.vertex === "1").map((a) => [a.id, a]));
    for (const s of shapes) {
      const orig = [...ids.entries()].find(([, v]) => v === s.id)?.[0];
      let parent = orig ? byDrawio.get(orig)?.parent : undefined;
      let guard = 0;
      while (parent && ids.has(parent) && guard++ < 20) {
        const p = shapes.find((x) => x.id === ids.get(parent as string));
        if (!p) break;
        s.x += p.x;
        s.y += p.y;
        parent = byDrawio.get(parent)?.parent;
      }
    }
    for (const { a, geo } of edges) {
      const st = styleOf(a.style ?? "");
      const point = (as: string): End => {
        const m = new RegExp(`<mxPoint\\b([^>]*as="${as}"[^>]*)`).exec(geo);
        const p = m ? attrs(m[1]) : {};
        return { x: Number(p.x ?? 0), y: Number(p.y ?? 0) };
      };
      const from: End = a.source && ids.has(a.source) ? { shape: ids.get(a.source), x: 0, y: 0 } : point("sourcePoint");
      const to: End = a.target && ids.has(a.target) ? { shape: ids.get(a.target), x: 0, y: 0 } : point("targetPoint");
      const l = makeLink(from, to);
      l.text = plainLabel(a.value ?? "");
      l.stroke = color(st.strokeColor, l.stroke);
      l.dash = st.dashed === "1";
      l.style = st.edgeStyle === "orthogonalEdgeStyle" || st.edgeStyle === "elbowEdgeStyle" ? "orthogonal" : st.curved === "1" ? "curved" : "straight";
      l.end = st.endArrow === "none" ? "none" : st.endArrow === "open" ? "open" : st.endArrow === "diamond" || st.endArrow === "diamondThin" ? "diamond" : st.endArrow === "oval" ? "circle" : "arrow";
      l.start = !st.startArrow || st.startArrow === "none" ? "none" : st.startArrow === "open" ? "open" : st.startArrow === "diamond" ? "diamond" : st.startArrow === "oval" ? "circle" : "arrow";
      links.push(l);
    }
    pages.push({ name: src.name || pageName(i + 1), shapes, links });
  }
  if (!pages.length || pages.every((p) => !p.shapes.length && !p.links.length)) throw new Error("empty-drawio");
  return { format: "platform-diagram", version: 1, pages };
}

// --- geschiedenis --------------------------------------------------------------------------

/** Ongedaan maken en opnieuw: momentopnamen van het hele diagram (klein genoeg als JSON). */
export class History {
  private past: string[] = [];
  private future: string[] = [];
  constructor(private limit = 200) {}

  push(snapshot: Diagram): void {
    const s = JSON.stringify(snapshot);
    if (this.past[this.past.length - 1] === s) return;
    this.past.push(s);
    if (this.past.length > this.limit) this.past.shift();
    this.future = [];
  }

  undo(current: Diagram): Diagram | null {
    const prev = this.past.pop();
    if (!prev) return null;
    this.future.push(JSON.stringify(current));
    return JSON.parse(prev) as Diagram;
  }

  redo(current: Diagram): Diagram | null {
    const next = this.future.pop();
    if (!next) return null;
    this.past.push(JSON.stringify(current));
    return JSON.parse(next) as Diagram;
  }

  /** De laatste stap weg zonder terug te gaan (een klik die niets veranderde). */
  dropLast(): void {
    this.past.pop();
  }

  get canUndo(): boolean {
    return this.past.length > 0;
  }

  get canRedo(): boolean {
    return this.future.length > 0;
  }
}

/** Uitlijnen van meerdere vormen. */
export type Align = "left" | "hcenter" | "right" | "top" | "vcenter" | "bottom";

export function align(shapes: readonly Shape[], how: Align): Shape[] {
  const b = bounds(shapes);
  if (!b) return [...shapes];
  return shapes.map((s) => {
    switch (how) {
      case "left":
        return { ...s, x: b.x };
      case "right":
        return { ...s, x: b.x + b.w - s.w };
      case "hcenter":
        return { ...s, x: Math.round(b.x + b.w / 2 - s.w / 2) };
      case "top":
        return { ...s, y: b.y };
      case "bottom":
        return { ...s, y: b.y + b.h - s.h };
      case "vcenter":
        return { ...s, y: Math.round(b.y + b.h / 2 - s.h / 2) };
    }
  });
}

/** Gelijk verdelen (horizontaal of verticaal): gelijke ruimte tussen de vormen. */
export function distribute(shapes: readonly Shape[], axis: "h" | "v"): Shape[] {
  if (shapes.length < 3) return [...shapes];
  const key = axis === "h" ? "x" : "y";
  const size = axis === "h" ? "w" : "h";
  const sorted = [...shapes].sort((a, b) => a[key] - b[key]);
  const first = sorted[0];
  const last = sorted[sorted.length - 1];
  const total = sorted.reduce((s, x) => s + x[size], 0);
  const gap = (last[key] + last[size] - first[key] - total) / (sorted.length - 1);
  let pos = first[key];
  const placed = new Map<string, number>();
  for (const s of sorted) {
    placed.set(s.id, Math.round(pos));
    pos += s[size] + gap;
  }
  return shapes.map((s) => ({ ...s, [key]: placed.get(s.id) ?? s[key] }));
}
