// Een eerdere versie van een tekstbestand naast de huidige (BACKLOG punt 44): links de versie,
// rechts nu, wat weg ging rood en wat erbij kwam groen. Lange stukken die gelijk bleven, zijn
// ingeklapt tot één regel. In een eigen chunk: alleen wie Vergelijken kiest, laadt dit.

import { type JSX, useEffect, useMemo, useState } from "react";
import { api, type FileNode, type FileVersion } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Spinner } from "../ui/Spinner";
import { readText } from "../viewer/textEdit";
import { counts, diffLines, lines, type Row, sideBySide } from "./diff";
import "./compare.css";

/** Groter haalt de dialoog niet op. */
export const MAX_COMPARE_BYTES = 2 * 1024 * 1024;
/** Zoveel gelijke regels blijven rond een verschil staan; de rest klapt in. */
const CONTEXT = 3;

export type Piece = { rows: Row[] } | { hidden: number };

/** Rijen met lange gelijke stukken ingeklapt (CONTEXT rond elk verschil). */
export function collapse(rows: Row[], context = CONTEXT): Piece[] {
  const changed = rows.map((r) => r.left?.kind !== "same" || r.right?.kind !== "same");
  const keep = rows.map((_, i) => {
    for (let j = Math.max(0, i - context); j <= Math.min(rows.length - 1, i + context); j++) if (changed[j]) return true;
    return false;
  });
  const pieces: Piece[] = [];
  let i = 0;
  while (i < rows.length) {
    if (keep[i]) {
      const start = i;
      while (i < rows.length && keep[i]) i++;
      pieces.push({ rows: rows.slice(start, i) });
    } else {
      const start = i;
      while (i < rows.length && !keep[i]) i++;
      pieces.push({ hidden: i - start });
    }
  }
  return pieces;
}

async function textOf(url: string): Promise<string | null> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(t("versions.compare.failed"));
  return readText(new Uint8Array(await r.arrayBuffer()))?.text ?? null;
}

export default function CompareDialog({
  node,
  version,
  onClose,
}: {
  node: FileNode;
  version: FileVersion;
  onClose: () => void;
}): JSX.Element {
  const [texts, setTexts] = useState<{ old: string; now: string } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    if (node.size > MAX_COMPARE_BYTES || version.size > MAX_COMPARE_BYTES) {
      setProblem(t("versions.compare.tooBig"));
      return;
    }
    Promise.all([
      api.versionDownloadUrl(node.id, version.id).then(textOf),
      api.downloadUrl(node.id).then(textOf),
    ])
      .then(([old, now]) => {
        if (!live) return;
        if (old === null || now === null) setProblem(t("versions.compare.notText"));
        else setTexts({ old, now });
      })
      .catch((e) => live && setProblem(errorText(e)));
    return () => {
      live = false;
    };
  }, [node.id, node.size, version.id, version.size]);

  const result = useMemo(() => {
    if (!texts) return null;
    const ops = diffLines(lines(texts.old), lines(texts.now));
    if (ops === null) return "tooMany" as const;
    return { pieces: collapse(sideBySide(ops)), ...counts(ops) };
  }, [texts]);

  const date = fmt.dateTime(version.created_at);
  return (
    <Dialog
      title={t("versions.compare.title", { name: node.name })}
      size="full"
      onClose={onClose}
      actions={<Button onClick={onClose}>{t("common.close")}</Button>}
    >
      {problem && <p role="alert">{problem}</p>}
      {!problem && !result && <Spinner />}
      {result === "tooMany" && <p role="alert">{t("versions.compare.tooMany")}</p>}
      {result && result !== "tooMany" && (
        <>
          <p className="muted" role="status">
            {result.added + result.removed === 0
              ? t("versions.compare.same")
              : t("versions.compare.summary", { added: String(result.added), removed: String(result.removed) })}
          </p>
          <table className="version-diff">
            <thead>
              <tr>
                <th colSpan={2}>{t("versions.compare.old", { date })}</th>
                <th colSpan={2}>{t("versions.compare.now")}</th>
              </tr>
            </thead>
            <tbody>
              {result.pieces.map((p, i) =>
                "hidden" in p ? (
                  <tr key={i} className="diff-hidden">
                    <td colSpan={4}>{t("versions.compare.hidden", { count: String(p.hidden) })}</td>
                  </tr>
                ) : (
                  p.rows.map((r, j) => (
                    <tr key={`${i}-${j}`}>
                      <td className="diff-n">{r.left?.n ?? ""}</td>
                      <td className={`diff-${r.left?.kind ?? "empty"}`}>
                        {r.left?.kind === "del" && <span className="sr-only">{t("versions.compare.removedLine")} </span>}
                        {r.left?.text ?? ""}
                      </td>
                      <td className="diff-n">{r.right?.n ?? ""}</td>
                      <td className={`diff-${r.right?.kind ?? "empty"}`}>
                        {r.right?.kind === "add" && <span className="sr-only">{t("versions.compare.addedLine")} </span>}
                        {r.right?.text ?? ""}
                      </td>
                    </tr>
                  ))
                ),
              )}
            </tbody>
          </table>
        </>
      )}
    </Dialog>
  );
}
