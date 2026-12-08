// /qr (plugin qr-codes, docs/qr.md): een QR-code-generator. Kies de soort (link, wifi, contact,
// ...), vul in, kies kleuren, stijl en een logo; bewaren als SVG of PNG (tot 4096 px) op de pc of
// in Bestanden. De server geeft alleen de modules (POST /api/v1/qr-codes/matrix).
import { type JSX, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import type { RouteProps } from "../router";
import { askSave, SaveHost } from "../tools/cloud";
import { Button } from "../ui/Button";
import { PageTitle } from "../ui/PageTitle";
import { build, type Fields, fileStem, KINDS, type QrKind } from "./content";
import { contrast, DEFAULT_STYLE, type DotStyle, type EyeStyle, type Style, toSvg } from "./render";
import "./qr.css";
import { ToolsTabs } from "../tools/ToolsTabs";

type Ecc = "l" | "m" | "q" | "h";
const ECC_ORDER: readonly Ecc[] = ["l", "m", "q", "h"];

interface Matrix {
  size: number;
  version: number;
  ecc: string;
  rows: string[];
}

/** De velden per soort: [sleutel, invoertype]. "area" = meerdere regels. */
const FIELDS: Record<QrKind, readonly (readonly [string, string])[]> = {
  url: [["url", "url"]],
  text: [["text", "area"]],
  wifi: [
    ["ssid", "text"],
    ["pass", "password"],
  ],
  contact: [
    ["first", "text"],
    ["last", "text"],
    ["org", "text"],
    ["jobtitle", "text"],
    ["mobile", "tel"],
    ["tel", "tel"],
    ["email", "email"],
    ["web", "url"],
    ["street", "text"],
    ["zip", "text"],
    ["city", "text"],
    ["country", "text"],
    ["note", "area"],
  ],
  email: [
    ["to", "email"],
    ["subject", "text"],
    ["body", "area"],
  ],
  sms: [
    ["number", "tel"],
    ["message", "area"],
  ],
  phone: [["number", "tel"]],
  geo: [
    ["lat", "text"],
    ["lon", "text"],
    ["label", "text"],
  ],
  event: [
    ["title", "text"],
    ["start", "datetime-local"],
    ["end", "datetime-local"],
    ["location", "text"],
    ["description", "area"],
  ],
};

const STORE = "qr-codes.style";

function loadStyle(): Style {
  try {
    const s = JSON.parse(localStorage.getItem(STORE) ?? "{}") as Partial<Style>;
    return { ...DEFAULT_STYLE, ...s, logo: "" };
  } catch {
    return DEFAULT_STYLE;
  }
}

/** Een SVG-tekst op een canvas van `px` pixels → PNG. */
async function pngOf(svg: string, px: number): Promise<Blob> {
  const url = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
  try {
    const img = new Image();
    await new Promise<void>((resolve, reject) => {
      img.onload = () => resolve();
      img.onerror = () => reject(new Error("svg"));
      img.src = url;
    });
    const c = document.createElement("canvas");
    c.width = px;
    c.height = px;
    const ctx = c.getContext("2d");
    if (!ctx) throw new Error("canvas");
    ctx.drawImage(img, 0, 0, px, px);
    return await new Promise<Blob>((resolve, reject) => c.toBlob((b) => (b ? resolve(b) : reject(new Error("png"))), "image/png"));
  } finally {
    URL.revokeObjectURL(url);
  }
}

function readDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
}

