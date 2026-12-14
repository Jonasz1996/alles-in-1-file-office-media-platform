// Een handtekening tekenen (muis, pen of vinger) voor "Handtekening zetten". Geeft een PNG met
// een doorzichtige achtergrond, bijgesneden tot wat je tekende; de server zet hem als afbeelding
// op de pagina (add_image). Wie liever niet tekent (of met het toetsenbord werkt), kiest een
// afbeelding.

import { type JSX, type PointerEvent, useEffect, useRef } from "react";
import { t } from "../../i18n";
import { Button } from "../../ui/Button";

const W = 600;
const H = 200;
const PAD = 8;

export function SignaturePad({ onChange }: { onChange: (file: File | null) => void }): JSX.Element {
  const ref = useRef<HTMLCanvasElement>(null);
  const box = useRef<[number, number, number, number] | null>(null);
  const last = useRef<[number, number] | null>(null);

  useEffect(() => {
    const c = ref.current;
    const ctx = c?.getContext("2d");
    if (!c || !ctx) return;
    const ratio = window.devicePixelRatio || 1;
    c.width = W * ratio;
    c.height = H * ratio;
    ctx.scale(ratio, ratio);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.lineWidth = 2.5;
    ctx.strokeStyle = "#111";
  }, []);

  function point(e: PointerEvent<HTMLCanvasElement>): [number, number] {
    const r = e.currentTarget.getBoundingClientRect();
    return [((e.clientX - r.left) * W) / r.width, ((e.clientY - r.top) * H) / r.height];
  }

  function grow([x, y]: [number, number]): void {
    const b = box.current;
    box.current = b ? [Math.min(b[0], x), Math.min(b[1], y), Math.max(b[2], x), Math.max(b[3], y)] : [x, y, x, y];
  }

  function down(e: PointerEvent<HTMLCanvasElement>): void {
    e.currentTarget.setPointerCapture(e.pointerId);
    last.current = point(e);
    grow(last.current);
  }

  function move(e: PointerEvent<HTMLCanvasElement>): void {
    const from = last.current;
    const ctx = ref.current?.getContext("2d");
    if (!from || !ctx) return;
    const to = point(e);
    ctx.beginPath();
    ctx.moveTo(...from);
    ctx.lineTo(...to);
    ctx.stroke();
    last.current = to;
    grow(to);
  }

  function up(): void {
    if (!last.current) return;
    last.current = null;
    exportPng();
  }

  function exportPng(): void {
    const c = ref.current;
    const b = box.current;
    if (!c || !b) return;
    const ratio = c.width / W;
    const x = Math.max(0, b[0] - PAD);
    const y = Math.max(0, b[1] - PAD);
    const w = Math.min(W, b[2] + PAD) - x;
    const h = Math.min(H, b[3] + PAD) - y;
    const out = document.createElement("canvas");
    out.width = Math.max(1, Math.round(w * ratio));
    out.height = Math.max(1, Math.round(h * ratio));
    out.getContext("2d")?.drawImage(c, x * ratio, y * ratio, w * ratio, h * ratio, 0, 0, out.width, out.height);
    out.toBlob((blob) => blob && onChange(new File([blob], "handtekening.png", { type: "image/png" })), "image/png");
  }

  function clear(): void {
    const c = ref.current;
    c?.getContext("2d")?.clearRect(0, 0, W, H);
    box.current = null;
    onChange(null);
  }

  return (
    <div className="tools-sign">
      <canvas
        ref={ref}
        className="tools-sign-pad"
        role="img"
        aria-label={t("tools.pdf.signPad")}
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={up}
      />
      <Button onClick={clear}>{t("tools.pdf.signClear")}</Button>
    </div>
  );
}
