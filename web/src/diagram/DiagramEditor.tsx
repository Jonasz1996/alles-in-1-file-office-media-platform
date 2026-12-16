// Diagrammen tekenen (plugin diagrammen, docs/diagrammen.md): een Visio-alternatief in Studio.
// Vormen uit het palet slepen of klikken, verbinden (sleep van een blauw punt naar een andere
// vorm), tekst (dubbelklik), stijl rechts, pagina's onderaan. Opslaan als .diagram in Bestanden,
// draw.io (.drawio) inlezen, exporteren als SVG of PNG. Het model en de meetkunde: model.ts.
import { type DragEvent as ReactDragEvent, type JSX, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type FileNode } from "../api";
import { FolderPicker } from "../FolderPicker";
import { errorText, t } from "../i18n";
import { useLocation } from "../router";
import { askSave, fetchFile, SaveHost } from "../tools/cloud";
import type { Doc } from "../tools/video/bridge";
import { deps } from "../tools/video/store";
import { Button, IconButton } from "../ui/Button";
import { confirm, prompt } from "../ui/dialogs";
import { toast } from "../ui/toast";
import {
  type Align,
  align,
  type ArrowHead,
  bounds,
  boxOf,
  type Diagram,
  distribute,
  emptyDiagram,
  fromDrawio,
  History,
  inside,
  intersects,
  type Link,
  type LinkStyle,
  linkSvg,
  makeLink,
  makeShape,
  markerDefs,
  newId,
  type Page,
  pageSvg,
  parseDiagram,
  ports,
  type Pt,
  route,
  type Shape,
  type ShapeType,
  SHAPE_TYPES,
  shapePath,
  shapeSvg,
  snap,
} from "./model";
import "./diagram.css";

const DRAFT = "diagrammen.concept";
const GRID = 10;
const MAX_BYTES = 20 * 1024 * 1024;

type Drag =
  | { kind: "move"; start: Pt; orig: Map<string, Pt>; moved: boolean }
  | { kind: "resize"; id: string; handle: string; start: Pt; orig: Shape }
  | { kind: "connect"; from: string; at: Pt }
  | { kind: "end"; link: string; which: "from" | "to"; at: Pt }
  | { kind: "band"; start: Pt; at: Pt }
  | { kind: "pan"; start: Pt; orig: Pt };

/** Een pagina zonder naam (een ouder bestand, draw.io) krijgt deze naam in de taal van de app. */
const pageName = (n: number): string => t("diagram.page", { n });

function loadDraft(): Diagram {
  try {
    const raw = localStorage.getItem(DRAFT);
    return raw ? parseDiagram(raw, pageName) : emptyDiagram(t("diagram.page", { n: 1 }));
  } catch {
    return emptyDiagram(t("diagram.page", { n: 1 }));
  }
}

async function svgToPng(svg: string, scale: number): Promise<Blob> {
  const w = Number(/width="([\d.]+)"/.exec(svg)?.[1] ?? 800);
  const h = Number(/height="([\d.]+)"/.exec(svg)?.[1] ?? 600);
  const url = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
  try {
    const img = new Image();
    await new Promise<void>((resolve, reject) => {
      img.onload = () => resolve();
      img.onerror = () => reject(new Error("svg"));
      img.src = url;
    });
    const c = document.createElement("canvas");
    c.width = Math.min(16000, Math.round(w * scale));
    c.height = Math.min(16000, Math.round(h * scale));
    const ctx = c.getContext("2d");
    if (!ctx) throw new Error("canvas");
    ctx.drawImage(img, 0, 0, c.width, c.height);
    return await new Promise<Blob>((resolve, reject) => c.toBlob((b) => (b ? resolve(b) : reject(new Error("png"))), "image/png"));
  } finally {
    URL.revokeObjectURL(url);
  }
}

