// Tekst uit een afbeelding: een foto, scan of schermafdruk (kiezen, slepen of plakken) naar de
// server, die de mediaworker laat herkennen (app/routers/ocr_tools.py). Of uit Bestanden via
// ?ids=<id>. Niets wordt bewaard.

import { type JSX, useState } from "react";
import { api, errorFromBody } from "../../api";
import { whenFree } from "../busy";
import { errorText, fmt, t } from "../../i18n";
import { useLocation } from "../../router";
import { Button } from "../../ui/Button";
import { downloadBlob, FilePicker, OutBox, Row } from "../parts";

const ACCEPT_IMG = "image/*,.heic,.heif";

/** De naam van de download: die van de afbeelding met .txt, anders tekst.txt (punt 140) */
export function ocrName(name?: string): string {
  const stem = (name ?? "").replace(/\.[^.]*$/, "").trim();
  return `${stem || "tekst"}.txt`;
}

export function OcrImage(): JSX.Element {
  const { query } = useLocation();
  const id = (query.get("ids") ?? "").split(",")[0];
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState<string | null>(null);

  async function run(): Promise<void> {
    setBusy(true);
    setError(null);
    setText(null);
    const form = new FormData();
    if (file) form.append("file", file);
    else form.append("id", id);
    try {
      const res = await whenFree(() => api.rawRequest("/api/v1/tools/ocr", { method: "POST", body: form }));
      const body = (await res.json()) as { text?: string };
      if (!res.ok) throw errorFromBody(res.status, body);
      setText(body.text ?? "");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="tools-ocr">
      <Row>
        <FilePicker
          label={file ? t("tools.ocr.pickOther") : t("tools.ocr.pick")}
          accept={ACCEPT_IMG}
          paste
          onFiles={(f) => {
            setFile(f[0]);
            setText(null);
          }}
        />
        {file ? (
          <span className="muted">
            {file.name} · {fmt.bytes(file.size)}
          </span>
        ) : (
          id && <span className="muted">{t("tools.ocr.fromFiles")}</span>
        )}
      </Row>
      <p className="muted">{t("tools.ocr.note")}</p>
      <Row>
        <Button variant="primary" busy={busy} disabled={busy || (!file && !id)} onClick={() => void run()}>
          {t("tools.ocr.run")}
        </Button>
      </Row>
      {error && <p role="alert">{error}</p>}
      {text !== null && (text ? (
          <OutBox
            label={t("tools.ocr.result")}
            value={text}
            rows={12}
            extra={
              <Button variant="ghost" icon="download" onClick={() => downloadBlob(new Blob([text], { type: "text/plain;charset=utf-8" }), ocrName(file?.name))}>
                {t("tools.ocr.download")}
              </Button>
            }
          />
        ) : <p>{t("tools.ocr.empty")}</p>)}
    </div>
  );
}
