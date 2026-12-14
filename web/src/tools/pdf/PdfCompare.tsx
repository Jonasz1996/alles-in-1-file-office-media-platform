// PDF's vergelijken (zoals "Compare" van Stirling PDF): de tekst van twee PDF's naast elkaar
// gelegd, per pagina, met alleen de stukken die verschillen. De tekst haalt de server
// (/api/v1/tools/pdf/text); vergelijken gebeurt in de browser (lib/pdfdiff.ts).
import { type JSX, useEffect, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { errorText, t } from "../../i18n";
import { useLocation } from "../../router";
import { Button } from "../../ui/Button";
import { type Hunk, hunks, withPages } from "../lib/pdfdiff";
import { FileButton, Row } from "../parts";

interface Side {
  name: string;
  file?: File;
  id?: string;
}

const MARKER = "§§";

async function textOf(side: Side): Promise<string> {
  const form = new FormData();
  if (side.file) form.append("files", side.file);
  if (side.id) form.append("ids", side.id);
  const res = await api.rawRequest("/api/v1/tools/pdf/text", { method: "POST", body: form });
  if (!res.ok) throw errorFromBody(res.status, await res.json().catch(() => ({})));
  return res.text();
}

export function PdfCompare(): JSX.Element {
  const { query } = useLocation();
  const ids = (query.get("ids") ?? "").split(",").filter(Boolean).slice(0, 2);
  const [sides, setSides] = useState<(Side | null)[]>([null, null]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Hunk[] | null | "big">(null);

  // Twee PDF's uit Bestanden (?ids=a,b): hun namen ophalen
  useEffect(() => {
    if (!ids.length) return;
    let live = true;
    Promise.all(ids.map((id) => api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(id)}`).catch(() => null))).then((nodes) => {
      if (live) setSides(nodes.map((n) => (n && n.kind === "file" ? { name: n.name, id: n.id } : null)).concat([null, null]).slice(0, 2));
    });
    return () => {
      live = false;
    };
  }, [ids.join(",")]);

  function pick(i: number, file: File) {
    const next = [...sides];
    next[i] = { name: file.name, file };
    setSides(next);
    setResult(null);
  }

  async function compare() {
    const [a, b] = sides;
    if (!a || !b) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const [ta, tb] = await Promise.all([textOf(a), textOf(b)]);
      const found = hunks(withPages(ta, MARKER), withPages(tb, MARKER), MARKER);
      setResult(found === null ? "big" : found);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const label = (h: Hunk) => (h.page ? t("tools.pdfCompare.page", { n: h.page.slice(MARKER.length + 1) }) : t("tools.pdfCompare.start"));
  return (
    <>
      <p className="muted">{t("tools.pdfCompare.intro")}</p>
      <div className="tools-two">
        {[0, 1].map((i) => (
          <section key={i} aria-label={i === 0 ? t("tools.pdfCompare.first") : t("tools.pdfCompare.second")}>
            <h3>{i === 0 ? t("tools.pdfCompare.first") : t("tools.pdfCompare.second")}</h3>
            <p>{sides[i]?.name ?? <span className="muted">{t("tools.pdfCompare.none")}</span>}</p>
            <FileButton label={t("tools.pdf.chooseFile")} accept=".pdf,application/pdf" onFile={(f) => pick(i, f)} />
          </section>
        ))}
      </div>
      <Row>
        <Button variant="primary" icon="search" busy={busy} disabled={!sides[0] || !sides[1] || busy} onClick={() => void compare()}>
          {t("tools.pdfCompare.run")}
        </Button>
      </Row>
      {error && <p role="alert">{error}</p>}
      {result === "big" && <p role="alert">{t("tools.diff.tooBig")}</p>}
      {Array.isArray(result) &&
        (result.length === 0 ? (
          <p>{t("tools.pdfCompare.same")}</p>
        ) : (
          <>
            <p className="muted">{t("tools.pdfCompare.summary", { n: result.length })}</p>
            {result.map((h, i) => (
              <section key={i} className="tools-pdf-hunk">
                <h4>{label(h)}</h4>
                <pre className="tools-diff">
                  {h.lines
                    .filter((l) => !l.text.startsWith(`${MARKER} `))
                    .map((l, k) => (
                      <div key={k} className={`tools-diff-${l.kind}`}>
                        {l.kind === "add" ? "+ " : l.kind === "del" ? "- " : "  "}
                        {l.text}
                      </div>
                    ))}
                </pre>
              </section>
            ))}
          </>
        ))}
    </>
  );
}
