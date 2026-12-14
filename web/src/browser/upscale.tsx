// "AI-vergroten…" in Bestanden (useBrowserUi.tsx laadt dit pas bij het kiezen): een foto of video
// in de rij van de upscaler op de RTX 3060 Ti (api/app/routers/arr_upscale.py, /api/v1/upscale).
// Je kiest de stijl (natuurlijk: foto's en film; animatie: tekeningen en tekenfilm, bij video ook
// het snelle model) en bij een foto ×2 of ×4. Het resultaat komt naast het origineel; als het
// klaar is, krijg je een melding. Staat de upscaling uit, dan zegt de dialoog dat.
import { type JSX, useEffect, useState } from "react";
import { api, type FileNode } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { toast } from "../ui/toast";

export type Preset = "natuurlijk" | "animatie";

interface Status {
  enabled: boolean;
  start: number;
  end: number;
}

const VIDEO = /\.(mkv|mp4|m4v|mov|avi|webm|ts|m2ts|wmv|mpe?g)$/i;

/** Een video (altijd ×2) of een foto (×2 of ×4)? */
export function isVideo(node: FileNode): boolean {
  return VIDEO.test(node.name) || (node.mime ?? "").startsWith("video/");
}

/** Het venster als tekst: ":20 tot :35". */
export function windowText(s: Status): string {
  const two = (n: number) => String(n).padStart(2, "0");
  return t("browser.upscale.window", { start: two(s.start), end: two(s.end) });
}

export function UpscaleDialog({ node, onClose }: { node: FileNode; onClose: () => void }): JSX.Element {
  const video = isVideo(node);
  const [status, setStatus] = useState<Status | null>(null);
  const [preset, setPreset] = useState<Preset>(video ? "animatie" : "natuurlijk");
  const [scale, setScale] = useState<2 | 4>(2);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .request<Status>("GET", "/api/v1/upscale/status")
      .then(setStatus)
      .catch((e) => setError(errorText(e)));
  }, []);

  async function submit(): Promise<void> {
    setBusy(true);
    try {
      await api.request<unknown>("POST", "/api/v1/upscale", { node_id: node.id, preset, scale: video ? 2 : scale });
      onClose();
      toast(t("browser.upscale.queued", { window: status ? windowText(status) : "" }), { kind: "ok" });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const off = status !== null && !status.enabled;
  const option = (value: Preset, label: string, hint: string) => (
    <div>
      <label>
        <input type="radio" name="upscale-preset" value={value} checked={preset === value} onChange={() => setPreset(value)} /> {label}
      </label>
      <div className="muted">{hint}</div>
    </div>
  );

  return (
    <Dialog
      title={t("browser.upscale.title", { name: node.name })}
      size="s"
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant="primary" busy={busy} disabled={status === null || off} onClick={() => void submit()}>
            {t("browser.upscale.start")}
          </Button>
        </>
      }
    >
      {off ? (
        <p>{t("browser.upscale.off")}</p>
      ) : (
        <div className="stack">
          <fieldset>
            <legend>{t("browser.upscale.style")}</legend>
            {option(
              "natuurlijk",
              t("browser.upscale.natural"),
              t(video ? "browser.upscale.naturalVideo" : "browser.upscale.naturalImage"),
            )}
            {option(
              "animatie",
              t(video ? "browser.upscale.fast" : "browser.upscale.drawing"),
              t(video ? "browser.upscale.fastHint" : "browser.upscale.drawingHint"),
            )}
          </fieldset>
          {!video && (
            <fieldset>
              <legend>{t("browser.upscale.size")}</legend>
              {([2, 4] as const).map((n) => (
                <div key={n}>
                  <label>
                    <input type="radio" name="upscale-scale" checked={scale === n} onChange={() => setScale(n)} /> {t("browser.upscale.times", { n })}
                  </label>
                </div>
              ))}
            </fieldset>
          )}
          {status && <p className="muted">{t("browser.upscale.when", { window: windowText(status) })}</p>}
        </div>
      )}
      {error && <p role="alert">{error}</p>}
    </Dialog>
  );
}
