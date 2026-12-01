// Collage: 2 tot 20 afbeeldingen naast elkaar, onder elkaar of in een raster
// (POST /api/v1/tools/convert/collage, in de omzetwerker). Van je computer of uit Bestanden
// met ?ids=<id>,<id>.

import { type JSX, useEffect, useId, useMemo, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { whenFree } from "../busy";
import { errorText, t } from "../../i18n";
import { Link, nodeHref } from "../../links";
import { useLocation } from "../../router";
import { Thumb, usePreviews } from "../../Thumb";
import { Button, IconButton } from "../../ui/Button";
import { toast } from "../../ui/toast";
import { downloadBlob, FilePicker, LocalThumb, NumberInput, Pick, Row, TextBox } from "../parts";

const ACCEPT_IMG = "image/*,.heic,.heif";
const MAX = 20;

type Layout = "row" | "column" | "grid";

export interface CollageItem {
  key: string;
  name: string;
  file?: File;
  id?: string;
  /** Uit Bestanden: het bestand zelf (voor de thumbnail) */
  node?: FileNode;
}

/** Wat de server krijgt: eerst de uploads, dan de ids, en de volgorde als indexen daarin. */
export function collageParts(items: CollageItem[]): { files: File[]; ids: string[]; order: number[] } {
  const files = items.flatMap((it) => (it.file ? [it.file] : []));
  const ids = items.flatMap((it) => (it.id ? [it.id] : []));
  let f = 0;
  let i = 0;
  const order = items.map((it) => (it.file ? f++ : files.length + i++));
  return { files, ids, order };
}

/** Een item een plaats op of neer schuiven. */
export function moveItem<T>(list: T[], index: number, by: number): T[] {
  const to = index + by;
  if (to < 0 || to >= list.length) return list;
  const next = [...list];
  const [x] = next.splice(index, 1);
  next.splice(to, 0, x);
  return next;
}

/** De gekozen afbeeldingen, beginnend met die uit Bestanden (?ids=a,b, hun naam opgehaald). */
export function useImageItems(max: number): [CollageItem[], (items: CollageItem[]) => void] {
  const { query } = useLocation();
  const idsParam = query.get("ids") ?? "";
  const [items, setItems] = useState<CollageItem[]>([]);
  useEffect(() => {
    let live = true;
    const list = idsParam.split(",").filter(Boolean).slice(0, max);
    Promise.all(list.map((id) => api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(id)}`).catch(() => null))).then((nodes) => {
      if (!live) return;
      setItems(nodes.filter((n): n is FileNode => !!n && n.kind === "file").map((n) => ({ key: `id-${n.id}`, name: n.name, id: n.id, node: n })));
    });
    return () => {
      live = false;
    };
  }, [idsParam, max]);
  return [items, setItems];
}

/** Afbeeldingen toevoegen (computer, plakken) en hun volgorde: op, neer, weg. */
export function ImageList({
  items,
  onChange,
  max,
  orderLabel,
}: {
  items: CollageItem[];
  onChange: (items: CollageItem[]) => void;
  max: number;
  orderLabel: string;
}): JSX.Element {
  const nodes = useMemo(() => items.flatMap((it) => (it.node ? [it.node] : [])), [items]);
  const previews = usePreviews(nodes);
  return (
    <>
      <Row>
        <FilePicker
          label={t("tools.collage.pick")}
          accept={ACCEPT_IMG}
          multiple
          paste
          onFiles={(f) => onChange([...items, ...f.map((file, i) => ({ key: `f-${Date.now()}-${i}-${file.name}`, name: file.name, file }))].slice(0, max))}
        />
        <span className="muted">{t("tools.collage.count", { n: items.length, max })}</span>
        {items.length > 0 && <Button onClick={() => onChange([])}>{t("tools.collage.clear")}</Button>}
      </Row>
      {items.length > 0 && (
        <ol className="tools-pdf-list" aria-label={orderLabel}>
          {items.map((it, i) => (
            <li key={it.key}>
              {it.file ? <LocalThumb file={it.file} /> : it.node ? <Thumb node={it.node} preview={previews[it.node.id]} /> : null}
              <span className="tools-pdf-name">{it.name}</span>
              <IconButton icon="chevron-up" label={t("tools.collage.up", { name: it.name })} disabled={i === 0} onClick={() => onChange(moveItem(items, i, -1))} />
              <IconButton
                icon="chevron-down"
                label={t("tools.collage.down", { name: it.name })}
                disabled={i === items.length - 1}
                onClick={() => onChange(moveItem(items, i, 1))}
              />
              <IconButton icon="close" label={t("tools.collage.remove", { name: it.name })} onClick={() => onChange(items.filter((x) => x.key !== it.key))} />
            </li>
          ))}
        </ol>
      )}
    </>
  );
}

export function Collage(): JSX.Element {
  const colorId = useId();
  const [items, setItems] = useImageItems(MAX);
  const [layout, setLayout] = useState<Layout>("row");
  const [size, setSize] = useState(800);
  const [gap, setGap] = useState(10);
  const [radius, setRadius] = useState(0);
  const [caption, setCaption] = useState("");
  const [cols, setCols] = useState(0);
  const [background, setBackground] = useState("#ffffff");
  const [format, setFormat] = useState<"jpg" | "png" | "webp">("jpg");
  const [busy, setBusy] = useState<"make" | "save" | null>(null);
  const [saved, setSaved] = useState<FileNode | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ url: string; blob: Blob } | null>(null);
  const count = items.length;
  const fromFiles = items.some((it) => it.id);
  const allFromFiles = fromFiles && items.every((it) => it.id);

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
    form.append("opts", JSON.stringify({ layout, size, gap, cols: layout === "grid" ? cols : 0, background, format, order: parts.order, radius, caption: caption.trim() }));
    form.append("save", save ? "true" : "false");
    try {
      const res = await whenFree(() => api.rawRequest("/api/v1/tools/convert/collage", { method: "POST", body: form }));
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
      <ImageList items={items} onChange={setItems} max={MAX} orderLabel={t("tools.collage.order")} />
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
        <NumberInput label={t("tools.collage.radius")} value={radius} min={0} max={50} onChange={setRadius} />
      </Row>
      <TextBox label={t("tools.collage.caption")} value={caption} onChange={(v) => setCaption(v.slice(0, 200))} rows={1} mono={false} />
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
            ["webp", "WebP"],
          ]}
          onChange={setFormat}
        />
      </Row>
      <Row>
        <Button variant="primary" busy={busy === "make"} disabled={count < 2 || busy !== null} onClick={() => void make(false)}>
          {t("tools.collage.make")}
        </Button>
        {allFromFiles && (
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
