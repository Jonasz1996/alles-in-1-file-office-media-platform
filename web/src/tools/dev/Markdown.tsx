// Markdown naar HTML (lib/markdown.ts), om te kopiëren of te downloaden. Het voorbeeld tekent de
// viewer van Bestanden (viewer/markdown.ts, React-elementen, nooit innerHTML).

import { type JSX, useMemo, useState } from "react";
import { locale, t } from "../../i18n";
import { Button } from "../../ui/Button";
import { markdown } from "../../viewer/markdown";
import { markdownToHtml } from "../lib/markdown";
import { downloadBlob, OutBox, Pick, Row, TextBox } from "../parts";

const SAMPLE = "# Titel\n\nEen alinea met **vet**, *schuin* en `code`.\n\n- een\n- twee\n\n| Wat | Hoeveel |\n|-----|--------:|\n| appels | 3 |\n\n[Een link](https://example.be)";
const SAMPLE_EN =
  "# Title\n\nA paragraph with **bold**, *italic* and `code`.\n\n- one\n- two\n\n| What | How many |\n|------|---------:|\n| apples | 3 |\n\n[A link](https://example.com)";

/** Een rustige opmaak voor de HTML-download en de PDF. */
const PRINT_CSS =
  "body{font:11pt/1.5 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#111}" +
  "pre,code{font-family:ui-monospace,monospace;background:#f4f4f4}pre{padding:.75rem;overflow:auto}" +
  "table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:.25rem .5rem}img{max-width:100%}" +
  "@page{margin:2cm}@media print{body{margin:0;max-width:none}}";

export function Markdown(): JSX.Element {
  const [input, setInput] = useState(() => (locale() === "en" ? SAMPLE_EN : SAMPLE));
  const [view, setView] = useState<"preview" | "html">("preview");
  const html = useMemo(() => (view === "html" ? markdownToHtml(input) : ""), [input, view]);

  function page(): string {
    return `<!doctype html>\n<html><head><meta charset="utf-8"><title>Markdown</title><style>${PRINT_CSS}</style></head><body>\n${markdownToHtml(input)}\n</body></html>\n`;
  }

  function download(): void {
    downloadBlob(new Blob([page()], { type: "text/html" }), "markdown.html");
  }

  // Naar PDF: de pagina in een eigen venster, met het afdrukvenster van de browser ("Opslaan als PDF")
  function print(): void {
    const w = window.open("", "_blank");
    if (!w) return;
    w.document.open();
    w.document.write(page());
    w.document.close();
    w.focus();
    w.print();
  }

  return (
    <>
      <TextBox label={t("tools.markdown.input")} value={input} onChange={setInput} rows={12} />
      <Row>
        <Pick
          label={t("tools.markdown.view")}
          value={view}
          options={[
            ["preview", t("tools.markdown.preview")],
            ["html", "HTML"],
          ]}
          onChange={setView}
        />
        <Button onClick={download}>{t("tools.markdown.download")}</Button>
        <Button icon="pdf" onClick={print}>
          {t("tools.markdown.print")}
        </Button>
      </Row>
      {view === "preview" ? (
        <section className="tools-md" aria-label={t("tools.markdown.preview")}>
          {markdown(input)}
        </section>
      ) : (
        <OutBox value={html} rows={12} />
      )}
    </>
  );
}
