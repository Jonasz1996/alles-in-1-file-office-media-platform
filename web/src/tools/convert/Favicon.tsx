// Favicon-pakket: één afbeelding naar een zip met favicon.ico, PNG's van 16 tot 512 px,
// apple-touch-icon en site.webmanifest (POST /api/v1/tools/convert/favicon, eigen proces).
// Van je computer of uit Bestanden met ?ids=<id>.

import { type JSX, useId, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { whenFree } from "../busy";
import { errorText, fmt, t } from "../../i18n";
import { Link, nodeHref } from "../../links";
import { useLocation } from "../../router";
import { Button } from "../../ui/Button";
import { toast } from "../../ui/toast";
import { downloadBlob, FilePicker, OutBox, Pick, Row, TextBox } from "../parts";

const ACCEPT_IMG = "image/*,.heic,.heif";

/** Dezelfde regels als in de zip (favicon.html). */
export const FAVICON_HTML = [
  '<link rel="icon" href="/favicon.ico" sizes="48x48">',
  '<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32x32.png">',
  '<link rel="icon" type="image/png" sizes="16x16" href="/favicon-16x16.png">',
  '<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">',
  '<link rel="manifest" href="/site.webmanifest">',
].join("\n");

export function Favicon(): JSX.Element {
  const { query } = useLocation();
  const id = (query.get("ids") ?? "").split(",")[0];
  const colorId = useId();
  const [file, setFile] = useState<File | null>(null);
  const [fit, setFit] = useState<"pad" | "crop">("pad");
  const [background, setBackground] = useState("#ffffff");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState<"make" | "save" | null>(null);
  const [saved, setSaved] = useState<FileNode | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  async function make(save: boolean): Promise<void> {
    setBusy(save ? "save" : "make");
    setError(null);
    setSaved(null);
    const form = new FormData();
    if (file) form.append("file", file);
    else form.append("id", id);
    form.append("opts", JSON.stringify({ fit, background, name: name.trim() }));
    form.append("save", save ? "true" : "false");
    try {
      const res = await whenFree(() => api.rawRequest("/api/v1/tools/convert/favicon", { method: "POST", body: form }));
      if (!res.ok) throw errorFromBody(res.status, await res.json().catch(() => null));
      if (save) {
        setSaved((await res.json()) as FileNode);
        toast(t("tools.pdf.savedToast", { n: 1 }));
        setDone(true);
        return;
      }
      downloadBlob(await res.blob(), "favicon.zip");
      setDone(true);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="tools-ocr">
      <Row>
        <FilePicker label={file ? t("tools.favicon.pickOther") : t("tools.favicon.pick")} accept={ACCEPT_IMG} paste onFiles={(f) => setFile(f[0])} />
        {file ? (
          <span className="muted">
            {file.name} · {fmt.bytes(file.size)}
          </span>
        ) : (
          id && <span className="muted">{t("tools.favicon.fromFiles")}</span>
        )}
      </Row>
      <Row>
        <Pick
          label={t("tools.favicon.fit")}
          value={fit}
          options={[
            ["pad", t("tools.favicon.fitPad")],
            ["crop", t("tools.favicon.fitCrop")],
          ]}
          onChange={setFit}
        />
        <div className="tools-box">
          <label htmlFor={colorId}>{t("tools.favicon.background")}</label>
          <input id={colorId} type="color" value={background} onChange={(e) => setBackground(e.target.value)} />
        </div>
      </Row>
      <TextBox label={t("tools.favicon.name")} value={name} onChange={setName} rows={1} mono={false} />
      <Row>
        <Button variant="primary" icon="download" busy={busy === "make"} disabled={(!file && !id) || busy !== null} onClick={() => void make(false)}>
          {t("tools.favicon.make")}
        </Button>
        {id && !file && (
          <Button icon="folder" busy={busy === "save"} disabled={busy !== null} onClick={() => void make(true)}>
            {t("tools.pdf.save")}
          </Button>
        )}
        {saved && <Link to={nodeHref(saved)}>{saved.name}</Link>}
      </Row>
      {error && <p role="alert">{error}</p>}
      {done && <OutBox label={t("tools.favicon.html")} value={FAVICON_HTML} rows={5} />}
      <p className="muted">{t("tools.favicon.hint")}</p>
    </div>
  );
}
