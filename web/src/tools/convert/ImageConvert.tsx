// Afbeeldingen omzetten en bewerken (fase 10, eerste stuk): formaat, kleiner maken, draaien,
// spiegelen, bijsnijden, zwart-wit, helderheid en contrast, metadata of alleen de plaats weg. Uit Bestanden (?ids=) per bestand, met voortgang:
// naast het origineel of als nieuwe versie; van je computer als download.

import { type JSX, useEffect, useMemo, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { whenFree } from "../busy";
import { errorText, type MessageKey, t } from "../../i18n";
import { Link, nodeHref } from "../../links";
import { useLocation } from "../../router";
import { Thumb, usePreviews } from "../../Thumb";
import { Button, IconButton } from "../../ui/Button";
import { Check, downloadBlob, FileButton, FilePicker, LocalThumb, NumberInput, Pick, Row, TextBox } from "../parts";
import { type Crop, CropBox, FULL } from "./CropBox";
import { loadPresets, type Preset, presetName, storePresets, withoutPreset, withPreset } from "./presets";

type Format = "" | "jpg" | "png" | "webp" | "avif" | "jxl" | "heic" | "gif" | "bmp" | "tiff" | "ico" | "icns" | "jp2" | "tga" | "qoi" | "ppm" | "pdf";
type Strip = "" | "gps" | "all";
type Mode = "copy" | "replace";
type Aspect = "" | "free" | "1:1" | "4:3" | "3:4" | "3:2" | "2:3" | "16:9" | "9:16";
const ASPECTS = ["1:1", "4:3", "3:4", "3:2", "2:3", "16:9", "9:16"] as const;

interface Opts {
  format: Format;
  quality: number;
  max_side: number;
  rotate: 0 | 90 | 180 | 270;
  /** Scheefstand rechtzetten in graden (-45 tot 45) */
  straighten: number;
  /** Kleurtemperatuur, -100 (kouder) tot 100 (warmer) */
  warmth: number;
  flip: "" | "h" | "v";
  strip: Strip;
  aspect: Aspect;
  crop: Crop;
  gray: boolean;
  sepia: boolean;
  invert: boolean;
  /** Vervagen en pixeleren, in % van de korte kant (0 = niet) */
  blur: number;
  pixelate: number;
  brightness: number;
  contrast: number;
  sharpness: number;
  /** Verzadiging in % (100 = gelijk, 0 = grijs) */
  saturation: number;
  /** Ruis verminderen, 0 tot 3 */
  denoise: number;
  /** Hoeken donkerder, 0 tot 100 */
  vignette: number;
  /** Gamma in % (100 = gelijk) */
  gamma: number;
  /** Posteriseren: bits per kleur (0 = niet) */
  posterize: number;
  effect: "" | "emboss" | "contour" | "edges" | "sketch";
  /** Eén kleur behouden, de rest grijs */
  keepOn: boolean;
  keepColor: string;
  keepTol: number;
  fit: "" | "crop" | "pad" | "stretch";
  w: number;
  h: number;
  markText: string;
  markPos: string;
  markSize: number;
  markOpacity: number;
  /** Hooguit zoveel KB (0 = geen grens) */
  targetKb: number;
  /** Kader in % van de korte kant (0 = geen) */
  borderSize: number;
  borderColor: string;
  auto: boolean;
  transpOn: boolean;
  transpColor: string;
  transpTol: number;
  /** Rond bijsnijden (profielfoto) */
  round: boolean;
  /** De opnamedatum verschuiven (de camera stond verkeerd) */
  shiftDays: number;
  shiftHours: number;
  shiftMinutes: number;
  /** Logo erop (het bestand zelf staat apart, niet in de opties) */
  logoPos: string;
  logoSize: number;
  logoOpacity: number;
}

const START: Opts = { format: "", quality: 85, max_side: 0, rotate: 0, straighten: 0, warmth: 0, flip: "", strip: "", aspect: "", crop: FULL, gray: false, sepia: false, invert: false, blur: 0, pixelate: 0, brightness: 100, contrast: 100, sharpness: 100, saturation: 100, denoise: 0, vignette: 0, gamma: 100, posterize: 0, effect: "", keepOn: false, keepColor: "#ff0000", keepTol: 30, fit: "", w: 1080, h: 1080, markText: "", markPos: "bottom-right", markSize: 5, markOpacity: 60, targetKb: 0, borderSize: 0, borderColor: "#ffffff", auto: false, transpOn: false, transpColor: "#ffffff", transpTol: 10, round: false, shiftDays: 0, shiftHours: 0, shiftMinutes: 0, logoPos: "bottom-right", logoSize: 20, logoOpacity: 80 };

/** Eigen voorinstellingen: wat afwijkt van START, zonder het bijsnijvak (dat hoort bij één foto). */
export function presetOpts(o: Opts): Partial<Opts> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(o)) {
    if (k !== "crop" && v !== (START as unknown as Record<string, unknown>)[k]) out[k] = v;
  }
  return out as Partial<Opts>;
}

