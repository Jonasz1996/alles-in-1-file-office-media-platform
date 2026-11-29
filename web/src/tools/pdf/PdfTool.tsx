// De PDF-tools (Stirling-achtig). Eén component voor alle bewerkingen: de bronnen (van je
// computer, of uit Bestanden via ?ids=), de opties van de bewerking, en dan downloaden of
// opslaan naast het origineel. Het werk doet de server (app/routers/pdf_tools.py), in een eigen
// proces.

import { type JSX, useEffect, useId, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { errorText, fmt, type MessageKey, t } from "../../i18n";
import { Link, nodeHref } from "../../links";
import { navigate, useLocation } from "../../router";
import { Button, IconButton } from "../../ui/Button";
import { Icon } from "../../ui/Icon";
import { toast } from "../../ui/toast";
import { Check, downloadBlob, FileButton, NumberInput, Pick, Row, TextBox } from "../parts";

export type PdfOp =
  | "merge"
  | "pages"
  | "remove"
  | "split"
  | "rotate"
  | "compress"
  | "images"
  | "to_images"
  | "numbers"
  | "watermark"
  | "unlock"
  | "text";

/** De volgorde van de knoppen bovenaan; het id van de tool is pdf-<op>. */
export const PDF_OPS: readonly PdfOp[] = [
  "merge",
  "split",
  "pages",
  "remove",
  "rotate",
  "compress",
  "images",
  "to_images",
  "numbers",
  "watermark",
  "unlock",
  "text",
];

/** Meer dan één bron (in volgorde), en afbeeldingen als bron. */
const MULTI: ReadonlySet<PdfOp> = new Set(["merge", "images"]);
const ACCEPT_PDF = ".pdf,application/pdf";
const ACCEPT_IMG = "image/*,.heic,.heif";

interface Source {
  key: string;
  name: string;
  size: number;
  file?: File;
  id?: string;
}

/** Wat de server als bewerking krijgt, met de opties. numbers en watermark zijn allebei stamp. */
function request(op: PdfOp, o: Opts): { op: string; opts: Record<string, unknown> } {
  switch (op) {
    case "numbers":
      return { op: "stamp", opts: { kind: "numbers", text: o.text || "{n}", position: o.position, size: o.size, start: o.start } };
    case "watermark":
      return { op: "stamp", opts: { kind: "text", text: o.text, position: o.position, size: o.size, opacity: o.opacity / 100 } };
    case "split":
      return { op, opts: { mode: o.mode, spec: o.spec, n: o.n } };
    case "rotate":
      return { op, opts: { angle: o.angle, spec: o.spec } };
    case "compress":
      return { op, opts: { dpi: o.dpi, quality: o.quality } };
    case "images":
      return { op, opts: { size: o.paper, margin: o.margin, landscape: o.landscape } };
    case "to_images":
      return { op, opts: { format: o.format, dpi: o.dpi, spec: o.spec } };
    default:
      return { op, opts: { spec: o.spec } };
  }
}

interface Opts {
  spec: string;
  mode: "each" | "ranges" | "every";
  n: number;
  angle: 90 | 180 | 270;
  dpi: number;
  quality: number;
  paper: "a4" | "letter" | "fit";
  margin: number;
  landscape: boolean;
  format: "png" | "jpg";
  text: string;
  position: string;
  size: number;
  opacity: number;
  start: number;
  password: string;
}

function defaults(op: PdfOp): Opts {
  return {
    spec: "",
    mode: "each",
    n: 2,
    angle: 90,
    dpi: op === "compress" ? 120 : 150,
    quality: 70,
    paper: "a4",
    margin: 10,
    landscape: false,
    format: "png",
    text: op === "numbers" ? "{n} / {total}" : op === "watermark" ? t("tools.pdf.watermarkDefault") : "",
    position: op === "watermark" ? "center" : "bottom-center",
    size: op === "watermark" ? 60 : 11,
    opacity: 25,
    start: 1,
    password: "",
  };
}

function fileName(res: Response, fallback: string): string {
  const cd = res.headers.get("Content-Disposition") ?? "";
  const star = /filename\*=UTF-8''([^;]+)/i.exec(cd);
  if (star) return decodeURIComponent(star[1]);
  const plain = /filename="([^"]+)"/i.exec(cd);
  return plain ? plain[1] : fallback;
}

async function errorOf(res: Response): Promise<string> {
  try {
    return errorText(errorFromBody(res.status, await res.json()));
  } catch {
    return t("tools.pdf.failed");
  }
}

