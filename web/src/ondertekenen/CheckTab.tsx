// Het tabblad Controleren: de digitale handtekeningen van een PDF nakijken (klopt ze, wie zette
// ze, wanneer, en veranderde er daarna nog iets). POST /api/v1/ondertekenen/controleren.
import { type JSX, useEffect, useState } from "react";
import { api, type FileNode } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Spinner } from "../ui/Spinner";
import { PickPdf } from "./parts";
import { API, type Checked } from "./shared";

const CHANGED = {
  none: "ondertekenen.check.changedNone",
  form: "ondertekenen.check.changedForm",
  annotations: "ondertekenen.check.changedAnnotations",
  other: "ondertekenen.check.changedOther",
} as const;

export function CheckTab({ fileId, onFile }: { fileId: string | null; onFile(id: string | null): void }): JSX.Element {
  const [node, setNode] = useState<FileNode | null>(null);
  const [found, setFound] = useState<Checked[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setNode(null);
    setFound(null);
    setError(null);
    if (!fileId) return;
    let live = true;
    api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(fileId)}`).then(
      (n) => live && setNode(n),
      () => {},
    );
    api.request<{ signatures: Checked[] }>("POST", `${API}/controleren`, { file_id: fileId }).then(
      (r) => live && setFound(r.signatures),
      (e: unknown) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [fileId]);

  return (
    <div className="sign-check">
      <p className="muted">{t("ondertekenen.check.intro")}</p>
      <div className="sign-row">
        {node && <strong>{node.name}</strong>}
        <PickPdf primary={!fileId} label={fileId ? t("ondertekenen.file.change") : t("ondertekenen.file.pick")} onPick={(n) => onFile(n.id)} />
      </div>
      {error && <p role="alert">{error}</p>}
      {fileId && !error && found === null && <Spinner />}
      {found && found.length === 0 && <p>{t("ondertekenen.check.none")}</p>}
      {found && found.length > 0 && (
        <>
          <p>{t("ondertekenen.check.count", { n: found.length })}</p>
          <ul className="sign-checks">
            {found.map((s, i) => (
              <li key={`${s.field}-${i}`} className={`sign-check-item state-${s.state}`}>
                <p className="sign-check-state">
                  <strong>
                    {s.state === "ok" ? t("ondertekenen.check.ok") : s.state === "invalid" ? t("ondertekenen.check.invalid") : t("ondertekenen.check.broken")}
                  </strong>
                </p>
                {s.state !== "broken" && (
                  <dl>
                    <dt>{t("ondertekenen.check.signer")}</dt>
                    <dd>{s.signer}</dd>
                    <dt>{t("ondertekenen.check.issuer")}</dt>
                    <dd>{s.issuer}</dd>
                    <dt>{t("ondertekenen.check.signedAt")}</dt>
                    <dd>{s.signed_at ? fmt.dateTime(s.signed_at) : "–"}</dd>
                    <dt>{t("ondertekenen.check.timestamp")}</dt>
                    <dd>{s.timestamp ? fmt.dateTime(s.timestamp) : t("ondertekenen.check.noTimestamp")}</dd>
                    {s.algorithm && (
                      <>
                        <dt>{t("ondertekenen.check.algorithm")}</dt>
                        <dd>{s.algorithm.toUpperCase()}</dd>
                      </>
                    )}
                  </dl>
                )}
                {s.state !== "broken" && (
                  <ul className="sign-facts">
                    {s.changed_after && <li className={s.changed_after === "other" ? "sign-bad" : undefined}>{t(CHANGED[s.changed_after])}</li>}
                    <li>{s.qualified ? t("ondertekenen.check.qualified") : t("ondertekenen.check.notQualified")}</li>
                  </ul>
                )}
                <p className="muted">
                  {t("ondertekenen.check.field")}: {s.field}
                </p>
              </li>
            ))}
          </ul>
          <p className="muted">{t("ondertekenen.check.trustNote")}</p>
        </>
      )}
    </div>
  );
}