const PRESETS: readonly { key: string; opts: Partial<Opts> }[] = [
  { key: "heic", opts: { format: "jpg", quality: 90, fit: "", max_side: 0, strip: "" } },
  { key: "small", opts: { format: "jpg", quality: 80, fit: "", max_side: 1600, strip: "gps" } },
  { key: "noGps", opts: { format: "", strip: "gps", fit: "", max_side: 0 } },
  { key: "noMeta", opts: { format: "", strip: "all", fit: "", max_side: 0 } },
  { key: "gray", opts: { gray: true } },
  { key: "web", opts: { format: "webp", quality: 80, fit: "", max_side: 2048, strip: "all" } },
];

const IMAGE = /\.(jpe?g|png|webp|avif|gif|bmp|tiff?|heic|heif|ico)$/i;

interface Item {
  key: string;
  name: string;
  id?: string;
  file?: File;
  state: "wait" | "busy" | "done" | "error";
  error?: string;
  result?: FileNode;
  /** Uit Bestanden: het bestand zelf (voor de thumbnail) */
  node?: FileNode;
}

function fileName(res: Response, fallback: string): string {
  const star = /filename\*=UTF-8''([^;]+)/i.exec(res.headers.get("Content-Disposition") ?? "");
  return star ? decodeURIComponent(star[1]) : fallback;
}

/** De verschuiving van de opnamedatum in minuten. */
export function shiftMinutes(o: Pick<Opts, "shiftDays" | "shiftHours" | "shiftMinutes">): number {
  return o.shiftDays * 1440 + o.shiftHours * 60 + o.shiftMinutes;
}

const ACCEPT_LOGO = "image/png,image/webp,image/jpeg,.png,.webp,.jpg,.jpeg";

/** Hoogstens zo groot is het voorbeeld (px, langste kant) */
export const SAMPLE_SIDE = 480;

/** De opts voor een klein voorbeeld (punt 131): dezelfde bewerkingen, maar klein, zonder
 * doelgrootte en in een formaat dat de browser kan tonen. */
export function samplePayload(json: string): string {
  const out = JSON.parse(json) as Record<string, unknown>;
  const side = typeof out.max_side === "number" && out.max_side > 0 ? out.max_side : SAMPLE_SIDE;
  out.max_side = Math.min(side, SAMPLE_SIDE);
  delete out.target_kb;
  if (!["", "jpg", "png", "webp", "gif"].includes(String(out.format))) out.format = "png";
  return JSON.stringify(out);
}

function payload(o: Opts, logo = false): string {
  const out: Record<string, unknown> = { format: o.format, rotate: o.rotate, flip: o.flip, strip: o.strip };
  if (o.fit) out.size = { w: o.w, h: o.h, fit: o.fit };
  else if (o.max_side > 0) out.max_side = o.max_side;
  if (o.straighten) out.straighten = o.straighten;
  if (o.auto) out.auto = true;
  if (o.warmth) out.warmth = o.warmth;
  if (o.gray) out.gray = true;
  if (o.sepia) out.sepia = true;
  if (o.invert) out.invert = true;
  if (o.blur) out.blur = o.blur;
  if (o.pixelate) out.pixelate = o.pixelate;
  if (o.denoise) out.denoise = o.denoise;
  if (o.vignette) out.vignette = o.vignette;
  if (o.gamma !== 100) out.gamma = o.gamma;
  if (o.posterize) out.posterize = o.posterize;
  if (o.effect) out.effect = o.effect;
  if (o.keepOn) out.keep_color = { color: o.keepColor, tolerance: o.keepTol };
  if (o.markText.trim()) out.mark = { text: o.markText.trim(), position: o.markPos, size: o.markSize, opacity: o.markOpacity };
  if (o.borderSize > 0) out.border = { size: o.borderSize, color: o.borderColor };
  if (o.transpOn) out.transparent = { color: o.transpColor, tolerance: o.transpTol };
  if (o.round) out.round = true;
  if (logo) out.logo = { position: o.logoPos, size: o.logoSize, opacity: o.logoOpacity };
  const shift = shiftMinutes(o);
  if (shift && o.strip !== "all") out.shift_date = shift;
  for (const key of ["brightness", "contrast", "sharpness", "saturation"] as const) if (o[key] !== 100) out[key] = o[key];
  if (o.aspect === "free" && (o.crop.w < 1 || o.crop.h < 1)) out.crop = o.crop;
  else if (o.aspect && o.aspect !== "free") out.aspect = o.aspect;
  if (["jpg", "webp", "avif", "jxl", "heic", "jp2"].includes(o.format) || (o.format === "" && o.quality !== 85)) out.quality = o.quality;
  if (o.targetKb > 0 && ["jpg", "webp", "avif", ""].includes(o.format)) out.target_kb = o.targetKb;
  return JSON.stringify(out);
}

