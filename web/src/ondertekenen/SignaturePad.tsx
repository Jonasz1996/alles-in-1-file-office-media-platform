// Een handtekening tekenen (muis, pen of vinger) of inladen (foto of scan) en bewaren als PNG in
// de map Handtekeningen. Het vlak bewaart lijnen, geen pixels (pad.ts): de PNG wordt op
// EXPORT_W pixels breed opnieuw getekend, scherp, met een doorzichtige achtergrond en 600 dpi.
import { type JSX, type PointerEvent, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { FileNode } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import {
  drawStroke,
  drawStrokes,
  EXPORT_DPI,
  exportPlan,
  inkBounds,
  PAD_H,
  PAD_W,
  type Point,
  rasterSize,
  type Stroke,
  whiteToAlpha,
  widthAt,
  withDpi,
} from "./pad";
import { saveSignature } from "./shared";

const COLORS = [
  ["black", "#111111"],
  ["blue", "#1a3d9c"],
] as const;
const WIDTHS = [
  ["thin", 3.2],
  ["medium", 5],
  ["thick", 7.5],
] as const;
/** Een foto groter dan dit (pixels, langste kant) maken we eerst kleiner */
const MAX_SOURCE = 4000;
/** Smaller dan dit wil de server niet (MIN_WIDTH in app/routers/ondertekenen.py) */
const MIN_WIDTH = 600;

function canvasBlob(c: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => c.toBlob((b) => (b ? resolve(b) : reject(new Error("png"))), "image/png"));
}

/** Een ingeladen afbeelding: wit weg, bijsnijden, op EXPORT_W pixels breed. */
async function fromImage(file: File): Promise<HTMLCanvasElement> {
  const bitmap = await createImageBitmap(file);
  const shrink = Math.min(1, MAX_SOURCE / Math.max(bitmap.width, bitmap.height));
  const w = Math.max(1, Math.round(bitmap.width * shrink));
  const h = Math.max(1, Math.round(bitmap.height * shrink));
  const work = document.createElement("canvas");
  work.width = w;
  work.height = h;
  const ctx = work.getContext("2d", { willReadFrequently: true });
  if (!ctx) throw new Error(t("ondertekenen.pad.unreadable"));
  ctx.drawImage(bitmap, 0, 0, w, h);
  bitmap.close();
  const data = ctx.getImageData(0, 0, w, h);
  const box = whiteToAlpha(data.data, w, h);
  if (!box) throw new Error(t("ondertekenen.pad.empty"));
  ctx.putImageData(data, 0, 0);
  const m = Math.round(Math.max(box.x1 - box.x0, box.y1 - box.y0) * 0.03);
  const x0 = Math.max(0, box.x0 - m);
  const y0 = Math.max(0, box.y0 - m);
  const cw = Math.min(w, box.x1 + m) - x0;
  const ch = Math.min(h, box.y1 + m) - y0;
  const size = rasterSize(cw, ch);
  if (size.width < MIN_WIDTH) throw new Error(t("ondertekenen.pad.tooNarrow"));
  const out = document.createElement("canvas");
  out.width = size.width;
  out.height = size.height;
  const o = out.getContext("2d");
  if (!o) throw new Error(t("ondertekenen.pad.unreadable"));
  o.imageSmoothingEnabled = true;
  o.imageSmoothingQuality = "high";
  o.drawImage(work, x0, y0, cw, ch, 0, 0, size.width, size.height);
  return out;
}

