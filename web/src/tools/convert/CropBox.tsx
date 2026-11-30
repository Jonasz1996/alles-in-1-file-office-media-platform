// Vrij bijsnijden: sleep een vak over het voorbeeld, of vul de vier percentages in (ook zonder
// muis). Het vak gaat als delen van 0 tot 1 naar de server; die snijdt na het rechtzetten
// (EXIF), net als de browser het voorbeeld toont.

import { type JSX, type PointerEvent, useRef, useState } from "react";
import { t } from "../../i18n";
import { NumberInput, Row } from "../parts";

export interface Crop {
  x: number;
  y: number;
  w: number;
  h: number;
}

export const FULL: Crop = { x: 0, y: 0, w: 1, h: 1 };

const clamp = (v: number) => Math.max(0, Math.min(1, v));

/** Twee hoekpunten (0..1) naar een vak, minstens 1% groot. */
export function boxOf(ax: number, ay: number, bx: number, by: number): Crop {
  const x = clamp(Math.min(ax, bx));
  const y = clamp(Math.min(ay, by));
  return { x, y, w: Math.max(0.01, clamp(Math.max(ax, bx)) - x), h: Math.max(0.01, clamp(Math.max(ay, by)) - y) };
}

/** Pijltjes verschuiven het vak 1% (met Shift: 10%); met Alt maken ze het groter of kleiner. */
export function nudge(c: Crop, key: string, shift: boolean, alt: boolean): Crop | null {
  const step = shift ? 0.1 : 0.01;
  const d = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[key];
  if (!d) return null;
  const [dx, dy] = d;
  if (alt) {
    const w = Math.max(0.01, Math.min(1 - c.x, c.w + dx));
    const h = Math.max(0.01, Math.min(1 - c.y, c.h + dy));
    return { ...c, w, h };
  }
  return { ...c, x: Math.max(0, Math.min(1 - c.w, c.x + dx)), y: Math.max(0, Math.min(1 - c.h, c.y + dy)) };
}

/** Een percentage uit de invoer toepassen; het vak blijft binnen het beeld. */
export function setPart(c: Crop, key: keyof Crop, percent: number): Crop {
  const v = clamp(percent / 100);
  const next = { ...c, [key]: v };
  if (key === "x") next.w = Math.min(next.w, 1 - v);
  if (key === "y") next.h = Math.min(next.h, 1 - v);
  if (key === "w") next.w = Math.max(0.01, Math.min(v, 1 - next.x));
  if (key === "h") next.h = Math.max(0.01, Math.min(v, 1 - next.y));
  return next;
}

export function CropBox({ src, value, onChange }: { src: string | null; value: Crop; onChange(c: Crop): void }): JSX.Element {
  const area = useRef<HTMLDivElement>(null);
  const start = useRef<[number, number] | null>(null);
  const [broken, setBroken] = useState<string | null>(null);

  function at(e: PointerEvent): [number, number] {
    const r = area.current?.getBoundingClientRect();
    if (!r || !r.width || !r.height) return [0, 0];
    return [clamp((e.clientX - r.left) / r.width), clamp((e.clientY - r.top) / r.height)];
  }

  const pct = (v: number) => Math.round(v * 100);

  return (
    <div className="tools-crop">
      {src && broken !== src ? (
        <div
          ref={area}
          className="tools-crop-area"
          tabIndex={0}
          role="group"
          aria-label={t("tools.crop.keys")}
          onKeyDown={(e) => {
            const next = nudge(value, e.key, e.shiftKey, e.altKey);
            if (next) {
              e.preventDefault();
              onChange(next);
            }
          }}
          onPointerDown={(e) => {
            e.preventDefault();
            e.currentTarget.setPointerCapture(e.pointerId);
            start.current = at(e);
          }}
          onPointerMove={(e) => {
            if (!start.current) return;
            const [x, y] = at(e);
            onChange(boxOf(start.current[0], start.current[1], x, y));
          }}
          onPointerUp={() => {
            start.current = null;
          }}
        >
          <img src={src} alt={t("tools.crop.preview")} draggable={false} onError={() => setBroken(src)} />
          <div
            className="tools-crop-frame"
            style={{ left: `${value.x * 100}%`, top: `${value.y * 100}%`, width: `${value.w * 100}%`, height: `${value.h * 100}%` }}
          />
        </div>
      ) : (
        <p className="muted">{src ? t("tools.crop.noPreview") : t("tools.crop.loading")}</p>
      )}
      <Row>
        <NumberInput label={t("tools.crop.left")} value={pct(value.x)} min={0} max={99} onChange={(v) => onChange(setPart(value, "x", v))} />
        <NumberInput label={t("tools.crop.top")} value={pct(value.y)} min={0} max={99} onChange={(v) => onChange(setPart(value, "y", v))} />
        <NumberInput label={t("tools.crop.width")} value={pct(value.w)} min={1} max={100} onChange={(v) => onChange(setPart(value, "w", v))} />
        <NumberInput label={t("tools.crop.height")} value={pct(value.h)} min={1} max={100} onChange={(v) => onChange(setPart(value, "h", v))} />
      </Row>
      <p className="muted">{t("tools.crop.hint")}</p>
    </div>
  );
}
