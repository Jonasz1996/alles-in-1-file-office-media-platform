// Animatie: 2 tot 100 afbeeldingen na elkaar als GIF of WebP (POST
// /api/v1/tools/convert/animate, in de omzetwerker). Van je computer of uit Bestanden met
// ?ids=<id>,<id>; de lijst en de volgorde delen we met Collage.

import { type JSX, useEffect, useId, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { whenFree } from "../busy";
import { errorText, t } from "../../i18n";
import { Link, nodeHref } from "../../links";
import { Button } from "../../ui/Button";
import { toast } from "../../ui/toast";
import { downloadBlob, NumberInput, Pick, Row } from "../parts";
import { collageParts, ImageList, useImageItems } from "./Collage";

const MAX = 100;

export function Animation(): JSX.Element {
  const colorId = useId();
  const loopId = useId();
  const [items, setItems] = useImageItems(MAX);
  const [size, setSize] = useState(480);
  const [delay, setDelay] = useState(500);
  const [loop, setLoop] = useState(true);
  const [direction, setDirection] = useState<"forward" | "reverse" | "bounce">("forward");
  const [background, setBackground] = useState("#ffffff");
  const [format, setFormat] = useState<"gif" | "webp">("gif");
  const [colors, setColors] = useState(256);
  const [fade, setFade] = useState(0);
  const [busy, setBusy] = useState<"make" | "save" | null>(null);
  const [saved, setSaved] = useState<FileNode | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ url: string; blob: Blob } | null>(null);
  const count = items.length;
  const allFromFiles = count > 0 && items.every((it) => it.id);

  useEffect(() => () => {
    if (result) URL.revokeObjectURL(result.url);
  }, [result]);

  async function make(save: boolean): Promise<void> {
    setBusy(save ? "save" : "make");
    setError(null);
    setSaved(null);
    const form = new FormData();
    const parts = collageParts(items);
    for (const f of parts.files) form.append("files", f);
    form.append("ids", parts.ids.join(","));
    form.append("opts", JSON.stringify({ size, delay, loop, background, format, direction, order: parts.order, ...(format === "gif" && colors < 256 ? { colors } : {}), ...(fade ? { fade } : {}) }));
    form.append("save", save ? "true" : "false");
    try {
      const res = await whenFree(() => api.rawRequest("/api/v1/tools/convert/animate", { method: "POST", body: form }));
      if (!res.ok) throw errorFromBody(res.status, await res.json().catch(() => null));
      if (save) {
        setSaved((await res.json()) as FileNode);
        toast(t("tools.pdf.savedToast", { n: 1 }));
        return;
      }
      const blob = await res.blob();
      setResult({ url: URL.createObjectURL(blob), blob });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="tools-ocr">
      <ImageList items={items} onChange={setItems} max={MAX} orderLabel={t("tools.animation.order")} />
      <Row>
        <NumberInput label={t("tools.animation.delay")} value={delay} min={20} max={10000} onChange={setDelay} />
        <NumberInput label={t("tools.animation.size")} value={size} min={50} max={1000} onChange={setSize} />
        <div className="tools-box">
          <input id={loopId} type="checkbox" checked={loop} onChange={(e) => setLoop(e.target.checked)} />
          <label htmlFor={loopId}>{t("tools.animation.loop")}</label>
        </div>
        <Pick
          label={t("tools.animation.direction")}
          value={direction}
          options={[
            ["forward", t("tools.animation.forward")],
            ["reverse", t("tools.animation.reverse")],
            ["bounce", t("tools.animation.bounce")],
          ]}
          onChange={setDirection}
        />
      </Row>
      <Row>
        <div className="tools-box">
          <label htmlFor={colorId}>{t("tools.collage.background")}</label>
          <input id={colorId} type="color" value={background} onChange={(e) => setBackground(e.target.value)} />
        </div>
        <Pick
          label={t("tools.collage.format")}
          value={format}
          options={[
            ["gif", "GIF"],
            ["webp", "WebP"],
          ]}
          onChange={setFormat}
        />
        <NumberInput label={t("tools.animation.fade")} value={fade} min={0} max={5} onChange={setFade} />
        {format === "gif" && <NumberInput label={t("tools.animation.colors")} value={colors} min={2} max={256} onChange={setColors} />}
      </Row>
      <Row>
        <Button variant="primary" busy={busy === "make"} disabled={count < 2 || busy !== null} onClick={() => void make(false)}>
          {t("tools.animation.make")}
        </Button>
        {allFromFiles && (
          <Button icon="folder" busy={busy === "save"} disabled={count < 2 || busy !== null} onClick={() => void make(true)}>
            {t("tools.pdf.save")}
          </Button>
        )}
        {saved && <Link to={nodeHref(saved)}>{saved.name}</Link>}
        {result && (
          <Button icon="download" onClick={() => downloadBlob(result.blob, `animatie.${format}`)}>
            {t("tools.download")}
          </Button>
        )}
      </Row>
      {error && <p role="alert">{error}</p>}
      {result && <img className="tools-collage" src={result.url} alt={t("tools.animation.alt")} />}
      <p className="muted">{t("tools.animation.hint")}</p>
    </div>
  );
}