export default function QrPage(_: RouteProps): JSX.Element {
  const [kind, setKind] = useState<QrKind>("url");
  const [fields, setFields] = useState<Fields>({ sec: "WPA" });
  const [ecc, setEcc] = useState<Ecc>("m");
  const [style, setStyle] = useState<Style>(loadStyle);
  const [px, setPx] = useState(1024);
  const [matrix, setMatrix] = useState<Matrix | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);

  const content = useMemo(() => build(kind, fields), [kind, fields]);
  // Met een logo valt een stuk weg: dan minstens niveau Q (25%) of H (30%)
  const minEcc: Ecc = style.logo ? (style.logoSize > 0.2 ? "h" : "q") : "l";
  const useEcc: Ecc = ECC_ORDER.indexOf(minEcc) > ECC_ORDER.indexOf(ecc) ? minEcc : ecc;

  useEffect(() => {
    const { logo: _logo, ...rest } = style;
    localStorage.setItem(STORE, JSON.stringify(rest));
  }, [style]);

  useEffect(() => {
    if (!content) {
      setMatrix(null);
      setError(null);
      return;
    }
    const my = ++seq.current;
    const timer = window.setTimeout(() => {
      setBusy(true);
      api
        .request<Matrix>("POST", "/api/v1/qr-codes/matrix", { text: content, ecc: useEcc })
        .then(
          (m) => {
            if (my !== seq.current) return;
            setMatrix(m);
            setError(null);
          },
          (e) => my === seq.current && (setMatrix(null), setError(errorText(e))),
        )
        .finally(() => my === seq.current && setBusy(false));
    }, 250);
    return () => window.clearTimeout(timer);
  }, [content, useEcc]);

  const svg = matrix ? toSvg(matrix.rows, style, 512) : "";
  const low = contrast(style.fg, style.bg || "#ffffff") < 3 || contrast(style.eye, style.bg || "#ffffff") < 3;
  const set = (k: string, v: string) => setFields((f) => ({ ...f, [k]: v }));
  const setS = <K extends keyof Style>(k: K, v: Style[K]) => setStyle((s) => ({ ...s, [k]: v }));
  const stem = fileStem(kind, fields);

  function saveSvg(): void {
    if (!matrix) return;
    askSave(new Blob([toSvg(matrix.rows, style, px)], { type: "image/svg+xml" }), `${stem}.svg`);
  }

  async function savePng(): Promise<void> {
    if (!matrix) return;
    try {
      askSave(await pngOf(toSvg(matrix.rows, style, px), px), `${stem}.png`);
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function pickLogo(file: File | undefined): Promise<void> {
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) {
      setError(t("qr.logoTooBig"));
      return;
    }
    setS("logo", await readDataUrl(file));
  }

  return (
    <main className="wide qr-page">
      <PageTitle>{t("qr.title")}</PageTitle>
      <ToolsTabs current="qr" />
      <p className="muted">{t("qr.intro")}</p>
      <div className="qr-layout">
        <section className="qr-form" aria-label={t("qr.contentLabel")}>
          <div className="qr-kinds" role="radiogroup" aria-label={t("qr.kindLabel")}>
            {KINDS.map((k) => (
              <button key={k} type="button" role="radio" aria-checked={kind === k} className={kind === k ? "btn primary" : "btn"} onClick={() => setKind(k)}>
                {t(`qr.kind.${k}`)}
              </button>
            ))}
          </div>
          {FIELDS[kind].map(([key, type]) => (
            <label key={`${kind}-${key}`} className="qr-field">
              <span>{t(`qr.f.${key}` as "qr.f.url")}</span>
              {type === "area" ? (
                <textarea rows={key === "text" ? 5 : 3} value={fields[key] ?? ""} onChange={(e) => set(key, e.target.value)} />
              ) : (
                <input type={type} value={fields[key] ?? ""} onChange={(e) => set(key, e.target.value)} autoComplete="off" />
              )}
            </label>
          ))}
          {kind === "wifi" && (
            <>
              <label className="qr-field">
                <span>{t("qr.f.sec")}</span>
                <select value={fields.sec ?? "WPA"} onChange={(e) => set("sec", e.target.value)}>
                  <option value="WPA">{t("qr.f.wpa")}</option>
                  <option value="WEP">{t("qr.f.wep")}</option>
                  <option value="nopass">{t("qr.f.nopass")}</option>
                </select>
              </label>
              <label className="qr-check">
                <input type="checkbox" checked={fields.hidden === "1"} onChange={(e) => set("hidden", e.target.checked ? "1" : "")} />
                {t("qr.f.hidden")}
              </label>
            </>
          )}
          <h2>{t("qr.styleTitle")}</h2>
          <div className="qr-grid">
            <label className="qr-field">
              <span>{t("qr.fg")}</span>
              <input type="color" value={style.fg} onChange={(e) => setS("fg", e.target.value)} />
            </label>
            <label className="qr-field">
              <span>{t("qr.eye")}</span>
              <input type="color" value={style.eye} onChange={(e) => setS("eye", e.target.value)} />
            </label>
            <label className="qr-field">
              <span>{t("qr.bg")}</span>
              <input type="color" value={style.bg || "#ffffff"} disabled={!style.bg} onChange={(e) => setS("bg", e.target.value)} />
            </label>
            <label className="qr-check">
              <input type="checkbox" checked={!style.bg} onChange={(e) => setS("bg", e.target.checked ? "" : "#ffffff")} />
              {t("qr.transparent")}
            </label>
            <label className="qr-field">
              <span>{t("qr.dots")}</span>
              <select value={style.dots} onChange={(e) => setS("dots", e.target.value as DotStyle)}>
                <option value="square">{t("qr.dot.square")}</option>
                <option value="rounded">{t("qr.dot.rounded")}</option>
                <option value="dots">{t("qr.dot.dots")}</option>
              </select>
            </label>
            <label className="qr-field">
              <span>{t("qr.eyes")}</span>
              <select value={style.eyes} onChange={(e) => setS("eyes", e.target.value as EyeStyle)}>
                <option value="square">{t("qr.dot.square")}</option>
                <option value="rounded">{t("qr.dot.rounded")}</option>
                <option value="circle">{t("qr.dot.circle")}</option>
              </select>
            </label>
            <label className="qr-field">
              <span>{t("qr.margin")}</span>
              <input type="number" min={0} max={10} value={style.margin} onChange={(e) => setS("margin", Number(e.target.value) || 0)} />
            </label>
            <label className="qr-field">
              <span>{t("qr.ecc")}</span>
              <select value={ecc} onChange={(e) => setEcc(e.target.value as Ecc)}>
                <option value="l">{t("qr.eccL")}</option>
                <option value="m">{t("qr.eccM")}</option>
                <option value="q">{t("qr.eccQ")}</option>
                <option value="h">{t("qr.eccH")}</option>
              </select>
            </label>
          </div>
          <div className="qr-logo">
            <label className="btn">
              {style.logo ? t("qr.logoOther") : t("qr.logo")}
              <input type="file" accept="image/png,image/jpeg,image/svg+xml,image/webp" hidden onChange={(e) => void pickLogo(e.target.files?.[0])} />
            </label>
            {style.logo && (
              <>
                <label className="qr-field qr-inline">
                  <span>{t("qr.logoSize")}</span>
                  <input type="range" min={0.1} max={0.3} step={0.02} value={style.logoSize} onChange={(e) => setS("logoSize", Number(e.target.value))} />
                </label>
                <Button onClick={() => setS("logo", "")}>{t("qr.logoRemove")}</Button>
              </>
            )}
          </div>
        </section>
        <section className="qr-preview" aria-live="polite" aria-label={t("qr.previewLabel")}>
          {svg ? (
            // De SVG maken we zelf (render.ts): kleuren gecontroleerd, het logo-adres ge-escaped
            <div className={style.bg ? "qr-image" : "qr-image qr-checker"} dangerouslySetInnerHTML={{ __html: svg }} />
          ) : (
            <div className="qr-image qr-empty">{busy ? t("qr.busy") : t("qr.empty")}</div>
          )}
          {error && <p role="alert">{error}</p>}
          {matrix && (
            <p className="muted">
              {t("qr.info", { version: matrix.version, size: matrix.size, ecc: matrix.ecc.toUpperCase() })}
            </p>
          )}
          {low && <p className="qr-warn">{t("qr.lowContrast")}</p>}
          <label className="qr-field qr-inline">
            <span>{t("qr.px")}</span>
            <select value={px} onChange={(e) => setPx(Number(e.target.value))}>
              {[256, 512, 1024, 2048, 4096].map((n) => (
                <option key={n} value={n}>
                  {n} × {n}
                </option>
              ))}
            </select>
          </label>
          <div className="qr-actions">
            <Button icon="download" disabled={!matrix} onClick={() => void savePng()}>
              {t("qr.png")}
            </Button>
            <Button icon="download" disabled={!matrix} onClick={saveSvg}>
              {t("qr.svg")}
            </Button>
          </div>
          {content && (
            <details className="qr-raw">
              <summary>{t("qr.raw")}</summary>
              <pre>{content}</pre>
            </details>
          )}
        </section>
      </div>
      <SaveHost />
    </main>
  );
}
