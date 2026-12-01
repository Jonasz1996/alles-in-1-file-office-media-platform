// Markdown naar HTML (lib/markdown.ts), om te kopiëren of te downloaden. Het voorbeeld tekent de
// viewer van Bestanden (viewer/markdown.ts, React-elementen, nooit innerHTML).

import { type JSX, useMemo, useState } from "react";
import { t } from "../../i18n";
import { Button } from "../../ui/Button";
import { markdown } from "../../viewer/markdown";
import { markdownToHtml } from "../lib/markdown";
import { downloadBlob, OutBox, Pick, Row, TextBox } from "../parts";

const SAMPLE = "# Titel\n\nEen alinea met **vet**, *schuin* en `code`.\n\n- een\n- twee\n\n| Wat | Hoeveel |\n|-----|--------:|\n| appels | 3 |\n\n[Een link](https://example.be)";

export function Markdown(): JSX.Element {
  const [input, setInput] = useState(SAMPLE);
  const [view, setView] = useState<"preview" | "html">("preview");
  const html = useMemo(() => (view === "html" ? markdownToHtml(input) : ""), [input, view]);

  function download(): void {
    const body = markdownToHtml(input);
    const page = `<!doctype html>\n<html><head><meta charset="utf-8"><title>Markdown</title></head><body>\n${body}\n</body></html>\n`;
    downloadBlob(new Blob([page], { type: "text/html" }), "markdown.html");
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