export function SignaturePad({ onSaved }: { onSaved(node: FileNode): void }): JSX.Element {
  const ref = useRef<HTMLCanvasElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const strokes = useRef<Stroke[]>([]);
  const current = useRef<{ stroke: Stroke; at: number } | null>(null);
  const [version, setVersion] = useState(0);
  const [raster, setRaster] = useState<HTMLCanvasElement | null>(null);
  // Voor redraw na een andere grootte (de ResizeObserver kent alleen de eerste render)
  const rasterRef = useRef<HTMLCanvasElement | null>(null);
  rasterRef.current = raster;
  const [color, setColor] = useState<string>(COLORS[0][1]);
  const [base, setBase] = useState<number>(WIDTHS[1][1]);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  /** Pixels per eenheid van het vlak op het scherm */
  const scale = () => {
    const c = ref.current;
    return c ? c.width / PAD_W : 1;
  };

  function redraw(): void {
    const c = ref.current;
    const ctx = c?.getContext("2d");
    if (!c || !ctx) return;
    ctx.clearRect(0, 0, c.width, c.height);
    const image = rasterRef.current;
    if (image) {
      const k = Math.min(c.width / image.width, c.height / image.height) * 0.92;
      const w = image.width * k;
      const h = image.height * k;
      ctx.drawImage(image, (c.width - w) / 2, (c.height - h) / 2, w, h);
    }
    drawStrokes(ctx, strokes.current, scale());
  }

  // De pixels van het canvas volgen zijn grootte op het scherm (en de pixelverhouding)
  useLayoutEffect(() => {
    const c = ref.current;
    if (!c) return;
    const fit = () => {
      const ratio = window.devicePixelRatio || 1;
      const w = Math.max(1, Math.round(c.clientWidth * ratio));
      const h = Math.max(1, Math.round((w * PAD_H) / PAD_W));
      if (c.width !== w || c.height !== h) {
        c.width = w;
        c.height = h;
        redraw();
      }
    };
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(c);
    return () => observer.disconnect();
  }, []);

  useEffect(redraw, [raster, version]);

  function point(e: { clientX: number; clientY: number }): [number, number] {
    const r = ref.current!.getBoundingClientRect();
    return [((e.clientX - r.left) * PAD_W) / Math.max(1, r.width), ((e.clientY - r.top) * PAD_H) / Math.max(1, r.height)];
  }

  function add(e: { clientX: number; clientY: number; pressure: number; pointerType: string; timeStamp: number }, force: boolean): void {
    const cur = current.current;
    if (!cur) return;
    const pts = cur.stroke.points;
    const [x, y] = point(e);
    const last = pts[pts.length - 1];
    const distance = Math.hypot(x - last.x, y - last.y);
    if (!force && distance < 0.6) return;
    const p: Point = {
      x,
      y,
      w: widthAt(base, { pen: e.pointerType === "pen", pressure: e.pressure, distance, ms: e.timeStamp - cur.at }, last.w),
    };
    cur.at = e.timeStamp;
    pts.push(p);
    const ctx = ref.current?.getContext("2d");
    if (ctx) drawStroke(ctx, cur.stroke, scale(), 0, 0, pts.length - 1);
  }

  function down(e: PointerEvent<HTMLCanvasElement>): void {
    if (e.button !== 0) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    if (raster) setRaster(null);
    setError(null);
    const [x, y] = point(e);
    const pen = e.pointerType === "pen";
    const stroke: Stroke = { color, points: [{ x, y, w: widthAt(base, { pen, pressure: e.pressure, distance: 0, ms: 16 }, null) }] };
    strokes.current = [...strokes.current, stroke];
    current.current = { stroke, at: e.timeStamp };
    const ctx = ref.current?.getContext("2d");
    if (ctx) drawStroke(ctx, stroke, scale());
  }

  function move(e: PointerEvent<HTMLCanvasElement>): void {
    if (!current.current) return;
    const native = e.nativeEvent;
    const events = typeof native.getCoalescedEvents === "function" ? native.getCoalescedEvents() : [];
    for (const ev of events.length ? events : [native]) add(ev, false);
  }

  function up(e: PointerEvent<HTMLCanvasElement>): void {
    if (!current.current) return;
    add(e.nativeEvent, false);
    current.current = null;
    setVersion((v) => v + 1); // alles opnieuw, netjes
  }

  function undo(): void {
    if (raster) setRaster(null);
    else strokes.current = strokes.current.slice(0, -1);
    setVersion((v) => v + 1);
  }

  function clear(): void {
    strokes.current = [];
    setRaster(null);
    setError(null);
    setVersion((v) => v + 1);
  }

  async function load(file: File | undefined): Promise<void> {
    if (!file) return;
    setError(null);
    try {
      const made = await fromImage(file);
      strokes.current = [];
      setRaster(made);
      setVersion((v) => v + 1);
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : t("ondertekenen.pad.unreadable"));
    }
  }

  // Hoe groot de PNG wordt
  const size = useMemo(() => {
    if (raster) return { w: raster.width, h: raster.height };
    const box = inkBounds(strokes.current);
    if (!box) return null;
    const plan = exportPlan(box);
    return { w: plan.width, h: plan.height };
  }, [raster, version]);

  async function save(): Promise<void> {
    setError(null);
    let canvas = raster;
    if (!canvas) {
      const box = inkBounds(strokes.current);
      if (!box) {
        setError(t("ondertekenen.pad.empty"));
        return;
      }
      const plan = exportPlan(box);
      canvas = document.createElement("canvas");
      canvas.width = plan.width;
      canvas.height = plan.height;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      drawStrokes(ctx, strokes.current, plan.scale, plan.x, plan.y);
    }
    setBusy(true);
    try {
      const png = withDpi(new Uint8Array(await (await canvasBlob(canvas)).arrayBuffer()), EXPORT_DPI);
      const node = await saveSignature(new Blob([png as BlobPart], { type: "image/png" }), name.trim() || t("ondertekenen.pad.namePlaceholder"));
      clear();
      setName("");
      onSaved(node);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const empty = !raster && strokes.current.length === 0;
  return (
    <section className="sign-pad" aria-labelledby="sign-pad-title">
      <h2 id="sign-pad-title">{t("ondertekenen.pad.title")}</h2>
      <div className="sign-pad-tools">
        <fieldset className="sign-seg">
          <legend>{t("ondertekenen.pad.color")}</legend>
          {COLORS.map(([key, value]) => (
            <label key={key} className={color === value ? "sign-chip on" : "sign-chip"}>
              <input type="radio" name="sign-color" checked={color === value} onChange={() => setColor(value)} />
              <span className="sign-swatch" style={{ background: value }} aria-hidden="true" />
              {t(`ondertekenen.pad.${key}`)}
            </label>
          ))}
        </fieldset>
        <fieldset className="sign-seg">
          <legend>{t("ondertekenen.pad.width")}</legend>
          {WIDTHS.map(([key, value]) => (
            <label key={key} className={base === value ? "sign-chip on" : "sign-chip"}>
              <input type="radio" name="sign-width" checked={base === value} onChange={() => setBase(value)} />
              {t(`ondertekenen.pad.${key}`)}
            </label>
          ))}
        </fieldset>
      </div>
      <div className="sign-pad-area">
        <canvas
          ref={ref}
          role="img"
          aria-label={t("ondertekenen.pad.label")}
          onPointerDown={down}
          onPointerMove={move}
          onPointerUp={up}
          onPointerCancel={up}
        />
      </div>
      <div className="sign-pad-row">
        <Button onClick={undo} disabled={empty}>
          {t("ondertekenen.pad.undo")}
        </Button>
        <Button onClick={clear} disabled={empty}>
          {t("ondertekenen.pad.clear")}
        </Button>
        <Button icon="image" onClick={() => picker.current?.click()}>
          {t("ondertekenen.pad.import")}
        </Button>
        <input
          ref={picker}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          hidden
          aria-label={t("ondertekenen.pad.import")}
          onChange={(e) => {
            void load(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
        <span className="muted">{t("ondertekenen.pad.importHint")}</span>
      </div>
      <div className="sign-pad-row">
        <label className="sign-field">
          <span>{t("ondertekenen.pad.name")}</span>
          <input value={name} maxLength={100} placeholder={t("ondertekenen.pad.namePlaceholder")} onChange={(e) => setName(e.target.value)} />
        </label>
        <Button variant="primary" busy={busy} disabled={empty} onClick={() => void save()}>
          {t("ondertekenen.pad.save")}
        </Button>
      </div>
      {size && <p className="muted">{t("ondertekenen.pad.size", { w: size.w, h: size.h, dpi: EXPORT_DPI })}</p>}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