export function ImageConvert(): JSX.Element {
  const { query } = useLocation();
  const ids = query.get("ids") ?? "";
  const [items, setItems] = useState<Item[]>([]);
  const [o, setO] = useState<Opts>(START);
  const [logo, setLogo] = useState<File | null>(null);
  const [mode, setMode] = useState<Mode>("copy");
  const [running, setRunning] = useState(false);
  const set = (p: Partial<Opts>) => setO({ ...o, ...p });
  const [mine, setMine] = useState<Preset<Opts>[]>(() => loadPresets(START, ["crop"]));
  const [newName, setNewName] = useState("");
  function keepMine(next: Preset<Opts>[]): void {
    setMine(next);
    storePresets(next);
  }
  const [preview, setPreview] = useState<string | null>(null);
  const [sample, setSample] = useState<string | null>(null);
  const [sampling, setSampling] = useState(false);
  const [sampleError, setSampleError] = useState<string | null>(null);
  useEffect(() => () => void (sample && URL.revokeObjectURL(sample)), [sample]);

  /** Een klein voorbeeld van de eerste afbeelding met de huidige instellingen (punt 131) */
  async function makeSample(): Promise<void> {
    const it = items[0];
    if (!it) return;
    setSampling(true);
    setSampleError(null);
    const form = new FormData();
    if (it.file) form.append("file", it.file);
    if (it.id) form.append("id", it.id);
    form.append("opts", samplePayload(payload(o, !!logo)));
    if (logo) form.append("logo", logo);
    form.append("mode", "download");
    try {
      const res = await whenFree(() => api.rawRequest("/api/v1/tools/convert/image", { method: "POST", body: form }));
      setSample(URL.createObjectURL(await res.blob()));
    } catch (e) {
      setSampleError(errorText(e));
    } finally {
      setSampling(false);
    }
  }
  const only = items.length === 1 ? items[0] : null;

  useEffect(() => {
    let live = true;
    const list = ids.split(",").filter(Boolean).slice(0, 500);
    Promise.all(list.map((id) => api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(id)}`).catch(() => null))).then((nodes) => {
      if (!live) return;
      setItems(
        nodes
          .filter((n): n is FileNode => !!n && n.kind === "file" && IMAGE.test(n.name))
          .map((n) => ({ key: n.id, name: n.name, id: n.id, node: n, state: "wait" })),
      );
    });
    return () => {
      live = false;
    };
  }, [ids]);

  // Voorbeeld voor vrij bijsnijden: alleen bij één afbeelding (elk beeld heeft een eigen vak)
  useEffect(() => {
    setPreview(null);
    if (o.aspect !== "free" || !only) return;
    if (only.file) {
      const url = URL.createObjectURL(only.file);
      setPreview(url);
      return () => URL.revokeObjectURL(url);
    }
    let live = true;
    if (only.id)
      api
        .downloadUrl(only.id, true)
        .then((url) => live && setPreview(url))
        .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [o.aspect, only?.key]);

  const cloud = items.some((i) => i.id);
  const nodes = useMemo(() => items.flatMap((i) => (i.node ? [i.node] : [])), [items]);
  const previews = usePreviews(nodes);
  const done = items.filter((i) => i.state === "done").length;
  const failed = items.filter((i) => i.state === "error").length;
  const replaceBlocked = mode === "replace" && o.format !== "";
  const freeBlocked = o.aspect === "free" && items.length > 1;

  async function runAll(): Promise<void> {
    setRunning(true);
    let list: Item[] = items.map((i) => ({ ...i, state: "wait", error: undefined, result: undefined }));
    setItems(list);
    for (let k = 0; k < list.length; k++) {
      const it = list[k];
      list = list.map((x, j) => (j === k ? { ...x, state: "busy" } : x));
      setItems(list);
      const form = new FormData();
      if (it.file) form.append("file", it.file);
      if (it.id) form.append("id", it.id);
      form.append("opts", payload(o, !!logo));
      if (logo) form.append("logo", logo);
      form.append("mode", it.id ? mode : "download");
      let next: Item;
      try {
        const res = await whenFree(() => api.rawRequest("/api/v1/tools/convert/image", { method: "POST", body: form }));
        if (!res.ok) {
          next = { ...it, state: "error", error: errorText(errorFromBody(res.status, await res.json().catch(() => null))) };
        } else if (it.id) {
          next = { ...it, state: "done", result: (await res.json()) as FileNode };
        } else {
          downloadBlob(await res.blob(), fileName(res, it.name));
          next = { ...it, state: "done" };
        }
      } catch (e) {
        next = { ...it, state: "error", error: errorText(e) };
      }
      list = list.map((x, j) => (j === k ? next : x));
      setItems(list);
    }
    setRunning(false);
  }

  return (
    <>
      <div className="tools-pdf-ops" role="group" aria-label={t("tools.convert.presets")}>
        {PRESETS.map((p) => (
          <button key={p.key} type="button" className="tools-chip" onClick={() => set(p.opts)}>
            {t(`tools.convert.preset.${p.key}` as MessageKey)}
          </button>
        ))}
        {mine.map((p) => (
          <span key={p.name} className="tools-chip-own">
            <button type="button" className="tools-chip" onClick={() => setO({ ...START, crop: o.crop, ...p.opts })}>
              {p.name}
            </button>
            <IconButton icon="close" label={t("tools.convert.presetRemove", { name: p.name })} onClick={() => keepMine(withoutPreset(mine, p.name))} />
          </span>
        ))}
      </div>
      <details className="tools-preset-save">
        <summary>{t("tools.convert.presetSave")}</summary>
        <Row>
          <TextBox label={t("tools.convert.presetName")} value={newName} onChange={setNewName} rows={1} mono={false} />
          <Button
            disabled={!presetName(newName)}
            onClick={() => {
              keepMine(withPreset(mine, newName, presetOpts(o)));
              setNewName("");
            }}
          >
            {t("tools.convert.presetSaveButton")}
          </Button>
        </Row>
        <p className="muted">{t("tools.convert.presetHint")}</p>
      </details>

      <section className="tools-pdf-sources" aria-labelledby="conv-src">
        <h3 id="conv-src">{t("tools.pdf.sourcesMany")}</h3>
        {items.length ? (
          <ol className="tools-pdf-list">
            {items.map((it) => (
              <li key={it.key}>
                {it.file ? <LocalThumb file={it.file} /> : it.node ? <Thumb node={it.node} preview={previews[it.node.id]} /> : null}
                <span className="tools-pdf-name">{it.name}</span>
                <span className={it.state === "error" ? "tools-bad" : it.state === "done" ? "tools-ok" : "muted"}>
                  {t(`tools.convert.state.${it.state}`)}
                  {it.error ? `: ${it.error}` : ""}
                </span>
                {it.result && <Link to={nodeHref(it.result)}>{it.result.name}</Link>}
              </li>
            ))}
          </ol>
        ) : (
          <p className="muted">{t("tools.convert.noSources")}</p>
        )}
        <Row>
          <LocalFiles
            onFiles={(files) =>
              setItems([...items.filter((i) => i.id || i.state === "wait"), ...files.map((f, i) => ({ key: `f-${Date.now()}-${i}`, name: f.name, file: f, state: "wait" as const }))])
            }
          />
          {items.length > 0 && (
            <Button variant="ghost" icon="close" disabled={running} onClick={() => setItems([])}>
              {t("tools.clear")}
            </Button>
          )}
        </Row>
      </section>

      <section className="tools-pdf-opts" aria-label={t("tools.pdf.options")}>
        <Row>
          <Pick
            label={t("tools.pdf.format")}
            value={o.format}
            options={[
              ["", t("tools.convert.same")],
              ["jpg", "JPG"],
              ["png", "PNG"],
              ["webp", "WebP"],
              ["avif", "AVIF"],
              ["jxl", "JPEG XL"],
              ["heic", "HEIC"],
              ["gif", "GIF"],
              ["bmp", "BMP"],
              ["tiff", "TIFF"],
              ["ico", "ICO"],
              ["icns", "ICNS (macOS)"],
              ["jp2", "JPEG 2000"],
              ["tga", "TGA"],
              ["qoi", "QOI"],
              ["ppm", "PPM"],
              ["pdf", "PDF"],
            ]}
            onChange={(v) => set({ format: v })}
          />
          {(o.format === "jpg" || o.format === "webp" || o.format === "avif" || o.format === "") && (
            <>
              <NumberInput label={t("tools.convert.quality")} value={o.quality} min={10} max={100} onChange={(v) => set({ quality: v })} />
              <NumberInput label={t("tools.convert.targetKb")} value={o.targetKb} min={0} max={100000} onChange={(v) => set({ targetKb: v })} />
            </>
          )}
          {(o.format === "jxl" || o.format === "heic" || o.format === "jp2") && (
            <NumberInput label={t("tools.convert.quality")} value={o.quality} min={10} max={100} onChange={(v) => set({ quality: v })} />
          )}
          <Pick
            label={t("tools.convert.size")}
            value={o.fit}
            options={[
              ["", t("tools.convert.sizeMax")],
              ["crop", t("tools.convert.fitCrop")],
              ["pad", t("tools.convert.fitPad")],
              ["stretch", t("tools.convert.fitStretch")],
            ]}
            onChange={(v) => set({ fit: v })}
          />
          {o.fit ? (
            <>
              <NumberInput label={t("tools.convert.width")} value={o.w} min={1} max={20000} onChange={(v) => set({ w: v })} />
              <NumberInput label={t("tools.convert.height")} value={o.h} min={1} max={20000} onChange={(v) => set({ h: v })} />
            </>
          ) : (
            <NumberInput label={t("tools.convert.maxSide")} value={o.max_side} min={0} max={20000} onChange={(v) => set({ max_side: v })} />
          )}
        </Row>
        <p className="muted">{o.fit ? t("tools.convert.sizeHint") : t("tools.convert.maxSideHint")}</p>
        <Row>
          <Pick
            label={t("tools.pdf.angle")}
            value={o.rotate}
            options={[
              [0, t("tools.convert.noRotate")],
              [90, t("tools.pdf.angle90")],
              [180, t("tools.pdf.angle180")],
              [270, t("tools.pdf.angle270")],
            ]}
            onChange={(v) => set({ rotate: v })}
          />
          <Pick
            label={t("tools.convert.flip")}
            value={o.flip}
            options={[
              ["", t("tools.convert.noFlip")],
              ["h", t("tools.convert.flipH")],
              ["v", t("tools.convert.flipV")],
            ]}
            onChange={(v) => set({ flip: v })}
          />
          <NumberInput label={t("tools.convert.straighten")} value={o.straighten} min={-45} max={45} onChange={(v) => set({ straighten: v })} />
          <Pick
            label={t("tools.convert.meta")}
            value={o.strip}
            options={[
              ["", t("tools.convert.keepMeta")],
              ["gps", t("tools.convert.stripGps")],
              ["all", t("tools.convert.stripAll")],
            ]}
            onChange={(v) => set({ strip: v })}
          />
        </Row>
        {o.strip !== "all" && (
          <fieldset className="tools-fieldset">
            <legend>{t("tools.convert.shiftDate")}</legend>
            <Row>
              <NumberInput label={t("tools.convert.shiftDays")} value={o.shiftDays} min={-36500} max={36500} onChange={(v) => set({ shiftDays: v })} />
              <NumberInput label={t("tools.convert.shiftHours")} value={o.shiftHours} min={-999} max={999} onChange={(v) => set({ shiftHours: v })} />
              <NumberInput label={t("tools.convert.shiftMins")} value={o.shiftMinutes} min={-999} max={999} onChange={(v) => set({ shiftMinutes: v })} />
            </Row>
            <p className="muted">{t("tools.convert.shiftHint")}</p>
          </fieldset>
        )}
        <Row>
          <Check label={t("tools.convert.auto")} checked={o.auto} onChange={(v) => set({ auto: v })} />
          <Check label={t("tools.convert.gray")} checked={o.gray} onChange={(v) => set({ gray: v })} />
          <Check label={t("tools.convert.sepia")} checked={o.sepia} onChange={(v) => set({ sepia: v })} />
          <Check label={t("tools.convert.invert")} checked={o.invert} onChange={(v) => set({ invert: v })} />
          <Check label={t("tools.convert.round")} checked={o.round} onChange={(v) => set({ round: v })} />
          <NumberInput label={t("tools.convert.brightness")} value={o.brightness} min={0} max={300} onChange={(v) => set({ brightness: v })} />
          <NumberInput label={t("tools.convert.contrast")} value={o.contrast} min={0} max={300} onChange={(v) => set({ contrast: v })} />
          <NumberInput label={t("tools.convert.sharpness")} value={o.sharpness} min={0} max={300} onChange={(v) => set({ sharpness: v })} />
          <NumberInput label={t("tools.convert.saturation")} value={o.saturation} min={0} max={300} onChange={(v) => set({ saturation: v })} />
          <NumberInput label={t("tools.convert.denoise")} value={o.denoise} min={0} max={3} onChange={(v) => set({ denoise: v })} />
          <NumberInput label={t("tools.convert.vignette")} value={o.vignette} min={0} max={100} onChange={(v) => set({ vignette: v })} />
          <NumberInput label={t("tools.convert.gamma")} value={o.gamma} min={20} max={500} onChange={(v) => set({ gamma: v })} />
          <NumberInput label={t("tools.convert.posterize")} value={o.posterize} min={0} max={7} onChange={(v) => set({ posterize: v })} />
          <Pick
            label={t("tools.convert.effect")}
            value={o.effect}
            options={(["", "emboss", "contour", "edges", "sketch"] as const).map((e) => [e, t(`tools.convert.effects.${e || "none"}`)] as const)}
            onChange={(v) => set({ effect: v })}
          />
          <NumberInput label={t("tools.convert.blur")} value={o.blur} min={0} max={10} onChange={(v) => set({ blur: v })} />
          <NumberInput label={t("tools.convert.warmth")} value={o.warmth} min={-100} max={100} onChange={(v) => set({ warmth: v })} />
          <NumberInput label={t("tools.convert.pixelate")} value={o.pixelate} min={0} max={20} onChange={(v) => set({ pixelate: v })} />
        </Row>
        {o.round && !["png", "webp", "avif", "gif"].includes(o.format) && <p className="muted">{t("tools.convert.roundHint")}</p>}
        <p className="muted">{t("tools.convert.adjustHint")}</p>
        <TextBox label={t("tools.convert.markText")} value={o.markText} onChange={(v) => set({ markText: v.slice(0, 200) })} rows={1} mono={false} placeholder="© 2026" />
        {o.markText.trim() && (
          <Row>
            <Pick
              label={t("tools.pdf.position")}
              value={o.markPos}
              options={(["bottom-right", "bottom-left", "bottom-center", "top-right", "top-left", "top-center", "center", "tile"] as const).map(
                (p) => [p, t(`tools.convert.markPos.${p}` as MessageKey)] as const,
              )}
              onChange={(v) => set({ markPos: v })}
            />
            <NumberInput label={t("tools.convert.markSize")} value={o.markSize} min={1} max={50} onChange={(v) => set({ markSize: v })} />
            <NumberInput label={t("tools.pdf.opacity")} value={o.markOpacity} min={5} max={100} onChange={(v) => set({ markOpacity: v })} />
          </Row>
        )}
        <Row>
          <FileButton label={logo ? t("tools.convert.logoOther") : t("tools.convert.logoPick")} accept={ACCEPT_LOGO} onFile={setLogo} />
          {logo && (
            <>
              <span className="muted">{logo.name}</span>
              <Button variant="ghost" onClick={() => setLogo(null)}>
                {t("tools.convert.logoRemove")}
              </Button>
            </>
          )}
        </Row>
        {logo && (
          <Row>
            <Pick
              label={t("tools.convert.logoPos")}
              value={o.logoPos}
              options={(["bottom-right", "bottom-left", "bottom-center", "top-right", "top-left", "top-center", "center"] as const).map(
                (p) => [p, t(`tools.convert.markPos.${p}` as MessageKey)] as const,
              )}
              onChange={(v) => set({ logoPos: v })}
            />
            <NumberInput label={t("tools.convert.logoSize")} value={o.logoSize} min={5} max={80} onChange={(v) => set({ logoSize: v })} />
            <NumberInput label={t("tools.convert.logoOpacity")} value={o.logoOpacity} min={5} max={100} onChange={(v) => set({ logoOpacity: v })} />
          </Row>
        )}
        <Row>
          <Check label={t("tools.convert.transparent")} checked={o.transpOn} onChange={(v) => set({ transpOn: v })} />
          {o.transpOn && (
            <>
              <label className="tools-pick">
                {t("tools.convert.transparentColor")}
                <input type="color" value={o.transpColor} onChange={(e) => set({ transpColor: e.target.value })} />
              </label>
              <NumberInput label={t("tools.convert.transparentTol")} value={o.transpTol} min={0} max={100} onChange={(v) => set({ transpTol: v })} />
            </>
          )}
        </Row>
        <Row>
          <Check label={t("tools.convert.keepColor")} checked={o.keepOn} onChange={(v) => set({ keepOn: v })} />
          {o.keepOn && (
            <>
              <label className="tools-pick">
                {t("tools.convert.keepColorWhich")}
                <input type="color" value={o.keepColor} onChange={(e) => set({ keepColor: e.target.value })} />
              </label>
              <NumberInput label={t("tools.convert.keepColorTol")} value={o.keepTol} min={1} max={90} onChange={(v) => set({ keepTol: v })} />
            </>
          )}
        </Row>
        {o.transpOn && ["jpg", "bmp", "pdf"].includes(o.format) && <p className="muted">{t("tools.convert.transparentHint")}</p>}
        <Row>
          <NumberInput label={t("tools.convert.borderSize")} value={o.borderSize} min={0} max={25} onChange={(v) => set({ borderSize: v })} />
          {o.borderSize > 0 && (
            <label className="tools-pick">
              {t("tools.convert.borderColor")}
              <input type="color" value={o.borderColor} onChange={(e) => set({ borderColor: e.target.value })} />
            </label>
          )}
        </Row>
        <Row>
          <Pick
            label={t("tools.crop.label")}
            value={o.aspect}
            options={[["", t("tools.crop.none")], ["free", t("tools.crop.free")], ...ASPECTS.map((a) => [a, t("tools.crop.middle", { ratio: a })] as const)]}
            onChange={(v) => set({ aspect: v, crop: FULL })}
          />
        </Row>
        {o.aspect === "free" &&
          (freeBlocked ? (
            <p className="tools-bad">{t("tools.crop.oneOnly")}</p>
          ) : only ? (
            <CropBox src={preview} value={o.crop} onChange={(crop) => set({ crop })} />
          ) : null)}
        {cloud && (
          <Row>
            <Check label={t("tools.convert.replace")} checked={mode === "replace"} onChange={(v) => setMode(v ? "replace" : "copy")} />
          </Row>
        )}
        {cloud && <p className={replaceBlocked ? "tools-bad" : "muted"}>{mode === "replace" ? t("tools.convert.replaceHint") : t("tools.convert.copyHint")}</p>}
      </section>

      <Row>
        <Button variant="primary" busy={running} disabled={!items.length || running || replaceBlocked || freeBlocked} onClick={() => void runAll()}>
          {t("tools.convert.go")}
        </Button>
        <Button variant="ghost" busy={sampling} disabled={!items.length || sampling || running} onClick={() => void makeSample()}>
          {t("tools.convert.sample")}
        </Button>
        {(running || done + failed > 0) && (
          <span aria-live="polite">
            {t("tools.convert.progress", { done, total: items.length })}
            {failed > 0 && ` · ${t("tools.convert.failed", { n: failed })}`}
          </span>
        )}
      </Row>
      {sampleError && <p role="alert">{sampleError}</p>}
      {sample && (
        <figure className="tools-sample">
          <img src={sample} alt={t("tools.convert.sampleAlt")} />
          <figcaption className="muted">{t("tools.convert.sampleHint")}</figcaption>
        </figure>
      )}
      {running && <progress className="tools-progress" max={items.length} value={done + failed} />}
    </>
  );
}

function LocalFiles({ onFiles }: { onFiles(f: File[]): void }): JSX.Element {
  return <FilePicker label={t("tools.pdf.addFiles")} accept="image/*,.heic,.heif,.jxl,.jp2,.tga,.qoi,.ppm,.icns" multiple paste onFiles={onFiles} />;
}
