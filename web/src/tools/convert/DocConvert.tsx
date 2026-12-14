// Documenten omzetten (fase 10): docx, odt, rtf, txt naar elkaar en naar PDF; xlsx, ods, csv;
// pptx, odp naar PDF. Uit Bestanden (?ids=), per bestand met voortgang; het werk doet de
// office-conversie van fase 4 (POST /api/v1/office/files/{id}/convert-to). De kopie komt naast
// het origineel, het origineel blijft.

import { type JSX, useEffect, useState } from "react";
import { api, type FileNode } from "../../api";
import { errorText, t } from "../../i18n";
import { Link, nodeHref } from "../../links";
import { useLocation } from "../../router";
import { Button } from "../../ui/Button";
import { Pick, Row } from "../parts";

/** Per groep: de bronnen en waar ze heen kunnen (api/app/routers/office_saveas.py GROUPS). */
const GROUPS: readonly { sources: RegExp; targets: readonly string[] }[] = [
  { sources: /\.(docx|doc|odt|rtf|docm|txt)$/i, targets: ["pdf", "docx", "odt", "rtf", "txt"] },
  { sources: /\.(xlsx|xls|ods|xlsm|csv)$/i, targets: ["pdf", "xlsx", "ods", "csv"] },
  { sources: /\.(pptx|ppt|odp|pptm)$/i, targets: ["pdf", "pptx", "odp"] },
];
const DOC_FILE = /\.(docx|doc|odt|rtf|docm|txt|xlsx|xls|ods|xlsm|csv|pptx|ppt|odp|pptm)$/i;

function targetsOf(name: string): readonly string[] {
  return GROUPS.find((g) => g.sources.test(name))?.targets ?? [];
}

function extOf(name: string): string {
  return /\.([^.]+)$/.exec(name)?.[1].toLowerCase() ?? "";
}

interface Item {
  node: FileNode;
  state: "wait" | "busy" | "done" | "error" | "skip";
  error?: string;
  result?: FileNode;
}

export function DocConvert(): JSX.Element {
  const { query } = useLocation();
  const ids = query.get("ids") ?? "";
  const [items, setItems] = useState<Item[]>([]);
  const [format, setFormat] = useState("pdf");
  const [running, setRunning] = useState(false);

  useEffect(() => {
    let live = true;
    const list = ids.split(",").filter(Boolean).slice(0, 200);
    Promise.all(list.map((id) => api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(id)}`).catch(() => null))).then((nodes) => {
      if (!live) return;
      setItems(nodes.filter((n): n is FileNode => !!n && n.kind === "file" && DOC_FILE.test(n.name)).map((node) => ({ node, state: "wait" })));
    });
    return () => {
      live = false;
    };
  }, [ids]);

  // Alle doelen die voor minstens één gekozen bestand kunnen; pdf altijd eerst
  const options = [...new Set(items.flatMap((i) => targetsOf(i.node.name)))];
  const formats = options.length ? options : ["pdf"];
  const done = items.filter((i) => i.state === "done").length;
  const failed = items.filter((i) => i.state === "error").length;
  const target = formats.includes(format) ? format : formats[0];

  async function runAll(): Promise<void> {
    setRunning(true);
    let list: Item[] = items.map((i) => ({ node: i.node, state: "wait" }));
    setItems(list);
    for (let k = 0; k < list.length; k++) {
      const it = list[k];
      let next: Item;
      if (!targetsOf(it.node.name).includes(target) || extOf(it.node.name) === target) {
        next = { ...it, state: "skip" };
      } else {
        list = list.map((x, j) => (j === k ? { ...x, state: "busy" } : x));
        setItems(list);
        try {
          const result = await api.request<FileNode>("POST", `/api/v1/office/files/${encodeURIComponent(it.node.id)}/convert-to`, { format: target });
          next = { ...it, state: "done", result };
        } catch (e) {
          next = { ...it, state: "error", error: errorText(e) };
        }
      }
      list = list.map((x, j) => (j === k ? next : x));
      setItems(list);
    }
    setRunning(false);
  }

  return (
    <>
      <section className="tools-pdf-sources" aria-labelledby="doc-src">
        <h3 id="doc-src">{t("tools.pdf.sourcesMany")}</h3>
        {items.length ? (
          <ol className="tools-pdf-list">
            {items.map((it) => (
              <li key={it.node.id}>
                <span className="tools-pdf-name">{it.node.name}</span>
                <span className={it.state === "error" ? "tools-bad" : it.state === "done" ? "tools-ok" : "muted"}>
                  {t(`tools.docs.state.${it.state}`)}
                  {it.error ? `: ${it.error}` : ""}
                </span>
                {it.result && <Link to={nodeHref(it.result)}>{it.result.name}</Link>}
              </li>
            ))}
          </ol>
        ) : (
          <p className="muted">{t("tools.docs.noSources")}</p>
        )}
      </section>
      <Row>
        <Pick label={t("tools.pdf.format")} value={target} options={formats.map((f) => [f, f.toUpperCase()] as const)} onChange={setFormat} />
      </Row>
      <p className="muted">{t("tools.docs.hint")}</p>
      <Row>
        <Button variant="primary" busy={running} disabled={!items.length || running} onClick={() => void runAll()}>
          {t("tools.convert.go")}
        </Button>
        {(running || done + failed > 0) && (
          <span aria-live="polite">
            {t("tools.convert.progress", { done, total: items.length })}
            {failed > 0 && ` · ${t("tools.convert.failed", { n: failed })}`}
          </span>
        )}
      </Row>
    </>
  );
}
