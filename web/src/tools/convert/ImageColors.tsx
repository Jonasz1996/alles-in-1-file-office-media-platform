// Kleuren uit een afbeelding (palet): alles in de browser. Het beeld wordt verkleind tot hooguit
// 200 px op een canvas getekend; lib/palette.ts zoekt de grootste kleuren die echt verschillen.

import { type JSX, useEffect, useState } from "react";
import { t } from "../../i18n";
import { asCss, palette, type Swatch } from "../lib/palette";
import { FilePicker, NumberInput, OutBox, OutLine, Row } from "../parts";

const SIDE = 200;

/** Al verkleind inlezen waar de browser dat kan (een foto van 48 MP decodeert anders volledig);
 * de breedte op SIDE houdt de verhouding. Lukt dat niet, dan gewoon. */
async function decode(file: File): Promise<ImageBitmap> {
  try {
    return await createImageBitmap(file, { resizeWidth: SIDE, resizeQuality: "medium" });
  } catch {
    return createImageBitmap(file);
  }
}

async function pixelsOf(file: File): Promise<Uint8ClampedArray> {
  const bitmap = await decode(file);
  const scale = Math.min(1, SIDE / Math.max(bitmap.width, bitmap.height));
  const w = Math.max(1, Math.round(bitmap.width * scale));
  const h = Math.max(1, Math.round(bitmap.height * scale));
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("canvas");
  ctx.drawImage(bitmap, 0, 0, w, h);
  bitmap.close();
  return ctx.getImageData(0, 0, w, h).data;
}

export function ImageColors(): JSX.Element {
  const [file, setFile] = useState<File | null>(null);
  const [data, setData] = useState<Uint8ClampedArray | null>(null);
  const [count, setCount] = useState(6);
  const [error, setError] = useState<string | null>(null);
  const [url, setUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!file) return;
    let live = true;
    const u = URL.createObjectURL(file);
    setUrl(u);
    setData(null);
    setError(null);
    pixelsOf(file)
      .then((d) => live && setData(d))
      .catch(() => live && setError(t("tools.imageColors.unreadable")));
    return () => {
      live = false;
      URL.revokeObjectURL(u);
    };
  }, [file]);

  const list: Swatch[] = data ? palette(data, count) : [];

  return (
    <>
      <Row>
        <FilePicker label={t("tools.chooseFile")} accept="image/*" paste onFiles={(f) => setFile(f[0])} />
        <NumberInput label={t("tools.imageColors.count")} value={count} min={1} max={12} onChange={setCount} />
      </Row>
      {error && <p className="tools-bad">{error}</p>}
      {url && !error && <img className="tools-colors-preview" src={url} alt={file?.name ?? ""} />}
      {data && !list.length && <p className="muted">{t("tools.imageColors.empty")}</p>}
      {list.length > 0 && (
        <>
          <ul className="tools-colors">
            {list.map((s) => (
              <li key={s.hex}>
                <span className="tools-colors-chip" style={{ background: s.hex }} aria-hidden="true" />
                <OutLine label={`${Math.round(s.share * 100)}%`} value={s.hex} />
                <span className="muted">{`rgb(${s.rgb.join(", ")})`}</span>
              </li>
            ))}
          </ul>
          <OutBox label={t("tools.imageColors.css")} value={asCss(list)} rows={Math.min(14, list.length + 2)} />
        </>
      )}
      <p className="muted">{t("tools.imageColors.hint")}</p>
    </>
  );
}
