// E-books en documenten omzetten (ConvertX/calibre/pandoc-achtig): EPUB, FB2, Word, Markdown,
// HTML en tekst naar elkaar, of naar PDF via het afdrukvenster. Alles in de browser
// (lib/ebook.ts); het bestand verlaat je computer niet.

import { type JSX, useState } from "react";
import { errorText, t } from "../../i18n";
import { Button } from "../../ui/Button";
import { docToHtml, type Doc, formatOf, MIME, type OutFormat, readDoc, writeDoc } from "../lib/ebook";
import { downloadBlob, FilePicker, Pick, Row, TextBox } from "../parts";

type Target = OutFormat | "pdf";

const ACCEPT = ".epub,.docx,.fb2,.md,.markdown,.html,.htm,.xhtml,.txt";

export function Ebook(): JSX.Element {
  const [doc, setDoc] = useState<Doc | null>(null);
  const [name, setName] = useState("");
  const [target, setTarget] = useState<Target>("epub");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function load(file: File): Promise<void> {
    setError(null);
    setDoc(null);
    const format = formatOf(file.name);
    if (!format) {
      setError(t("tools.ebook.unknown"));
      return;
    }
    try {
      const d = await readDoc(format, new Uint8Array(await file.arrayBuffer()), file.name);
      if (!d.blocks.length) setError(t("tools.ebook.empty"));
      setDoc(d);
      setName(file.name.replace(/\.[^.]+$/, ""));
      setTarget(format === "epub" ? "docx" : "epub");
    } catch {
      setError(t("tools.ebook.unreadable"));
    }
  }

  async function convert(): Promise<void> {
    if (!doc) return;
    if (target === "pdf") {
      const w = window.open("", "_blank");
      if (!w) return;
      w.document.open();
      // i18n-ignore: een eigen venster om af te drukken, geen stijl van de app
      w.document.write(docToHtml(doc).replace("</head>", "<style>body{font:12pt/1.5 Georgia,serif;max-width:40rem;margin:2rem auto}h1{page-break-before:always}h1:first-child{page-break-before:avoid}@page{margin:2cm}</style></head>"));
      w.document.close();
      w.focus();
      w.print();
      return;
    }
    setBusy(true);
    try {
      const bytes = await writeDoc(doc, target);
      downloadBlob(new Blob([bytes as BlobPart], { type: MIME[target] }), `${name || "boek"}.${target}`);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const chapters = doc ? doc.blocks.filter((b) => b.kind === "h1").length : 0;

  return (
    <>
      <FilePicker label={t("tools.chooseFile")} accept={ACCEPT} paste onFiles={(f) => void load(f[0])} />
      {error && <p className="tools-bad">{error}</p>}
      {doc && (
        <>
          <p className="muted">{t("tools.ebook.read", { blocks: doc.blocks.length, chapters })}</p>
          <Row>
            <TextBox label={t("tools.ebook.title")} value={doc.title} onChange={(v) => setDoc({ ...doc, title: v })} rows={1} mono={false} />
            <TextBox label={t("tools.ebook.author")} value={doc.author} onChange={(v) => setDoc({ ...doc, author: v })} rows={1} mono={false} />
          </Row>
          <Row>
            <Pick
              label={t("tools.ebook.to")}
              value={target}
              options={[
                ["epub", "EPUB (e-reader)"],
                ["docx", "Word (.docx)"],
                ["fb2", "FB2"],
                ["md", "Markdown"],
                ["html", "HTML"],
                ["txt", t("tools.ebook.txt")],
                ["pdf", t("tools.ebook.pdf")],
              ]}
              onChange={setTarget}
            />
            <Button icon="download" disabled={busy} onClick={() => void convert()}>
              {t("tools.ebook.convert")}
            </Button>
          </Row>
        </>
      )}
      <p className="muted">{t("tools.ebook.hint")}</p>
    </>
  );
}