export function PdfTool({ op }: { op: PdfOp }): JSX.Element {
  const { query } = useLocation();
  const ids = query.get("ids") ?? "";
  const [sources, setSources] = useState<Source[]>([]);
  const [o, setO] = useState<Opts>(() => defaults(op));
  const [busy, setBusy] = useState<"download" | "save" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pages, setPages] = useState<number | null>(null);
  const [saved, setSaved] = useState<FileNode[]>([]);
  const multi = MULTI.has(op);
  const set = (p: Partial<Opts>) => setO({ ...o, ...p });

  // De bestanden uit Bestanden (?ids=a,b): hun naam en grootte ophalen
  useEffect(() => {
    let live = true;
    const list = ids.split(",").filter(Boolean).slice(0, 100);
    Promise.all(list.map((id) => api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(id)}`).catch(() => null))).then(
      (nodes) => {
        if (!live) return;
        setSources(
          nodes
            .filter((n): n is FileNode => !!n && n.kind === "file")
            .map((n) => ({ key: `id-${n.id}`, name: n.name, size: n.size ?? 0, id: n.id })),
        );
      },
    );
    return () => {
      live = false;
    };
  }, [ids]);

  const used = multi ? sources : sources.slice(0, 1);
  const fromFiles = used.some((s) => s.id);

  // Het aantal pagina's van de eerste PDF (voor de bereiken)
  useEffect(() => {
    setPages(null);
    const first = used[0];
    if (!first || multi || !/\.pdf$/i.test(first.name)) return;
    let live = true;
    const form = new FormData();
    if (first.file) form.append("files", first.file);
    if (first.id) form.append("ids", first.id);
    form.append("opts", JSON.stringify({ password: o.password || undefined }));
    api
      .rawRequest("/api/v1/tools/pdf/info", { method: "POST", body: form })
      .then((r) => (r.ok ? r.json() : null))
      .then((b: { pages?: number } | null) => live && setPages(b?.pages ?? null))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [used[0]?.key, multi, o.password]);

  function addFiles(files: File[]): void {
    const extra = files.map((f, i) => ({ key: `f-${Date.now()}-${i}-${f.name}`, name: f.name, size: f.size, file: f }));
    setSources(multi ? [...sources, ...extra] : extra.slice(0, 1));
    setSaved([]);
  }

  function move(i: number, by: number): void {
    const next = [...sources];
    const [x] = next.splice(i, 1);
    next.splice(i + by, 0, x);
    setSources(next);
  }

  async function run(save: boolean): Promise<void> {
    setBusy(save ? "save" : "download");
    setError(null);
    setSaved([]);
    const { op: serverOp, opts } = request(op, o);
    if (o.password) opts.password = o.password;
    const form = new FormData();
    // De server zet eerst de uploads en dan de bestanden uit Bestanden op een rij: bij samenvoegen
    // telt de volgorde, dus daar niet gemengd
    const ordered = used;
    const mixed = ordered.some((s) => s.file) && ordered.some((s) => s.id);
    if (mixed && multi) {
      setError(t("tools.pdf.mixed"));
      setBusy(null);
      return;
    }
    for (const s of ordered) if (s.file) form.append("files", s.file);
    form.append("ids", ordered.filter((s) => s.id).map((s) => s.id).join(","));
    form.append("opts", JSON.stringify(opts));
    form.append("save", save ? "true" : "false");
    try {
      const res = await api.rawRequest(`/api/v1/tools/pdf/${serverOp}`, { method: "POST", body: form });
      if (!res.ok) {
        setError(await errorOf(res));
        return;
      }
      if (save) {
        const body = (await res.json()) as { nodes: FileNode[] };
        setSaved(body.nodes);
        toast(t("tools.pdf.savedToast", { n: body.nodes.length }));
      } else {
        const blob = await res.blob();
        downloadBlob(blob, fileName(res, "resultaat.pdf"));
      }
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  const accept = op === "images" ? ACCEPT_IMG : op === "merge" ? `${ACCEPT_PDF},${ACCEPT_IMG}` : ACCEPT_PDF;
  const needsText = op === "watermark" && !o.text.trim();
  const ready = used.length > 0 && !(op === "merge" && used.length < 2) && !needsText && !(op === "split" && o.mode === "ranges" && !o.spec.trim());
  const rangeHint = pages ? t("tools.pdf.pagesKnown", { n: pages }) : t("tools.pdf.specHint");

  return (
    <>
      <nav className="tools-pdf-ops" aria-label={t("tools.cats.pdf")}>
        {PDF_OPS.map((x) => (
          <Link
            key={x}
            to={`/tools/pdf-${x}${ids ? `?ids=${encodeURIComponent(ids)}` : ""}`}
            aria-current={x === op ? "page" : undefined}
            className={x === op ? "current" : undefined}
          >
            {t(`tools.items.pdf-${x}.name` as MessageKey)}
          </Link>
        ))}
      </nav>

      <section className="tools-pdf-sources" aria-labelledby="pdf-sources">
        <h3 id="pdf-sources">{multi ? t("tools.pdf.sourcesMany") : t("tools.pdf.sourceOne")}</h3>
        {sources.length ? (
          <ol className="tools-pdf-list">
            {(multi ? sources : sources.slice(0, 1)).map((s, i) => (
              <li key={s.key}>
                <Icon name={s.id ? "file" : "upload"} size={16} />
                <span className="tools-pdf-name">{s.name}</span>
                <span className="muted">
                  {fmt.bytes(s.size)}
                  {s.id ? ` · ${t("tools.pdf.fromFiles")}` : ""}
                </span>
                {multi && (
                  <>
                    <IconButton icon="chevron-up" label={t("tools.shortcuts.up")} disabled={i === 0} onClick={() => move(i, -1)} />
                    <IconButton icon="chevron-down" label={t("tools.shortcuts.down")} disabled={i === sources.length - 1} onClick={() => move(i, 1)} />
                  </>
                )}
                <IconButton icon="close" label={t("tools.shortcuts.remove")} onClick={() => setSources(sources.filter((x) => x.key !== s.key))} />
              </li>
            ))}
          </ol>
        ) : (
          <p className="muted">{t("tools.pdf.noSources")}</p>
        )}
        <Row>
          <MultiFileButton label={multi ? t("tools.pdf.addFiles") : t("tools.pdf.chooseFile")} accept={accept} multiple={multi} onFiles={addFiles} />
          {ids && (
            <Button variant="ghost" icon="close" onClick={() => navigate(`/tools/pdf-${op}`)}>
              {t("tools.pdf.clearFiles")}
            </Button>
          )}
        </Row>
        {pages !== null && <p className="muted">{t("tools.pdf.pagesKnown", { n: pages })}</p>}
      </section>

      <section className="tools-pdf-opts" aria-label={t("tools.pdf.options")}>
        {(op === "pages" || op === "remove") && (
          <TextBox
            label={op === "pages" ? t("tools.pdf.specKeep") : t("tools.pdf.specRemove")}
            value={o.spec}
            onChange={(v) => set({ spec: v })}
            rows={1}
            placeholder={op === "pages" ? "1-3, 5, 8-" : "2, 4-6"}
          />
        )}
        {(op === "pages" || op === "remove" || op === "rotate" || op === "to_images") && <p className="muted">{rangeHint}</p>}
        {op === "split" && (
          <>
            <Row>
              <Pick
                label={t("tools.pdf.splitMode")}
                value={o.mode}
                options={[
                  ["each", t("tools.pdf.splitEach")],
                  ["every", t("tools.pdf.splitEvery")],
                  ["ranges", t("tools.pdf.splitRanges")],
                ]}
                onChange={(v) => set({ mode: v })}
              />
              {o.mode === "every" && <NumberInput label={t("tools.pdf.splitN")} value={o.n} min={1} max={1000} onChange={(v) => set({ n: v })} />}
            </Row>
            {o.mode === "ranges" && (
              <TextBox label={t("tools.pdf.splitSpec")} value={o.spec} onChange={(v) => set({ spec: v })} rows={1} placeholder="1-3, 4-10, 11-" />
            )}
          </>
        )}
        {op === "rotate" && (
          <Row>
            <Pick
              label={t("tools.pdf.angle")}
              value={o.angle}
              options={[
                [90, t("tools.pdf.angle90")],
                [180, t("tools.pdf.angle180")],
                [270, t("tools.pdf.angle270")],
              ]}
              onChange={(v) => set({ angle: v })}
            />
            <TextBox label={t("tools.pdf.specWhich")} value={o.spec} onChange={(v) => set({ spec: v })} rows={1} placeholder={t("tools.pdf.all")} />
          </Row>
        )}
        {op === "compress" && (
          <>
            <Row>
              <Pick
                label={t("tools.pdf.level")}
                value={`${o.dpi}-${o.quality}`}
                options={[
                  ["150-80", t("tools.pdf.levelLight")],
                  ["120-70", t("tools.pdf.levelMedium")],
                  ["90-55", t("tools.pdf.levelStrong")],
                ]}
                onChange={(v) => {
                  const [dpi, quality] = v.split("-").map(Number);
                  set({ dpi, quality });
                }}
              />
            </Row>
            <p className="muted">{t("tools.pdf.compressNote")}</p>
          </>
        )}
        {op === "images" && (
          <Row>
            <Pick
              label={t("tools.pdf.paper")}
              value={o.paper}
              options={[
                ["a4", "A4"],
                ["letter", "Letter"],
                ["fit", t("tools.pdf.paperFit")],
              ]}
              onChange={(v) => set({ paper: v })}
            />
            {o.paper !== "fit" && (
              <>
                <NumberInput label={t("tools.pdf.margin")} value={o.margin} min={0} max={50} onChange={(v) => set({ margin: v })} />
                <Check label={t("tools.pdf.landscape")} checked={o.landscape} onChange={(v) => set({ landscape: v })} />
              </>
            )}
          </Row>
        )}
        {op === "to_images" && (
          <Row>
            <Pick
              label={t("tools.pdf.format")}
              value={o.format}
              options={[
                ["png", "PNG"],
                ["jpg", "JPG"],
              ]}
              onChange={(v) => set({ format: v })}
            />
            <Pick
              label={t("tools.pdf.dpi")}
              value={o.dpi}
              options={[
                [72, "72"],
                [150, "150"],
                [300, "300"],
              ]}
              onChange={(v) => set({ dpi: v })}
            />
            <TextBox label={t("tools.pdf.specWhich")} value={o.spec} onChange={(v) => set({ spec: v })} rows={1} placeholder={t("tools.pdf.all")} />
          </Row>
        )}
        {(op === "numbers" || op === "watermark") && (
          <>
            <TextBox label={op === "numbers" ? t("tools.pdf.numberText") : t("tools.pdf.watermarkText")} value={o.text} onChange={(v) => set({ text: v })} rows={1} mono={false} />
            {op === "numbers" && <p className="muted">{t("tools.pdf.numberHint")}</p>}
            <Row>
              <Pick
                label={t("tools.pdf.position")}
                value={o.position}
                options={(["bottom-center", "bottom-right", "bottom-left", "top-center", "top-right", "top-left", "center"] as const).map(
                  (p) => [p, t(`tools.pdf.pos.${p}` as MessageKey)] as const,
                )}
                onChange={(v) => set({ position: v })}
              />
              <NumberInput label={t("tools.pdf.fontSize")} value={o.size} min={6} max={200} onChange={(v) => set({ size: v })} />
              {op === "numbers" ? (
                <NumberInput label={t("tools.pdf.startAt")} value={o.start} min={0} max={100000} onChange={(v) => set({ start: v })} />
              ) : (
                <NumberInput label={t("tools.pdf.opacity")} value={o.opacity} min={5} max={100} onChange={(v) => set({ opacity: v })} />
              )}
            </Row>
          </>
        )}
        {op !== "images" && (
          <TextBox
            label={op === "unlock" ? t("tools.pdf.password") : t("tools.pdf.passwordIf")}
            value={o.password}
            onChange={(v) => set({ password: v })}
            rows={1}
          />
        )}
      </section>

      <Row>
        <Button variant="primary" icon="download" busy={busy === "download"} disabled={!ready || busy !== null} onClick={() => void run(false)}>
          {t("tools.pdf.download")}
        </Button>
        {fromFiles && (
          <Button icon="folder" busy={busy === "save"} disabled={!ready || busy !== null} onClick={() => void run(true)}>
            {t("tools.pdf.save")}
          </Button>
        )}
      </Row>
      {busy && <p className="muted">{t("tools.pdf.busy")}</p>}
      {error && <p role="alert">{error}</p>}
      {saved.length > 0 && (
        <ul className="tools-pdf-saved">
          {saved.map((n) => (
            <li key={n.id}>
              <Link to={nodeHref(n)}>{n.name}</Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function MultiFileButton({
  label,
  accept,
  multiple,
  onFiles,
}: {
  label: string;
  accept: string;
  multiple: boolean;
  onFiles(f: File[]): void;
}): JSX.Element {
  // FileButton uit parts kiest er één; hier kunnen het er meer zijn
  const id = useId();
  if (!multiple) return <FileButton label={label} accept={accept} onFile={(f) => onFiles([f])} />;
  return (
    <span className="tools-file">
      <input
        id={id}
        type="file"
        multiple
        accept={accept}
        className="tools-offscreen"
        onChange={(e) => {
          const files = [...(e.target.files ?? [])];
          if (files.length) onFiles(files);
          e.target.value = "";
        }}
      />
      <label htmlFor={id} className="btn">
        {label}
      </label>
    </span>
  );
}

export const PdfMerge = () => <PdfTool op="merge" />;
export const PdfSplit = () => <PdfTool op="split" />;
export const PdfPages = () => <PdfTool op="pages" />;
export const PdfRemove = () => <PdfTool op="remove" />;
export const PdfRotate = () => <PdfTool op="rotate" />;
export const PdfCompress = () => <PdfTool op="compress" />;
export const PdfImages = () => <PdfTool op="images" />;
export const PdfToImages = () => <PdfTool op="to_images" />;
export const PdfNumbers = () => <PdfTool op="numbers" />;
export const PdfWatermark = () => <PdfTool op="watermark" />;
export const PdfUnlock = () => <PdfTool op="unlock" />;
export const PdfText = () => <PdfTool op="text" />;
