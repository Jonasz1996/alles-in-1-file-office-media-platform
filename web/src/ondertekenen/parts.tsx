// Kleine onderdelen van Ondertekenen: een PDF kiezen uit Bestanden, de afbeelding van een
// bewaarde handtekening en de melding als er iets ontbreekt om met de eID te tekenen.
import { type JSX, useEffect, useState } from "react";
import type { FileNode } from "../api";
import { FolderPicker } from "../FolderPicker";
import { locale, t } from "../i18n";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";
import { isPdf, signatureUrl } from "./shared";
import type { Missing } from "./webeid";

/** De downloadpagina's: de eID-software van de overheid en Web eID. */
export function middlewareUrl(): string {
  return locale() === "en"
    ? "https://eid.belgium.be/en/how-install-eid-software"
    : "https://eid.belgium.be/nl/hoe-installeer-ik-de-eid-software";
}
export const WEB_EID_URL = "https://web-eid.eu/";

export function PickPdf({ label, onPick, primary }: { label: string; onPick(node: FileNode): void; primary?: boolean }): JSX.Element {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button icon="pdf" variant={primary ? "primary" : "default"} onClick={() => setOpen(true)}>
        {label}
      </Button>
      {open && (
        <FolderPicker
          title={t("ondertekenen.file.pickTitle")}
          action={t("ondertekenen.file.pick")}
          startId={null}
          onPick={() => {}}
          onPickFile={(f) => {
            if (!isPdf(f)) {
              toast(t("ondertekenen.file.notPdf"), { kind: "error" });
              return;
            }
            setOpen(false);
            onPick(f);
          }}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}

/** De afbeelding van een bewaarde handtekening (met het token opgehaald). */
export function SignatureImage({
  id,
  name,
  onSize,
}: {
  id: string;
  name: string;
  onSize?(w: number, h: number): void;
}): JSX.Element {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    signatureUrl(id).then(
      (u) => live && setUrl(u),
      () => {},
    );
    return () => {
      live = false;
    };
  }, [id]);
  if (!url) return <span className="sign-thumb-empty" />;
  return (
    <img
      src={url}
      alt={t("ondertekenen.image.alt", { name })}
      draggable={false}
      onLoad={(e) => onSize?.(e.currentTarget.naturalWidth, e.currentTarget.naturalHeight)}
    />
  );
}

/** Wat er ontbreekt om met de eID te tekenen, met de links om het te installeren. */
export function EidNotice({ missing, onRecheck }: { missing: Exclude<Missing, null>; onRecheck(): void }): JSX.Element {
  const text = {
    https: t("ondertekenen.eid.https"),
    extension: t("ondertekenen.eid.extension"),
    app: t("ondertekenen.eid.app"),
    update: t("ondertekenen.eid.update"),
    card: t("ondertekenen.eid.card"),
  }[missing];
  return (
    <div className="sign-notice" role="alert">
      <strong>{t("ondertekenen.eid.missingTitle")}</strong>
      <p>{text}</p>
      {missing !== "https" && (
        <>
          <p>{t("ondertekenen.eid.need")}</p>
          <ol>
            <li>
              {t("ondertekenen.eid.mw")}:{" "}
              <a href={middlewareUrl()} target="_blank" rel="noopener noreferrer">
                {t("ondertekenen.eid.mwLink")}
              </a>
            </li>
            <li>
              {t("ondertekenen.eid.webeid")}:{" "}
              <a href={WEB_EID_URL} target="_blank" rel="noopener noreferrer">
                {t("ondertekenen.eid.webeidLink")}
              </a>
            </li>
          </ol>
          <p className="muted">{t("ondertekenen.eid.after")}</p>
        </>
      )}
      <Button onClick={onRecheck}>{t("ondertekenen.eid.recheck")}</Button>
    </div>
  );
}
