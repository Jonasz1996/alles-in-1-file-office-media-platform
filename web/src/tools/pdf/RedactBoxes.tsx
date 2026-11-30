// Weglakken met vakken: kies een pagina, sleep een vak over het voorbeeld (de server tekent de
// pagina via to_images), en het vak gaat mee als {page, x, y, w, h} in delen van 0 tot 1 van
// de pagina zoals je ze ziet. Een vak verwijder je in de lijst eronder.

import { type JSX, type PointerEvent, useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { t } from "../../i18n";
import { Button, IconButton } from "../../ui/Button";
import { boxOf, type Crop } from "../convert/CropBox";
import { NumberInput, Row } from "../parts";

export interface RedactBox extends Crop {
  page: number;
}

/** Een getekend vak, op de huidige pagina; te kleine vakken (een klik) tellen niet. */
export function addBox(boxes: RedactBox[], page: number, c: Crop): RedactBox[] {
  if (c.w < 0.01 || c.h < 0.005) return boxes;
  return [...boxes, { page, ...c }].slice(0, 500);
}

const clamp = (v: number) => Math.max(0, Math.min(1, v));

/** Procenten uit de invoer naar een vak binnen de pagina. */
export function typedBox(p: { x: number; y: number; w: number; h: number }): Crop {
  const x = clamp(p.x / 100);
  const y = clamp(p.y / 100);
  return { x, y, w: Math.max(0.01, Math.min(1 - x, p.w / 100)), h: Math.max(0.01, Math.min(1 - y, p.h / 100)) };
}

export function RedactBoxes({
  source,
  password,
  pages,
  value,
  onChange,
}: {
  source: { file?: File; id?: string } | null;
  password: string;
  pages: number | null;
  value: RedactBox[];
  onChange(b: RedactBox[]): void;
}): JSX.Element {
  const [page, setPage] = useState(1);
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [draft, setDraft] = useState<Crop | null>(null);
  // Zonder muis: een vak met getallen (procenten van de pagina)
  const [typed, setTyped] = useState({ x: 10, y: 10, w: 30, h: 10 });
  const area = useRef<HTMLDivElement>(null);
  const start = useRef<[number, number] | null>(null);
  // Het laatste vak ook in een ref: pointerup kan komen voor React de laatste move toonde
  const last = useRef<Crop | null>(null);
  const key = source?.id ?? source?.file?.name ?? "";

  // Het voorbeeld van de pagina: klein (60 dpi), even wachten bij snel bladeren
  useEffect(() => {
    setSrc(null);
    setFailed(false);
    if (!source) return;
    let live = true;
    let url: string | null = null;
    const timer = window.setTimeout(async () => {
      const form = new FormData();
      if (source.file) form.append("files", source.file);
      if (source.id) form.append("ids", source.id);
      form.append("opts", JSON.stringify({ format: "jpg", dpi: 60, spec: String(page), password: password || undefined }));
      for (let attempt = 0; attempt < 3 && live; attempt++) {
        try {
          const res = await api.rawRequest("/api/v1/tools/pdf/to_images", { method: "POST", body: form });
          if (res.status === 429) {
            await new Promise((r) => window.setTimeout(r, 1000));
            continue;
          }
          if (!res.ok) break;
          const blob = await res.blob();
          if (!live) return;
          url = URL.createObjectURL(blob);
          setSrc(url);
          return;
        } catch {
          break;
        }
      }
      if (live) setFailed(true);
    }, 300);
    return () => {
      live = false;
      window.clearTimeout(timer);
      if (url) URL.revokeObjectURL(url);
    };
  }, [key, page, password]);

  function at(e: PointerEvent): [number, number] {
    const r = area.current?.getBoundingClientRect();
    if (!r || !r.width || !r.height) return [0, 0];
    return [clamp((e.clientX - r.left) / r.width), clamp((e.clientY - r.top) / r.height)];
  }

  const here = value.map((b, i) => ({ b, i })).filter(({ b }) => b.page === page);
  const pct = (v: number) => `${Math.round(v * 100)}%`;

  return (
    <div className="tools-crop tools-redact">
      <Row>
        <NumberInput label={t("tools.pdf.redactPage")} value={page} min={1} max={pages ?? 9999} onChange={(v) => setPage(Math.max(1, v))} />
        <span className="muted">{t("tools.pdf.redactCount", { n: value.length })}</span>
      </Row>
      {src ? (
        <div
          ref={area}
          className="tools-crop-area"
          role="group"
          aria-label={t("tools.pdf.redactDraw")}
          onPointerDown={(e) => {
            e.preventDefault();
            e.currentTarget.setPointerCapture(e.pointerId);
            start.current = at(e);
            last.current = null;
          }}
          onPointerMove={(e) => {
            if (!start.current) return;
            const [x, y] = at(e);
            last.current = boxOf(start.current[0], start.current[1], x, y);
            setDraft(last.current);
          }}
          onPointerUp={() => {
            if (start.current && last.current) onChange(addBox(value, page, last.current));
            start.current = null;
            last.current = null;
            setDraft(null);
          }}
        >
          <img src={src} alt={t("tools.pdf.redactPreview", { n: page })} draggable={false} />
          {here.map(({ b, i }) => (
            <div key={i} className="tools-redact-box" style={{ left: pct(b.x), top: pct(b.y), width: pct(b.w), height: pct(b.h) }} />
          ))}
          {draft && <div className="tools-redact-box tools-redact-draft" style={{ left: pct(draft.x), top: pct(draft.y), width: pct(draft.w), height: pct(draft.h) }} />}
        </div>
      ) : (
        <p className="muted">{failed ? t("tools.pdf.redactNoPreview") : source ? t("tools.crop.loading") : t("tools.pdf.redactPickFirst")}</p>
      )}
      <fieldset className="tools-redact-typed">
        <legend>{t("tools.pdf.redactTyped")}</legend>
        <Row>
          <NumberInput label={t("tools.crop.left")} value={typed.x} min={0} max={99} onChange={(x) => setTyped({ ...typed, x })} />
          <NumberInput label={t("tools.crop.top")} value={typed.y} min={0} max={99} onChange={(y) => setTyped({ ...typed, y })} />
          <NumberInput label={t("tools.crop.width")} value={typed.w} min={1} max={100} onChange={(w) => setTyped({ ...typed, w })} />
          <NumberInput label={t("tools.crop.height")} value={typed.h} min={1} max={100} onChange={(h) => setTyped({ ...typed, h })} />
          <Button disabled={!source} onClick={() => onChange(addBox(value, page, typedBox(typed)))}>
            {t("tools.pdf.redactAdd")}
          </Button>
        </Row>
      </fieldset>
      {here.length > 0 && (
        <ul className="tools-redact-list">
          {here.map(({ b, i }, n) => (
            <li key={i}>
              {t("tools.pdf.redactBox", { n: n + 1, x: pct(b.x), y: pct(b.y), w: pct(b.w), h: pct(b.h) })}
              <IconButton icon="close" label={t("tools.pdf.redactRemove", { n: n + 1 })} onClick={() => onChange(value.filter((_, j) => j !== i))} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
