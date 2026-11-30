// Collage: 2 tot 20 afbeeldingen naast elkaar, onder elkaar of in een raster
// (POST /api/v1/tools/convert/collage, in de omzetwerker). Van je computer of uit Bestanden
// met ?ids=<id>,<id>.

import { type JSX, useEffect, useId, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { errorText, t } from "../../i18n";
import { Link, nodeHref } from "../../links";
import { useLocation } from "../../router";
import { Button } from "../../ui/Button";
import { toast } from "../../ui/toast";
import { downloadBlob, FilePicker, NumberInput, Pick, Row } from "../parts";

const ACCEPT_IMG = "image/*,.heic,.heif";
const MAX = 20;

type Layout = "row" | "column" | "grid";

export function Collage(): JSX.Element {
  const { query } = useLocation();
  const ids = (query.get("ids") ?? "").split(",").filter(Boolean).slice(0, MAX);
  const colorId = useId();
  const [files, setFiles] = useState<File[]>([]);
  const [layout, setLayout] = useState<Layout>("row");
  const [size, setSize] = useState(800);
  const [gap, setGap] = useState(10);
  const [cols, setCols] = useState(0);
  const [background, setBackground] = useState("#ffffff");
  const [format, setFormat] = useState<"jpg" | "png">("jpg");
  const [busy, setBusy] = useState<"make" | "save" | null>(null);
  const [saved, setSaved] = useState<FileNode | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ url: string; blob: Blob } | null>(null);
  const count = files.length + ids.length;

  useEffect(() => () => {
    if (result) URL.revokeObjectURL(result.url);
  }, [result]);

  async function make(save: boolean): Promise<void> {
    setBusy(save ? "save" : "make");
    setError(null);
    setSaved(null);
    const form = new FormData();
    for (const f of files) form.append("files", f);
    form.append("ids", ids.join(","));
    form.append("opts", JSON.stringify({ layout, size, gap, cols: layout === "grid" ? cols : 0, background, format }));
    form.append("save", save ? "true" : "false");
    try {
      const res = await api.rawRequest("/api/v1/tools/convert/collage", { method: "POST", body: form });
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
      <Row>
        <FilePicker label={t("tools.collage.pick")} accept={ACCEPT_IMG} multiple paste onFiles={(f) => setFiles((old) => [...old, ...f].slice(0, MAX - ids.length))} />
        <span className="muted">{t("tools.collage.count", { n: count, max: MAX })}</span>
        {files.length > 0 && <Button onClick={() => setFiles([])}>{t("tools.collage.clear")}</Button>}
      </Row>
      <Row>
        <Pick
          label={t("tools.collage.layout")}
          value={layout}
          options={[
            ["row", t("tools.collage.row")],
            ["column", t("tools.collage.column")],
            ["grid", t("tools.collage.grid")],
          ]}
          onChange={setLayout}
        />
        <NumberInput
          label={layout === "row" ? t("tools.collage.height") : layout === "column" ? t("tools.collage.width") : t("tools.collage.cell")}
          value={size}
          min={50}
          max={4000}
          onChange={setSize}
        />
        <NumberInput label={t("tools.collage.gap")} value={gap} min={0} max={200} onChange={setGap} />
        {layout === "grid" && <NumberInput label={t("tools.collage.cols")} value={cols} min={0} max={MAX} onChange={setCols} />}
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
            ["jpg", "JPG"],
            ["png", "PNG"],
          ]}
          onChange={setFormat}
        />
      </Row>
      <Row>
        <Button variant="primary" busy={busy === "make"} disabled={count < 2 || busy !== null} onClick={() => void make(false)}>
          {t("tools.collage.make")}
        </Button>
        {ids.length > 0 && files.length === 0 && (
          <Button icon="folder" busy={busy === "save"} disabled={count < 2 || busy !== null} onClick={() => void make(true)}>
            {t("tools.pdf.save")}
          </Button>
        )}
        {saved && <Link to={nodeHref(saved)}>{saved.name}</Link>}
        {result && (
          <Button icon="download" onClick={() => downloadBlob(result.blob, `collage.${format}`)}>
            {t("tools.download")}
          </Button>
        )}
      </Row>
      {error && <p role="alert">{error}</p>}
      {result && <img className="tools-collage" src={result.url} alt={t("tools.collage.alt")} />}
      <p className="muted">{t("tools.collage.hint")}</p>
    </div>
  );
}
