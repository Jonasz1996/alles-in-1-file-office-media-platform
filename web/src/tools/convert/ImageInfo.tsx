// Foto-informatie: formaat, maat en EXIF (camera, datum, belichting, plek) van één afbeelding.
// De server leest alleen de headers, in een eigen proces (POST /api/v1/tools/convert/info). Van
// je computer (kiezen, slepen, plakken) of uit Bestanden met ?ids=<id>.

import { type JSX, useState } from "react";
import { api, errorFromBody } from "../../api";
import { whenFree } from "../busy";
import { errorText, fmt, t } from "../../i18n";
import { useLocation } from "../../router";
import { Button } from "../../ui/Button";
import { FilePicker, OutLine, Row } from "../parts";

const ACCEPT_IMG = "image/*,.heic,.heif";

interface Info {
  format: string;
  width: number;
  height: number;
  mode: string;
  frames: number;
  /** Bits per kanaal (oudere servers sturen het niet) */
  bits?: number;
  alpha?: boolean;
  dpi?: number | null;
  /** Naam van het kleurprofiel (sRGB, Display P3 ...) */
  icc_name?: string | null;
  exif: Record<string, unknown>;
  gps: Record<string, unknown>;
  place: { lat: number; lon: number } | null;
}

const show = (v: unknown): string => (Array.isArray(v) ? v.map(show).join(", ") : String(v));

export function ImageInfo(): JSX.Element {
  const { query } = useLocation();
  const id = (query.get("ids") ?? "").split(",")[0];
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<Info | null>(null);

  async function read(f: File | null): Promise<void> {
    setBusy(true);
    setError(null);
    setInfo(null);
    const form = new FormData();
    if (f) form.append("file", f);
    else form.append("id", id);
    try {
      const res = await whenFree(() => api.rawRequest("/api/v1/tools/convert/info", { method: "POST", body: form }));
      const body = (await res.json()) as Info;
      if (!res.ok) throw errorFromBody(res.status, body);
      setInfo(body);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const e = info?.exif ?? {};
  const camera = [e.Make, e.Model].filter(Boolean).map(String).join(" ");
  const exposure = [
    typeof e.ExposureTime === "number" ? (e.ExposureTime < 1 ? `1/${Math.round(1 / e.ExposureTime)} s` : `${e.ExposureTime} s`) : "",
    typeof e.FNumber === "number" ? `f/${e.FNumber}` : "",
    e.ISOSpeedRatings !== undefined ? `ISO ${show(e.ISOSpeedRatings)}` : "",
    typeof e.FocalLength === "number" ? `${e.FocalLength} mm` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const all = info ? [...Object.entries(info.exif), ...Object.entries(info.gps)] : [];

  return (
    <div className="tools-ocr">
      <Row>
        <FilePicker
          label={file ? t("tools.imageInfo.pickOther") : t("tools.imageInfo.pick")}
          accept={ACCEPT_IMG}
          paste
          onFiles={(f) => {
            setFile(f[0]);
            void read(f[0]);
          }}
        />
        {file ? (
          <span className="muted">
            {file.name} · {fmt.bytes(file.size)}
          </span>
        ) : (
          id && (
            <Button busy={busy} onClick={() => void read(null)}>
              {t("tools.imageInfo.readFromFiles")}
            </Button>
          )
        )}
      </Row>
      {error && <p role="alert">{error}</p>}
      {info && (
        <>
          <OutLine label={t("tools.imageInfo.format")} value={`${info.format} · ${info.mode}${info.frames > 1 ? ` · ${info.frames}×` : ""}`} />
          <OutLine label={t("tools.imageInfo.size")} value={`${info.width} × ${info.height}`} />
          {info.dpi ? <OutLine label={t("tools.imageInfo.dpi")} value={t("tools.imageInfo.dpiValue", { n: info.dpi, cm: ((info.width / info.dpi) * 2.54).toFixed(1), cmh: ((info.height / info.dpi) * 2.54).toFixed(1) })} /> : null}
          {info.icc_name ? <OutLine label={t("tools.imageInfo.iccName")} value={info.icc_name} /> : null}
          {info.bits !== undefined && (
            <OutLine
              label={t("tools.imageInfo.depth")}
              value={`${t("tools.imageInfo.bits", { n: info.bits })} · ${info.alpha ? t("tools.imageInfo.alpha") : t("tools.imageInfo.noAlpha")}`}
            />
          )}
          {camera && <OutLine label={t("tools.imageInfo.camera")} value={camera} />}
          {e.LensModel !== undefined && <OutLine label={t("tools.imageInfo.lens")} value={show(e.LensModel)} />}
          {(e.DateTimeOriginal ?? e.DateTime) !== undefined && <OutLine label={t("tools.imageInfo.date")} value={show(e.DateTimeOriginal ?? e.DateTime)} />}
          {exposure && <OutLine label={t("tools.imageInfo.exposure")} value={exposure} />}
          <OutLine label={t("tools.imageInfo.place")} value={info.place ? `${info.place.lat}, ${info.place.lon}` : t("tools.imageInfo.noPlace")} />
          {info.place && <p className="muted">{t("tools.imageInfo.placeHint")}</p>}
          {all.length > 0 && (
            <details>
              <summary>{t("tools.imageInfo.all", { n: all.length })}</summary>
              <table className="tools-table">
                <tbody>
                  {all.map(([k, v]) => (
                    <tr key={k}>
                      <th scope="row">{k}</th>
                      <td>
                        <code>{show(v)}</code>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          )}
        </>
      )}
    </div>
  );
}