export function DiagramEditor(): JSX.Element {
  const { query } = useLocation();
  const openId = (query.get("ids") ?? "").split(",")[0] || null;
  const [diagram, setDiagram] = useState<Diagram>(loadDraft);
  const [pageIx, setPageIx] = useState(0);
  const [sel, setSel] = useState<ReadonlySet<string>>(new Set());
  const [view, setView] = useState({ x: 40, y: 40, zoom: 1 });
  const [grid, setGrid] = useState(true);
  const [tool, setTool] = useState<"select" | "connect">("select");
  const [drag, setDrag] = useState<Drag | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [folder, setFolder] = useState<string | null>(null);
  const [picking, setPicking] = useState<"open" | "save" | null>(null);
  const [dirty, setDirty] = useState(false);
  const history = useRef(new History());
  const svgRef = useRef<SVGSVGElement>(null);
  const clipboard = useRef<Shape[]>([]);
  const space = useRef(false);
  const pcInput = useRef<HTMLInputElement>(null);

  const page: Page = diagram.pages[Math.min(pageIx, diagram.pages.length - 1)];
  const shapeMap = useMemo(() => new Map(page.shapes.map((s) => [s.id, s])), [page.shapes]);
  const selShapes = page.shapes.filter((s) => sel.has(s.id));
  const selLinks = page.links.filter((l) => sel.has(l.id));

  // Concept bewaren in de browser (een herlaad verliest niets)
  useEffect(() => {
    const timer = window.setTimeout(() => localStorage.setItem(DRAFT, JSON.stringify(diagram)), 400);
    return () => window.clearTimeout(timer);
  }, [diagram]);

  /** Een wijziging: eerst de oude stand in de geschiedenis. */
  const change = useCallback(
    (fn: (p: Page) => Page, record = true) => {
      setDiagram((d) => {
        if (record) history.current.push(d);
        const pages = d.pages.map((p, i) => (i === Math.min(pageIx, d.pages.length - 1) ? fn(p) : p));
        return { ...d, pages };
      });
      setDirty(true);
    },
    [pageIx],
  );

  const toWorld = useCallback(
    (clientX: number, clientY: number): Pt => {
      const rect = svgRef.current?.getBoundingClientRect();
      return { x: (clientX - (rect?.left ?? 0) - view.x) / view.zoom, y: (clientY - (rect?.top ?? 0) - view.y) / view.zoom };
    },
    [view],
  );

  // --- openen en opslaan -------------------------------------------------------------------

  const openText = useCallback(async (name: string, text: string): Promise<boolean> => {
    try {
      const d = /\.diagram$/i.test(name) || text.trimStart().startsWith("{") ? parseDiagram(text, pageName) : await fromDrawio(text, pageName);
      history.current.push(diagram);
      setDiagram(d);
      setPageIx(0);
      setSel(new Set());
      setDirty(false);
      fit(d.pages[0]);
      return true;
    } catch {
      toast(t("diagram.cantOpen", { name }), { kind: "error" });
      return false;
    }
  }, [diagram]);

  async function openNode(node: FileNode): Promise<void> {
    try {
      if (node.size > MAX_BYTES) throw new Error(t("diagram.tooBig"));
      const file = await fetchFile(node);
      if (await openText(node.name, await file.text())) {
        setFolder(node.parent_id ?? null);
        setDoc(/\.diagram$/i.test(node.name) ? { id: node.id, name: node.name, etag: node.etag } : null);
      }
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  // Openen vanuit Bestanden (rechtsklik → Bewerken in Diagrammen): ?ids=<id>
  useEffect(() => {
    if (!openId) return;
    api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(openId)}`).then(
      (n) => void openNode(n),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, [openId]);

  async function openFromPc(file: File | undefined): Promise<void> {
    if (!file) return;
    if (file.size > MAX_BYTES) {
      toast(t("diagram.tooBig"), { kind: "error" });
      return;
    }
    if (await openText(file.name, await file.text())) setDoc(null);
  }

  function blob(): Blob {
    return new Blob([JSON.stringify(diagram, null, 1)], { type: "application/json" });
  }

  async function save(): Promise<void> {
    if (!doc) {
      setPicking("save");
      return;
    }
    try {
      const etag = await deps.overwrite(doc, blob());
      setDoc({ ...doc, etag });
      setDirty(false);
      toast(t("diagram.saved", { name: doc.name }));
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function saveInFolder(folderId: string): Promise<void> {
    setPicking(null);
    const name = await prompt({ title: t("diagram.saveAs"), label: t("diagram.fileName"), initial: doc?.name ?? `${page.name || "diagram"}.diagram`, confirm: t("diagram.save"), selectBaseName: true });
    if (!name?.trim()) return;
    const fileName = /\.diagram$/i.test(name) ? name.trim() : `${name.trim()}.diagram`;
    try {
      const made = await deps.create(folderId, fileName, blob());
      setDoc(made);
      setFolder(folderId);
      setDirty(false);
      toast(t("diagram.saved", { name: made.name }));
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function exportAs(kind: "svg" | "png"): Promise<void> {
    if (!page.shapes.length && !page.links.length) return;
    const svg = pageSvg(page);
    const stem = (doc?.name ?? page.name ?? "diagram").replace(/\.diagram$/i, "");
    try {
      if (kind === "svg") askSave(new Blob([svg], { type: "image/svg+xml" }), `${stem}.svg`);
      else askSave(await svgToPng(svg, 3), `${stem}.png`);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function newDiagram(): Promise<void> {
    if (dirty && !(await confirm({ title: t("diagram.discard"), confirm: t("diagram.new"), danger: true }))) return;
    history.current.push(diagram);
    setDiagram(emptyDiagram(t("diagram.page", { n: 1 })));
    setPageIx(0);
    setSel(new Set());
    setDoc(null);
    setDirty(false);
  }

  // --- bewerken ----------------------------------------------------------------------------

  function addShape(type: ShapeType, at?: Pt): void {
    const rect = svgRef.current?.getBoundingClientRect();
    const p = at ?? toWorld((rect?.left ?? 0) + (rect?.width ?? 600) / 2, (rect?.top ?? 0) + (rect?.height ?? 400) / 2);
    const s = makeShape(type, grid ? snap(p.x, GRID) : p.x, grid ? snap(p.y, GRID) : p.y, type === "text" ? t("diagram.textDefault") : "");
    change((pg) => ({ ...pg, shapes: type === "container" ? [s, ...pg.shapes] : [...pg.shapes, s] }));
    setSel(new Set([s.id]));
  }

  function removeSelected(): void {
    if (!sel.size) return;
    change((pg) => ({
      ...pg,
      shapes: pg.shapes.filter((s) => !sel.has(s.id)),
      links: pg.links.filter((l) => !sel.has(l.id) && !(l.from.shape && sel.has(l.from.shape)) && !(l.to.shape && sel.has(l.to.shape))),
    }));
    setSel(new Set());
  }

  function patchShapes(body: Partial<Shape>): void {
    change((pg) => ({ ...pg, shapes: pg.shapes.map((s) => (sel.has(s.id) ? { ...s, ...body } : s)) }));
  }

  function patchLinks(body: Partial<Link>): void {
    change((pg) => ({ ...pg, links: pg.links.map((l) => (sel.has(l.id) ? { ...l, ...body } : l)) }));
  }

  function order(front: boolean): void {
    change((pg) => {
      const picked = pg.shapes.filter((s) => sel.has(s.id));
      const rest = pg.shapes.filter((s) => !sel.has(s.id));
      return { ...pg, shapes: front ? [...rest, ...picked] : [...picked, ...rest] };
    });
  }

  function doAlign(how: Align): void {
    const moved = new Map(align(selShapes, how).map((s) => [s.id, s]));
    change((pg) => ({ ...pg, shapes: pg.shapes.map((s) => moved.get(s.id) ?? s) }));
  }

  function doDistribute(axis: "h" | "v"): void {
    const moved = new Map(distribute(selShapes, axis).map((s) => [s.id, s]));
    change((pg) => ({ ...pg, shapes: pg.shapes.map((s) => moved.get(s.id) ?? s) }));
  }

  function copy(): void {
    clipboard.current = selShapes.map((s) => ({ ...s }));
  }

  function paste(offset = 20): void {
    if (!clipboard.current.length) return;
    const fresh = clipboard.current.map((s) => ({ ...s, id: newId("s"), x: s.x + offset, y: s.y + offset }));
    clipboard.current = fresh;
    change((pg) => ({ ...pg, shapes: [...pg.shapes, ...fresh] }));
    setSel(new Set(fresh.map((s) => s.id)));
  }

  function undo(): void {
    const d = history.current.undo(diagram);
    if (d) {
      setDiagram(d);
      setPageIx((i) => Math.min(i, d.pages.length - 1));
      setDirty(true);
    }
  }

  function redo(): void {
    const d = history.current.redo(diagram);
    if (d) {
      setDiagram(d);
      setDirty(true);
    }
  }

  function fit(p: Page = page): void {
    const rect = svgRef.current?.getBoundingClientRect();
    const b = bounds(p.shapes);
    if (!rect || !b) {
      setView({ x: 40, y: 40, zoom: 1 });
      return;
    }
    const zoom = Math.max(0.1, Math.min(2, Math.min((rect.width - 80) / (b.w || 1), (rect.height - 80) / (b.h || 1))));
    setView({ zoom, x: (rect.width - b.w * zoom) / 2 - b.x * zoom, y: (rect.height - b.h * zoom) / 2 - b.y * zoom });
  }

  function zoomBy(f: number, around?: Pt): void {
    const rect = svgRef.current?.getBoundingClientRect();
    const cx = around?.x ?? (rect?.width ?? 0) / 2;
    const cy = around?.y ?? (rect?.height ?? 0) / 2;
    setView((v) => {
      const zoom = Math.max(0.1, Math.min(4, v.zoom * f));
      return { zoom, x: cx - ((cx - v.x) * zoom) / v.zoom, y: cy - ((cy - v.y) * zoom) / v.zoom };
    });
  }

  // Toetsen (niet tijdens typen in een veld)
  useEffect(() => {
    function key(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null;
      if (target && (target.closest("input, textarea, select, [contenteditable]") || editing)) return;
      const mod = e.ctrlKey || e.metaKey;
      if (e.key === " ") space.current = true;
      if ((e.key === "Delete" || e.key === "Backspace") && sel.size) {
        e.preventDefault();
        removeSelected();
      } else if (mod && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) redo();
        else undo();
      } else if (mod && e.key.toLowerCase() === "y") {
        e.preventDefault();
        redo();
      } else if (mod && e.key.toLowerCase() === "c") {
        copy();
      } else if (mod && e.key.toLowerCase() === "v") {
        e.preventDefault();
        paste();
      } else if (mod && e.key.toLowerCase() === "d") {
        e.preventDefault();
        copy();
        paste();
      } else if (mod && e.key.toLowerCase() === "a") {
        e.preventDefault();
        setSel(new Set([...page.shapes.map((s) => s.id), ...page.links.map((l) => l.id)]));
      } else if (mod && e.key.toLowerCase() === "s") {
        e.preventDefault();
        void save();
      } else if (e.key === "Escape") {
        setSel(new Set());
        setTool("select");
      } else if (e.key.startsWith("Arrow") && selShapes.length) {
        e.preventDefault();
        const step = e.shiftKey ? 10 : 1;
        const dx = e.key === "ArrowLeft" ? -step : e.key === "ArrowRight" ? step : 0;
        const dy = e.key === "ArrowUp" ? -step : e.key === "ArrowDown" ? step : 0;
        change((pg) => ({ ...pg, shapes: pg.shapes.map((s) => (sel.has(s.id) ? { ...s, x: s.x + dx, y: s.y + dy } : s)) }));
      } else if (e.key === "Enter" && selShapes.length === 1) {
        e.preventDefault();
        setEditing(selShapes[0].id);
      }
    }
    function up(e: KeyboardEvent) {
      if (e.key === " ") space.current = false;
    }
    window.addEventListener("keydown", key);
    window.addEventListener("keyup", up);
    return () => {
      window.removeEventListener("keydown", key);
      window.removeEventListener("keyup", up);
    };
  });

  // Waarschuwen bij weggaan met wijzigingen die niet in Bestanden staan
  useEffect(() => {
    if (!dirty || !doc) return;
    const f = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", f);
    return () => window.removeEventListener("beforeunload", f);
  }, [dirty, doc]);

  // --- muis en pen -------------------------------------------------------------------------

  function shapeAt(p: Pt, except?: string): Shape | undefined {
    for (let i = page.shapes.length - 1; i >= 0; i--) {
      const s = page.shapes[i];
      if (s.id !== except && inside(p, s, 4)) return s;
    }
    return undefined;
  }

  function onDown(e: ReactPointerEvent<SVGSVGElement>): void {
    if (editing) setEditing(null);
    const el = e.target as Element;
    const p = toWorld(e.clientX, e.clientY);
    (e.currentTarget as Element).setPointerCapture(e.pointerId);
    if (e.button === 1 || space.current) {
      setDrag({ kind: "pan", start: { x: e.clientX, y: e.clientY }, orig: { x: view.x, y: view.y } });
      return;
    }
    const port = el.closest("[data-port]")?.getAttribute("data-port");
    const handle = el.closest("[data-handle]")?.getAttribute("data-handle");
    const end = el.closest("[data-end]")?.getAttribute("data-end");
    const linkId = el.closest("[data-link]")?.getAttribute("data-link");
    const shapeId = el.closest("[data-shape]")?.getAttribute("data-shape");
    if (port) {
      setDrag({ kind: "connect", from: port, at: p });
      return;
    }
    if (handle && selShapes.length === 1) {
      history.current.push(diagram);
      setDrag({ kind: "resize", id: selShapes[0].id, handle, start: p, orig: { ...selShapes[0] } });
      return;
    }
    if (end && selLinks.length === 1) {
      history.current.push(diagram);
      setDrag({ kind: "end", link: selLinks[0].id, which: end as "from" | "to", at: p });
      return;
    }
    if (shapeId && tool === "connect") {
      setDrag({ kind: "connect", from: shapeId, at: p });
      return;
    }
    if (shapeId || linkId) {
      const id = (shapeId ?? linkId) as string;
      let next: ReadonlySet<string> = sel;
      if (e.shiftKey || e.ctrlKey || e.metaKey) {
        const toggled = new Set(sel);
        if (toggled.has(id)) toggled.delete(id);
        else toggled.add(id);
        next = toggled;
      } else if (!sel.has(id)) {
        next = new Set([id]);
      }
      setSel(next);
      if (shapeId) {
        // Een container neemt wat erin ligt mee
        const moving = new Set(page.shapes.filter((s) => next.has(s.id)).map((s) => s.id));
        for (const c of page.shapes.filter((s) => moving.has(s.id) && s.type === "container")) {
          for (const s of page.shapes) if (s.type !== "container" && inside({ x: s.x + s.w / 2, y: s.y + s.h / 2 }, c)) moving.add(s.id);
        }
        const orig = new Map(page.shapes.filter((s) => moving.has(s.id)).map((s) => [s.id, { x: s.x, y: s.y }]));
        history.current.push(diagram);
        setDrag({ kind: "move", start: p, orig, moved: false });
      }
      return;
    }
    if (!e.shiftKey) setSel(new Set());
    setDrag({ kind: "band", start: p, at: p });
  }

  function onMove(e: ReactPointerEvent<SVGSVGElement>): void {
    const p = toWorld(e.clientX, e.clientY);
    if (!drag) {
      const s = shapeAt(p);
      setHover(s?.id ?? null);
      return;
    }
    switch (drag.kind) {
      case "pan":
        setView((v) => ({ ...v, x: drag.orig.x + e.clientX - drag.start.x, y: drag.orig.y + e.clientY - drag.start.y }));
        break;
      case "move": {
        let dx = p.x - drag.start.x;
        let dy = p.y - drag.start.y;
        if (grid) {
          const first = drag.orig.values().next().value as Pt;
          dx = snap(first.x + dx, GRID) - first.x;
          dy = snap(first.y + dy, GRID) - first.y;
        }
        change((pg) => ({ ...pg, shapes: pg.shapes.map((s) => (drag.orig.has(s.id) ? { ...s, x: (drag.orig.get(s.id) as Pt).x + dx, y: (drag.orig.get(s.id) as Pt).y + dy } : s)) }), false);
        if (!drag.moved) setDrag({ ...drag, moved: true });
        break;
      }
      case "resize": {
        const o = drag.orig;
        let { x, y, w, h } = o;
        const dx = p.x - drag.start.x;
        const dy = p.y - drag.start.y;
        if (drag.handle.includes("e")) w = o.w + dx;
        if (drag.handle.includes("s")) h = o.h + dy;
        if (drag.handle.includes("w")) {
          w = o.w - dx;
          x = o.x + dx;
        }
        if (drag.handle.includes("n")) {
          h = o.h - dy;
          y = o.y + dy;
        }
        if (e.shiftKey) {
          const ratio = o.w / o.h;
          if (Math.abs(w / h - ratio) > 0.01) h = w / ratio;
        }
        if (grid) {
          x = snap(x, GRID);
          y = snap(y, GRID);
          w = snap(w, GRID);
          h = snap(h, GRID);
        }
        w = Math.max(20, w);
        h = Math.max(20, h);
        change((pg) => ({ ...pg, shapes: pg.shapes.map((s) => (s.id === drag.id ? { ...s, x, y, w, h } : s)) }), false);
        break;
      }
      case "connect":
      case "end":
        setDrag({ ...drag, at: p });
        setHover(shapeAt(p)?.id ?? null);
        break;
      case "band":
        setDrag({ ...drag, at: p });
        break;
    }
  }

  function onUp(e: ReactPointerEvent<SVGSVGElement>): void {
    const d = drag;
    setDrag(null);
    if (!d) return;
    const p = toWorld(e.clientX, e.clientY);
    if (d.kind === "connect") {
      const target = shapeAt(p, d.from);
      const from = shapeMap.get(d.from);
      if (!from) return;
      // Losgelaten naast een vorm: een vrij eindpunt (ver genoeg van het begin)
      const to = target ? { shape: target.id, x: 0, y: 0 } : Math.hypot(p.x - (from.x + from.w / 2), p.y - (from.y + from.h / 2)) > from.w / 2 + 20 ? { x: p.x, y: p.y } : null;
      if (!to) return;
      const l = makeLink({ shape: from.id, x: 0, y: 0 }, to);
      change((pg) => ({ ...pg, links: [...pg.links, l] }));
      setSel(new Set([l.id]));
    } else if (d.kind === "end") {
      const target = shapeAt(p);
      change(
        (pg) => ({
          ...pg,
          links: pg.links.map((l) => (l.id === d.link ? { ...l, [d.which]: target ? { shape: target.id, x: 0, y: 0 } : { x: p.x, y: p.y } } : l)),
        }),
        false,
      );
    } else if (d.kind === "band") {
      const b = boxOf(d.start, d.at);
      if (b.w < 3 && b.h < 3) return;
      const picked = new Set(e.shiftKey ? sel : []);
      for (const s of page.shapes) if (intersects(s, b)) picked.add(s.id);
      for (const l of page.links) if (route(l, shapeMap).every((q) => inside(q, b))) picked.add(l.id);
      setSel(picked);
    } else if (d.kind === "move" && !d.moved) {
      // Alleen geklikt: geen stap in de geschiedenis nodig
      history.current.dropLast();
    }
  }

  // Wieltje: schuiven; met Ctrl (of knijpen op een touchpad) zoomen. Niet passief, anders
  // zoomt de browser de hele pagina mee.
  useEffect(() => {
    const el = svgRef.current;
    if (!el) return;
    function wheel(e: WheelEvent) {
      e.preventDefault();
      const rect = el?.getBoundingClientRect();
      if (e.ctrlKey || e.metaKey) {
        zoomBy(e.deltaY < 0 ? 1.1 : 1 / 1.1, { x: e.clientX - (rect?.left ?? 0), y: e.clientY - (rect?.top ?? 0) });
      } else {
        setView((v) => ({ ...v, x: v.x - e.deltaX, y: v.y - e.deltaY }));
      }
    }
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  });

  function onDrop(e: ReactDragEvent<SVGSVGElement>): void {
    const type = e.dataTransfer.getData("application/x-diagram-shape") as ShapeType;
    if (!SHAPE_TYPES.includes(type)) return;
    e.preventDefault();
    addShape(type, toWorld(e.clientX, e.clientY));
  }

  // --- tekst bewerken ----------------------------------------------------------------------

  const editShape = editing ? shapeMap.get(editing) : undefined;
  const editLink = editing ? page.links.find((l) => l.id === editing) : undefined;

  function setText(text: string): void {
    if (editShape) change((pg) => ({ ...pg, shapes: pg.shapes.map((s) => (s.id === editShape.id ? { ...s, text } : s)) }), false);
    if (editLink) change((pg) => ({ ...pg, links: pg.links.map((l) => (l.id === editLink.id ? { ...l, text } : l)) }), false);
  }

  function startEdit(e: ReactMouseEvent<SVGSVGElement>): void {
    // Het doel van een dubbelklik is het tekenvlak (pointer capture): zoek zelf wat eronder ligt
    const p = toWorld(e.clientX, e.clientY);
    const linkHit = page.links.find((l) => sel.has(l.id));
    const id = shapeAt(p)?.id ?? (linkHit && selLinks.length === 1 ? linkHit.id : undefined);
    if (id) {
      history.current.push(diagram);
      setEditing(id);
      return;
    }
    // Dubbelklik op leeg: een tekstvak
    addShape("text", p);
  }

  // --- pagina's ----------------------------------------------------------------------------

  function addPage(): void {
    history.current.push(diagram);
    setDiagram((d) => ({ ...d, pages: [...d.pages, { name: t("diagram.page", { n: d.pages.length + 1 }), shapes: [], links: [] }] }));
    setPageIx(diagram.pages.length);
    setSel(new Set());
    setDirty(true);
  }

  async function renamePage(i: number): Promise<void> {
    const name = await prompt({ title: t("diagram.renamePage"), label: t("diagram.pageName"), initial: diagram.pages[i].name, confirm: t("diagram.save") });
    if (!name?.trim()) return;
    history.current.push(diagram);
    setDiagram((d) => ({ ...d, pages: d.pages.map((p, j) => (j === i ? { ...p, name: name.trim() } : p)) }));
    setDirty(true);
  }

  async function removePage(i: number): Promise<void> {
    if (diagram.pages.length < 2 || !(await confirm({ title: t("diagram.removePageQ", { name: diagram.pages[i].name }), confirm: t("diagram.delete"), danger: true }))) return;
    history.current.push(diagram);
    setDiagram((d) => ({ ...d, pages: d.pages.filter((_, j) => j !== i) }));
    setPageIx(0);
    setSel(new Set());
    setDirty(true);
  }

  // --- tekenen -----------------------------------------------------------------------------

  const containers = page.shapes.filter((s) => s.type === "container");
  const others = page.shapes.filter((s) => s.type !== "container");
  const one = selShapes.length === 1 ? selShapes[0] : null;
  const oneLink = selLinks.length === 1 && !selShapes.length ? selLinks[0] : null;
  const preview: Pt[] | null =
    drag?.kind === "connect"
      ? (() => {
          const from = shapeMap.get(drag.from);
          const target = hover && hover !== drag.from ? shapeMap.get(hover) : undefined;
          if (!from) return null;
          const l = makeLink({ shape: from.id, x: 0, y: 0 }, target ? { shape: target.id, x: 0, y: 0 } : { x: drag.at.x, y: drag.at.y });
          return route(l, shapeMap);
        })()
      : null;
  const band = drag?.kind === "band" ? boxOf(drag.start, drag.at) : null;
  const portShape = tool === "select" && !drag && hover && !sel.has(hover) ? shapeMap.get(hover) : drag?.kind === "connect" || drag?.kind === "end" ? undefined : one;

  return (
    <div className="dg">
      <div className="dg-bar" role="toolbar" aria-label={t("diagram.toolbar")}>
        <Button onClick={() => void newDiagram()}>{t("diagram.new")}</Button>
        <Button icon="folder" onClick={() => setPicking("open")}>
          {t("diagram.open")}
        </Button>
        <Button onClick={() => pcInput.current?.click()}>{t("diagram.openPc")}</Button>
        <input ref={pcInput} type="file" accept=".diagram,.drawio,.xml,application/json" hidden aria-label={t("diagram.openPc")} onChange={(e) => void openFromPc(e.target.files?.[0])} />
        <Button variant="primary" onClick={() => void save()}>
          {dirty ? t("diagram.saveDirty") : t("diagram.save")}
        </Button>
        <Button onClick={() => setPicking("save")}>{t("diagram.saveAs")}…</Button>
        <span className="dg-sep" />
        <Button onClick={() => void exportAs("png")}>{t("diagram.png")}</Button>
        <Button onClick={() => void exportAs("svg")}>{t("diagram.svg")}</Button>
        <span className="dg-sep" />
        <IconButton icon="restore" label={t("diagram.undo")} disabled={!history.current.canUndo} onClick={undo} />
        <IconButton icon="rotate" label={t("diagram.redo")} disabled={!history.current.canRedo} onClick={redo} />
        <span className="dg-sep" />
        <IconButton icon="zoom-out" label={t("diagram.zoomOut")} onClick={() => zoomBy(1 / 1.2)} />
        <button type="button" className="btn dg-zoom" onClick={() => fit()} title={t("diagram.fit")}>
          {Math.round(view.zoom * 100)}%
        </button>
        <IconButton icon="zoom-in" label={t("diagram.zoomIn")} onClick={() => zoomBy(1.2)} />
        <label className="dg-check">
          <input type="checkbox" checked={grid} onChange={(e) => setGrid(e.target.checked)} />
          {t("diagram.grid")}
        </label>
        <button type="button" className={tool === "connect" ? "btn primary" : "btn"} aria-pressed={tool === "connect"} onClick={() => setTool(tool === "connect" ? "select" : "connect")}>
          {t("diagram.connectTool")}
        </button>
        {doc && <span className="muted dg-doc">{doc.name}</span>}
      </div>
      <div className="dg-main">
        <aside className="dg-palette" aria-label={t("diagram.shapes")}>
          {SHAPE_TYPES.map((type) => {
            const sample = makeShape(type, 22, 16);
            const k = Math.min(36 / sample.w, 26 / sample.h);
            const scaled = { ...sample, x: 0, y: 0, w: sample.w * k, h: sample.h * k, text: "" };
            return (
              <button
                key={type}
                type="button"
                className="dg-tool"
                draggable
                onDragStart={(e) => e.dataTransfer.setData("application/x-diagram-shape", type)}
                onClick={() => addShape(type)}
                title={t(`diagram.shape.${type}`)}
                aria-label={t(`diagram.shape.${type}`)}
              >
                <svg width="44" height="34" viewBox={`-4 -4 ${scaled.w + 8} ${scaled.h + 8}`} aria-hidden="true">
                  <path d={shapePath(scaled)} fill={type === "actor" || type === "text" ? "none" : "#fff"} stroke="currentColor" strokeWidth="1.5" />
                  {type === "text" && (
                    <text x={scaled.w / 2} y={scaled.h / 2} fontSize="14" textAnchor="middle" dominantBaseline="central" fill="currentColor">
                      {t("diagram.textSample")}
                    </text>
                  )}
                </svg>
                <span>{t(`diagram.shape.${type}`)}</span>
              </button>
            );
          })}
        </aside>
        <div className="dg-canvas">
          <svg
            ref={svgRef}
            className={`dg-svg${tool === "connect" ? " dg-connecting" : ""}`}
            onPointerDown={onDown}
            onPointerMove={onMove}
            onPointerUp={onUp}
            onDoubleClick={startEdit}
            onDragOver={(e) => e.preventDefault()}
            onDrop={onDrop}
            role="application"
            aria-label={t("diagram.canvas")}
          >
            <defs>
              <pattern id="dg-grid" width={GRID * view.zoom} height={GRID * view.zoom} patternUnits="userSpaceOnUse" x={view.x} y={view.y}>
                <circle cx="1" cy="1" r="0.8" fill="#94a3b8" opacity="0.5" />
              </pattern>
              <g dangerouslySetInnerHTML={{ __html: markerDefs(page.links) }} />
            </defs>
            {grid && view.zoom > 0.4 && <rect width="100%" height="100%" fill="url(#dg-grid)" />}
            <g transform={`translate(${view.x} ${view.y}) scale(${view.zoom})`} fontFamily="system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif">
              {containers.map((s) => (
                <g key={s.id} data-shape={s.id} className="dg-shape" dangerouslySetInnerHTML={{ __html: shapeSvg(editing === s.id ? { ...s, text: "" } : s) }} />
              ))}
              {page.links.map((l) => {
                const pts = route(l, shapeMap);
                return (
                  <g key={l.id} data-link={l.id} className={sel.has(l.id) ? "dg-link dg-selected" : "dg-link"}>
                    <path d={pts.map((q, i) => `${i ? "L" : "M"}${q.x} ${q.y}`).join("")} className="dg-hit" />
                    <g dangerouslySetInnerHTML={{ __html: linkSvg(editing === l.id ? { ...l, text: "" } : l, shapeMap) }} />
                  </g>
                );
              })}
              {others.map((s) => (
                <g key={s.id} data-shape={s.id} className="dg-shape" dangerouslySetInnerHTML={{ __html: shapeSvg(editing === s.id ? { ...s, text: "" } : s) }} />
              ))}
              {/* Selectie */}
              {selShapes.map((s) => (
                <rect key={`sel-${s.id}`} className="dg-sel" x={s.x - 3} y={s.y - 3} width={s.w + 6} height={s.h + 6} />
              ))}
              {one &&
                ["nw", "n", "ne", "e", "se", "s", "sw", "w"].map((h) => {
                  const hx = h.includes("w") ? one.x : h.includes("e") ? one.x + one.w : one.x + one.w / 2;
                  const hy = h.includes("n") ? one.y : h.includes("s") ? one.y + one.h : one.y + one.h / 2;
                  const size = 8 / view.zoom;
                  return <rect key={h} data-handle={h} className={`dg-handle dg-h-${h}`} x={hx - size / 2} y={hy - size / 2} width={size} height={size} />;
                })}
              {oneLink &&
                (() => {
                  const pts = route(oneLink, shapeMap);
                  const a = pts[0];
                  const b = pts[pts.length - 1];
                  const rr = 6 / view.zoom;
                  return (
                    <>
                      <circle data-end="from" className="dg-end" cx={a.x} cy={a.y} r={rr} />
                      <circle data-end="to" className="dg-end" cx={b.x} cy={b.y} r={rr} />
                    </>
                  );
                })()}
              {portShape &&
                Object.entries(ports(portShape)).map(([side, q]) => <circle key={side} data-port={portShape.id} className="dg-port" cx={q.x} cy={q.y} r={6 / view.zoom} />)}
              {preview && <path className="dg-preview" d={preview.map((q, i) => `${i ? "L" : "M"}${q.x} ${q.y}`).join("")} />}
              {(drag?.kind === "connect" || drag?.kind === "end") && hover && shapeMap.get(hover) && (
                <rect className="dg-target" x={(shapeMap.get(hover) as Shape).x - 4} y={(shapeMap.get(hover) as Shape).y - 4} width={(shapeMap.get(hover) as Shape).w + 8} height={(shapeMap.get(hover) as Shape).h + 8} />
              )}
              {band && <rect className="dg-band" x={band.x} y={band.y} width={band.w} height={band.h} />}
            </g>
          </svg>
          {(editShape || editLink) && (
            <TextOverlay
              key={editing}
              shape={editShape}
              link={editLink}
              shapes={shapeMap}
              view={view}
              onChange={setText}
              onDone={() => {
                setEditing(null);
                setDirty(true);
              }}
            />
          )}
          {!page.shapes.length && !page.links.length && <p className="dg-empty muted">{t("diagram.emptyHint")}</p>}
        </div>
        <aside className="dg-props" aria-label={t("diagram.props")}>
          {selShapes.length > 0 && (
            <ShapeProps shapes={selShapes} patch={patchShapes} order={order} doAlign={doAlign} doDistribute={doDistribute} remove={removeSelected} />
          )}
          {oneLink && <LinkProps link={oneLink} patch={patchLinks} remove={removeSelected} />}
          {selLinks.length > 1 && !selShapes.length && <LinkProps link={selLinks[0]} patch={patchLinks} remove={removeSelected} />}
          {!sel.size && <p className="muted">{t("diagram.help")}</p>}
        </aside>
      </div>
      <div className="dg-pages" role="tablist" aria-label={t("diagram.pages")}>
        {diagram.pages.map((p, i) => (
          <button
            key={`${i}-${p.name}`}
            type="button"
            role="tab"
            aria-selected={i === pageIx}
            className={i === pageIx ? "btn primary" : "btn"}
            onClick={() => {
              setPageIx(i);
              setSel(new Set());
            }}
            onDoubleClick={() => void renamePage(i)}
            onContextMenu={(e) => {
              e.preventDefault();
              void removePage(i);
            }}
          >
            {p.name}
          </button>
        ))}
        <Button onClick={addPage}>+ {t("diagram.addPage")}</Button>
        <span className="muted dg-pagehint">{t("diagram.pageHint")}</span>
      </div>
      {picking && (
        <FolderPicker
          title={picking === "open" ? t("diagram.openTitle") : t("diagram.saveWhere")}
          action={picking === "open" ? t("diagram.open") : t("diagram.saveHere")}
          startId={folder}
          onPick={(id) => (picking === "save" ? void saveInFolder(id) : setPicking(null))}
          onPickFile={
            picking === "open"
              ? (n) => {
                  setPicking(null);
                  void openNode(n);
                }
              : undefined
          }
          onClose={() => setPicking(null)}
        />
      )}
      <SaveHost />
    </div>
  );
}

function TextOverlay({
  shape,
  link,
  shapes,
  view,
  onChange,
  onDone,
}: {
  shape?: Shape;
  link?: Link;
  shapes: ReadonlyMap<string, Shape>;
  view: { x: number; y: number; zoom: number };
  onChange(text: string): void;
  onDone(): void;
}): JSX.Element {
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    ref.current?.focus();
    ref.current?.select();
  }, []);
  let box = { x: 0, y: 0, w: 160, h: 40 };
  if (shape) box = { x: shape.x, y: shape.type === "actor" ? shape.y + shape.h : shape.y, w: Math.max(shape.w, 80), h: shape.type === "actor" ? 40 : Math.max(shape.h, 32) };
  if (link) {
    const pts = route(link, shapes);
    const a = pts[0];
    const b = pts[pts.length - 1];
    box = { x: (a.x + b.x) / 2 - 80, y: (a.y + b.y) / 2 - 16, w: 160, h: 32 };
  }
  return (
    <textarea
      ref={ref}
      className="dg-text"
      aria-label={t(link ? "diagram.linkText" : "diagram.text")}
      style={{
        left: view.x + box.x * view.zoom,
        top: view.y + box.y * view.zoom,
        width: box.w * view.zoom,
        height: box.h * view.zoom,
        fontSize: (shape?.fontSize ?? 12) * view.zoom,
        textAlign: shape?.align ?? "center",
      }}
      defaultValue={shape?.text ?? link?.text ?? ""}
      onChange={(e) => onChange(e.target.value)}
      onBlur={onDone}
      onKeyDown={(e) => {
        if (e.key === "Escape" || (e.key === "Enter" && (e.ctrlKey || e.metaKey))) {
          e.preventDefault();
          onDone();
        }
      }}
    />
  );
}

const SWATCHES = ["#ffffff", "#f1f5f9", "#dbeafe", "#dcfce7", "#fef9c3", "#ffedd5", "#fee2e2", "#f3e8ff", "#1e293b", "#2563eb", "#16a34a", "#ca8a04", "#ea580c", "#dc2626", "#9333ea", "none"];

function Swatches({ label, value, onPick }: { label: string; value: string; onPick(c: string): void }): JSX.Element {
  return (
    <fieldset className="dg-field">
      <legend>{label}</legend>
      <div className="dg-swatches">
        {SWATCHES.map((c) => (
          <button
            key={c}
            type="button"
            className={c === value ? "dg-swatch dg-on" : "dg-swatch"}
            style={{ background: c === "none" ? "repeating-conic-gradient(#ccc 0% 25%, #fff 0% 50%) 50% / 8px 8px" : c }}
            onClick={() => onPick(c)}
            aria-label={c === "none" ? t("diagram.noColor") : c}
            aria-pressed={c === value}
          />
        ))}
        <input type="color" value={/^#[0-9a-f]{6}$/i.test(value) ? value : "#000000"} onChange={(e) => onPick(e.target.value)} aria-label={t("diagram.otherColor")} />
      </div>
    </fieldset>
  );
}

function ShapeProps({
  shapes,
  patch,
  order,
  doAlign,
  doDistribute,
  remove,
}: {
  shapes: Shape[];
  patch(b: Partial<Shape>): void;
  order(front: boolean): void;
  doAlign(a: Align): void;
  doDistribute(a: "h" | "v"): void;
  remove(): void;
}): JSX.Element {
  const s = shapes[0];
  return (
    <div className="dg-propset">
      <h3>{shapes.length > 1 ? t("diagram.nShapes", { n: shapes.length }) : t(`diagram.shape.${s.type}`)}</h3>
      {shapes.length === 1 && (
        <label className="dg-field">
          <span>{t("diagram.shapeType")}</span>
          <select value={s.type} onChange={(e) => patch({ type: e.target.value as ShapeType })}>
            {SHAPE_TYPES.map((x) => (
              <option key={x} value={x}>
                {t(`diagram.shape.${x}`)}
              </option>
            ))}
          </select>
        </label>
      )}
      <Swatches label={t("diagram.fill")} value={s.fill} onPick={(c) => patch({ fill: c })} />
      <Swatches label={t("diagram.stroke")} value={s.stroke} onPick={(c) => patch({ stroke: c })} />
      <Swatches label={t("diagram.textColor")} value={s.textColor} onPick={(c) => patch({ textColor: c })} />
      <div className="dg-row">
        <label className="dg-field">
          <span>{t("diagram.fontSize")}</span>
          <input type="number" min={6} max={96} value={s.fontSize} onChange={(e) => patch({ fontSize: Math.max(6, Math.min(96, Number(e.target.value) || 14)) })} />
        </label>
        <label className="dg-field">
          <span>{t("diagram.lineWidth")}</span>
          <input type="number" min={0} max={12} step={0.5} value={s.strokeWidth} onChange={(e) => patch({ strokeWidth: Math.max(0, Math.min(12, Number(e.target.value) || 0)) })} />
        </label>
      </div>
      <div className="dg-row">
        <label className="dg-check">
          <input type="checkbox" checked={s.dash} onChange={(e) => patch({ dash: e.target.checked })} />
          {t("diagram.dashed")}
        </label>
        <label className="dg-check">
          <input type="checkbox" checked={!!s.bold} onChange={(e) => patch({ bold: e.target.checked })} />
          {t("diagram.bold")}
        </label>
      </div>
      <label className="dg-field">
        <span>{t("diagram.align")}</span>
        <select value={s.align ?? "center"} onChange={(e) => patch({ align: e.target.value as Shape["align"] })}>
          <option value="left">{t("diagram.alignLeft")}</option>
          <option value="center">{t("diagram.alignCenter")}</option>
          <option value="right">{t("diagram.alignRight")}</option>
        </select>
      </label>
      {shapes.length === 1 && (
        <div className="dg-row dg-geo">
          {(["x", "y", "w", "h"] as const).map((k) => (
            <label key={k} className="dg-field">
              <span>{k.toUpperCase()}</span>
              <input type="number" value={Math.round(s[k])} onChange={(e) => patch({ [k]: k === "w" || k === "h" ? Math.max(20, Number(e.target.value) || 20) : Number(e.target.value) || 0 })} />
            </label>
          ))}
        </div>
      )}
      {shapes.length > 1 && (
        <fieldset className="dg-field">
          <legend>{t("diagram.arrange")}</legend>
          <div className="dg-buttons">
            {(["left", "hcenter", "right", "top", "vcenter", "bottom"] as const).map((a) => (
              <button key={a} type="button" className="btn" onClick={() => doAlign(a)}>
                {t(`diagram.al.${a}`)}
              </button>
            ))}
            {shapes.length > 2 && (
              <>
                <button type="button" className="btn" onClick={() => doDistribute("h")}>
                  {t("diagram.distH")}
                </button>
                <button type="button" className="btn" onClick={() => doDistribute("v")}>
                  {t("diagram.distV")}
                </button>
              </>
            )}
          </div>
        </fieldset>
      )}
      <div className="dg-buttons">
        <button type="button" className="btn" onClick={() => order(true)}>
          {t("diagram.front")}
        </button>
        <button type="button" className="btn" onClick={() => order(false)}>
          {t("diagram.back")}
        </button>
        <button type="button" className="btn danger" onClick={remove}>
          {t("diagram.delete")}
        </button>
      </div>
    </div>
  );
}

function LinkProps({ link, patch, remove }: { link: Link; patch(b: Partial<Link>): void; remove(): void }): JSX.Element {
  const heads: ArrowHead[] = ["none", "arrow", "open", "diamond", "circle"];
  const styles: LinkStyle[] = ["orthogonal", "straight", "curved"];
  return (
    <div className="dg-propset">
      <h3>{t("diagram.link")}</h3>
      <label className="dg-field">
        <span>{t("diagram.linkText")}</span>
        <input value={link.text} onChange={(e) => patch({ text: e.target.value })} />
      </label>
      <label className="dg-field">
        <span>{t("diagram.linkStyle")}</span>
        <select value={link.style} onChange={(e) => patch({ style: e.target.value as LinkStyle })}>
          {styles.map((x) => (
            <option key={x} value={x}>
              {t(`diagram.ls.${x}`)}
            </option>
          ))}
        </select>
      </label>
      <div className="dg-row">
        <label className="dg-field">
          <span>{t("diagram.startHead")}</span>
          <select value={link.start} onChange={(e) => patch({ start: e.target.value as ArrowHead })}>
            {heads.map((x) => (
              <option key={x} value={x}>
                {t(`diagram.head.${x}`)}
              </option>
            ))}
          </select>
        </label>
        <label className="dg-field">
          <span>{t("diagram.endHead")}</span>
          <select value={link.end} onChange={(e) => patch({ end: e.target.value as ArrowHead })}>
            {heads.map((x) => (
              <option key={x} value={x}>
                {t(`diagram.head.${x}`)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <Swatches label={t("diagram.stroke")} value={link.stroke} onPick={(c) => patch({ stroke: c === "none" ? "#334155" : c })} />
      <div className="dg-row">
        <label className="dg-field">
          <span>{t("diagram.lineWidth")}</span>
          <input type="number" min={0.5} max={12} step={0.5} value={link.strokeWidth} onChange={(e) => patch({ strokeWidth: Math.max(0.5, Math.min(12, Number(e.target.value) || 1)) })} />
        </label>
        <label className="dg-check">
          <input type="checkbox" checked={link.dash} onChange={(e) => patch({ dash: e.target.checked })} />
          {t("diagram.dashed")}
        </label>
      </div>
      <button type="button" className="btn danger" onClick={remove}>
        {t("diagram.delete")}
      </button>
    </div>
  );
}
