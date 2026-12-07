// Foto naar SVG (vectoriseren, ConvertX/potrace-achtig): alles in de browser met lib/trace.ts.
// Het beeld wordt eerst verkleind tot de gekozen detailmaat; de SVG krijgt de maat van het
// origineel (viewBox), zodat hij net zo groot blijft maar scherp schaalt.

import { type JSX, useEffect, useState } from "react";
import { t } from "../../i18n";
import { Button } from "../../ui/Button";
import { trace, TRACE_DEFAULTS, type TraceOptions, type TraceResult } from "../lib/trace";
import { Check, downloadBlob, FilePicker, NumberInput, Pick, Row } from "../parts";

interface Pixels {
  data: Uint8ClampedArray;
  w: number;
  h: number;
  width: number;
  height: number;
}

async function pixelsOf(file: File, side: number): Promise<Pixels> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, side / Math.max(bitmap.width, bitmap.height));
  const w = Math.max(1, Math.round(bitmap.width * scale));
  const h = Math.max(1, Math.round(bitmap.height * scale));
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("canvas");
  ctx.drawImage(bitmap, 0, 0, w, h);
  const out = { data: ctx.getImageData(0, 0, w, h).data, w, h, width: bitmap.width, height: bitmap.height };
  bitmap.close();
  return out;
}

export function RasterSvg(): JSX.Element {
  const [file, setFile] = useState<File | null>(null);
  const [side, setSide] = useState("800");
  const [o, setO] = useState<TraceOptions>(TRACE_DEFAULTS);
  const [result, setResult] = useState<TraceResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (p: Partial<TraceOptions>) => setO((prev) => ({ ...prev, ...p }));

  useEffect(() => {
    if (!file) return;
    let live = true;
    setBusy(true);
    setError(null);
    // Even wachten: zo rekent hij niet bij elke toetsaanslag in een getal
    const timer = window.setTimeout(async () => {
      try {
        const px = await pixelsOf(file, Number(side));
        if (!live) return;
        setResult(trace(px.data, px.w, px.h, o, px.width, px.height));
      } catch {
        if (live) setError(t("tools.rasterSvg.unreadable"));
      } finally {
        if (live) setBusy(false);
      }
    }, 300);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [file, side, o]);

  const url = result ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(result.svg)}` : null;
  const stem = (file?.name ?? "afbeelding").replace(/\.[^.]+$/, "");

  return (
    <>
      <FilePicker label={t("tools.chooseFile")} accept="image/*" paste onFiles={(f) => setFile(f[0])} />
      <Row>
        <Check label={t("tools.rasterSvg.bw")} checked={o.colors <= 1} onChange={(v) => set({ colors: v ? 1 : 8 })} />
        {o.colors > 1 ? (
          <NumberInput label={t("tools.rasterSvg.colors")} value={o.colors} min={2} max={32} onChange={(v) => set({ colors: v })} />
        ) : (
          <NumberInput label={t("tools.rasterSvg.threshold")} value={o.threshold} min={1} max={254} onChange={(v) => set({ threshold: v })} />
        )}
        <Pick
          label={t("tools.rasterSvg.detail")}
          value={side}
          options={[
            ["400", t("tools.rasterSvg.detailLow")],
            ["800", t("tools.rasterSvg.detailMid")],
            ["1600", t("tools.rasterSvg.detailHigh")],
          ]}
          onChange={setSide}
        />
        <Pick
          label={t("tools.rasterSvg.tolerance")}
          value={String(o.tolerance)}
          options={[
            ["0.5", t("tools.rasterSvg.tolFine")],
            ["1", t("tools.rasterSvg.tolMid")],
            ["2", t("tools.rasterSvg.tolRough")],
          ]}
          onChange={(v) => set({ tolerance: Number(v) })}
        />
        <NumberInput label={t("tools.rasterSvg.minArea")} value={o.minArea} min={1} max={500} onChange={(v) => set({ minArea: v })} />
        <Check label={t("tools.rasterSvg.smooth")} checked={o.smooth} onChange={(v) => set({ smooth: v })} />
      </Row>
      {error && <p className="tools-bad">{error}</p>}
      {busy && <p className="muted">{t("tools.rasterSvg.busy")}</p>}
      {result && url && !error && (
        <>
          <img className="tools-colors-preview" src={url} alt={t("tools.rasterSvg.preview")} />
          <p className="muted">{t("tools.rasterSvg.stats", { colors: result.colors.length, kb: Math.max(1, Math.round(result.svg.length / 1024)) })}</p>
          <Row>
            <Button icon="download" onClick={() => downloadBlob(new Blob([result.svg], { type: "image/svg+xml" }), `${stem}.svg`)}>
              {t("tools.rasterSvg.download")}
            </Button>
          </Row>
        </>
      )}
      <p className="muted">{t("tools.rasterSvg.hint")}</p>
    </>
  );
}
