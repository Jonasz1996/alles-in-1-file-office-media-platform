// Het voorbeeldpaneel rechts in Bestanden (UX 1-12, knop "Voorbeeld" of toets P): wat je
// aanklikt, zie je groot met zijn gegevens, zonder het te openen. Een eigen chunk: pas als het
// paneel aan staat. Op een smal scherm is het er niet (browser.css).
import { type JSX, useEffect, useState } from "react";
import type { FileNode } from "../api";
import { errorText, fmt, t } from "../i18n";
import { pluginOn } from "../plugins";
import { Thumb } from "../Thumb";
import { Button } from "../ui/Button";
import { usePreviewRecord } from "./previews";
import { type ScanResult, scanNow, scanStatus, scanText } from "./VirusScan";

/** De soort zoals een mens hem leest: Map, of het mime-type (image/jpeg → JPEG-afbeelding). */
export function kindText(node: Pick<FileNode, "kind" | "mime" | "name">): string {
  if (node.kind === "dir") return t("browser.preview.folder");
  if (node.kind === "album") return t("browser.preview.album");
  const ext = node.name.includes(".") ? node.name.split(".").pop()?.toUpperCase() : "";
  const top = node.mime?.split("/")[0];
  const what =
    top === "image"
      ? t("browser.preview.image")
      : top === "video"
        ? t("browser.preview.video")
        : top === "audio"
          ? t("browser.preview.audio")
          : top === "text"
            ? t("browser.preview.text")
            : t("browser.preview.file");
  return ext ? `${ext} · ${what}` : what;
}

/** De virusscan van één bestand (plugin virusscan): de laatste uitslag en Nu scannen. */
function VirusRow({ node }: { node: FileNode }): JSX.Element {
  const [result, setResult] = useState<ScanResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setResult(null);
    setFailed(null);
    scanStatus(node.id)
      .then((r) => live && setResult(r))
      .catch(() => live && setFailed(t("browser.virus.notScanned")));
    return () => {
      live = false;
    };
  }, [node.id, node.etag]);
  return (
    <>
      <dt>{t("browser.virus.label")}</dt>
      <dd className={`browser-virus browser-virus-${result?.status ?? "laden"}`}>
        {failed ?? (result ? scanText(result) : "…")}{" "}
        <Button
          variant="link"
          busy={busy}
          onClick={async () => {
            setBusy(true);
            try {
              setResult(await scanNow(node.id));
              setFailed(null);
            } catch (e) {
              setFailed(errorText(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          {t("browser.virus.scan")}
        </Button>
      </dd>
    </>
  );
}

export default function Preview({
  nodes,
  onOpen,
  onClose,
}: {
  /** De selectie, of het bestand met de focus */
  nodes: readonly FileNode[];
  onOpen: (node: FileNode) => void;
  onClose: () => void;
}): JSX.Element {
  const one = nodes.length === 1 ? nodes[0] : null;
  const previews = usePreviewRecord(one && one.kind === "file" ? [one] : undefined);
  return (
    <aside className="browser-preview" aria-label={t("browser.preview.label")}>
      <div className="browser-preview-head">
        <h2>{t("browser.preview.title")}</h2>
        <Button variant="ghost" onClick={onClose}>
          {t("browser.preview.hide")}
        </Button>
      </div>
      {nodes.length === 0 && <p className="muted">{t("browser.preview.none")}</p>}
      {nodes.length > 1 && (
        <p>
          {t("browser.preview.many", { n: nodes.length })} ·{" "}
          {fmt.bytes(nodes.reduce((s, n) => s + (n.kind === "file" ? n.size : 0), 0))}
        </p>
      )}
      {one && (
        <>
          <div className="browser-preview-thumb">
            <Thumb node={one} preview={previews[one.id]} size={180} />
          </div>
          <p className="browser-preview-name">{one.name}</p>
          <dl className="browser-preview-facts">
            <dt>{t("browser.preview.kind")}</dt>
            <dd>{kindText(one)}</dd>
            {one.kind === "file" && (
              <>
                <dt>{t("browser.preview.size")}</dt>
                <dd>{fmt.bytes(one.size)}</dd>
              </>
            )}
            <dt>{t("browser.preview.modified")}</dt>
            <dd>{fmt.dateTime(one.modified_at)}</dd>
            {one.kind === "file" && pluginOn("virusscan") && <VirusRow node={one} />}
            {one.owner && (
              <>
                <dt>{t("browser.preview.owner")}</dt>
                <dd>{one.owner.display_name}</dd>
              </>
            )}
          </dl>
          <Button variant="primary" onClick={() => onOpen(one)}>
            {t("browser.preview.open")}
          </Button>
        </>
      )}
    </aside>
  );
}
