// Tekst-tools: Base64, URL, HTML-entities, schrijfwijze, regels, tellen, verschil en lorem ipsum.

import { type JSX, useMemo, useState } from "react";
import { fmt, type MessageKey, t } from "../../i18n";
import { Button } from "../../ui/Button";
import {
  bytesToBase64,
  CASES,
  type CaseKind,
  convertCase,
  decodeBase64,
  decodeEntities,
  diffLines,
  diffWords,
  encodeBase64,
  encodeEntities,
  type LineOptions,
  lorem,
  processLines,
  textStats,
} from "../lib/conv";
import { Check, CopyButton, FileButton, NumberInput, OutBox, OutLine, Pick, Row, TextBox } from "../parts";

const MAX_FILE = 20 * 1024 * 1024;

/** Coderen of decoderen, met de fout als tekst. */
function useTwoWay(fn: (s: string) => string, input: string): { out: string; error: string | null } {
  return useMemo(() => {
    if (!input) return { out: "", error: null };
    try {
      return { out: fn(input), error: null };
    } catch {
      return { out: "", error: t("tools.invalid") };
    }
  }, [fn, input]);
}

export function Base64(): JSX.Element {
  const [input, setInput] = useState("");
  const [decode, setDecode] = useState(false);
  const [urlSafe, setUrlSafe] = useState(false);
  const [fileOut, setFileOut] = useState<{ name: string; b64: string; mime: string } | null>(null);
  const [dataUrl, setDataUrl] = useState(false);
  const fn = useMemo(() => (decode ? decodeBase64 : (s: string) => encodeBase64(s, urlSafe)), [decode, urlSafe]);
  const { out, error } = useTwoWay(fn, input);
  return (
    <>
      <Row>
        <Pick
          label={t("tools.output")}
          value={decode ? "d" : "e"}
          options={[
            ["e", t("tools.base64.encode")],
            ["d", t("tools.base64.decode")],
          ]}
          onChange={(v) => setDecode(v === "d")}
        />
        {!decode && <Check label={t("tools.base64.urlSafe")} checked={urlSafe} onChange={setUrlSafe} />}
      </Row>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} error={error && decode ? t("tools.base64.badUtf8") : error} />
      <OutBox value={out} />
      <h3>{t("tools.base64.file")}</h3>
      <Row>
        <FileButton
          label={t("tools.chooseFile")}
          onFile={async (f) => {
            if (f.size > MAX_FILE) return;
            const b = new Uint8Array(await f.arrayBuffer());
            setFileOut({ name: f.name, b64: bytesToBase64(b, urlSafe), mime: f.type || "application/octet-stream" });
          }}
        />
        <Check label={t("tools.base64.dataUrl")} checked={dataUrl} onChange={setDataUrl} />
      </Row>
      {fileOut && (
        <OutBox label={fileOut.name} value={dataUrl ? `data:${fileOut.mime};base64,${fileOut.b64}` : fileOut.b64} rows={4} />
      )}
    </>
  );
}

/** decodeURIComponent, maar een kapotte %-code (zoals "%E0") laat de tekst staan in plaats van
 * de tool te laten vallen. */
export function safeDecode(s: string): string {
  try {
    return decodeURIComponent(s);
  } catch {
    return s;
  }
}

export function Url(): JSX.Element {
  const [input, setInput] = useState("");
  const [whole, setWhole] = useState(false);
  const enc = useTwoWay(whole ? encodeURI : encodeURIComponent, input);
  const dec = useTwoWay(whole ? decodeURI : decodeURIComponent, input);
  const parts = useMemo(() => {
    try {
      return new URL(input.trim());
    } catch {
      return null;
    }
  }, [input]);
  return (
    <>
      <Row>
        <Check label={t("tools.url.whole")} checked={whole} onChange={setWhole} />
      </Row>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={4} />
      <OutBox label={t("tools.base64.encode")} value={enc.out} rows={3} />
      <OutBox label={t("tools.base64.decode")} value={dec.error ? "" : dec.out} rows={3} />
      <h3>{t("tools.url.parts")}</h3>
      {parts ? (
        <div className="tools-lines">
          <OutLine label={t("tools.url.protocol")} value={parts.protocol} />
          <OutLine label={t("tools.url.host")} value={parts.hostname} />
          <OutLine label={t("tools.url.port")} value={parts.port} />
          {parts.username && <OutLine label={t("tools.url.user")} value={safeDecode(parts.username)} />}
          {parts.password && <OutLine label={t("tools.url.password")} value={safeDecode(parts.password)} />}
          <OutLine label={t("tools.url.origin")} value={parts.origin} />
          <OutLine label={t("tools.url.path")} value={safeDecode(parts.pathname)} />
          {[...parts.searchParams].map(([k, v], i) => (
            <OutLine key={`${k}-${i}`} label={`${t("tools.url.query")}: ${k}`} value={v} />
          ))}
          <OutLine label={t("tools.url.hash")} value={parts.hash.slice(1)} />
        </div>
      ) : (
        <p className="muted">{t("tools.url.notUrl")}</p>
      )}
    </>
  );
}

export function Entities(): JSX.Element {
  const [input, setInput] = useState("");
  const [all, setAll] = useState(false);
  return (
    <>
      <Row>
        <Check label={t("tools.entities.all")} checked={all} onChange={setAll} />
      </Row>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} />
      <OutBox label={t("tools.base64.encode")} value={encodeEntities(input, all)} rows={4} />
      <OutBox label={t("tools.base64.decode")} value={decodeEntities(input)} rows={4} />
    </>
  );
}

export function Case(): JSX.Element {
  const [input, setInput] = useState("");
  return (
    <>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={4} mono={false} />
      <div className="tools-lines">
        {CASES.map((c: CaseKind) => (
          <OutLine key={c} label={t(`tools.case.${c}` as MessageKey)} value={convertCase(input, c)} />
        ))}
      </div>
    </>
  );
}

export function Lines(): JSX.Element {
  const [input, setInput] = useState("");
  const [o, setO] = useState<LineOptions>({ trim: true, unique: false, sort: "none", reverse: false, dropEmpty: false });
  const out = processLines(input, o);
  const set = (p: Partial<LineOptions>) => setO({ ...o, ...p });
  return (
    <>
      <Row>
        <Check label={t("tools.lines.trim")} checked={o.trim} onChange={(v) => set({ trim: v })} />
        <Check label={t("tools.lines.unique")} checked={o.unique} onChange={(v) => set({ unique: v })} />
        <Check label={t("tools.lines.dropEmpty")} checked={o.dropEmpty} onChange={(v) => set({ dropEmpty: v })} />
        <Check label={t("tools.lines.reverse")} checked={o.reverse} onChange={(v) => set({ reverse: v })} />
        <Pick
          label={t("tools.lines.sort")}
          value={o.sort}
          options={[
            ["none", t("tools.lines.sortNone")],
            ["asc", t("tools.lines.sortAsc")],
            ["desc", t("tools.lines.sortDesc")],
            ["natural", t("tools.lines.sortNatural")],
          ]}
          onChange={(v) => set({ sort: v })}
        />
      </Row>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={8} />
      <OutBox value={out} rows={8} extra={<span className="muted">{t("tools.lines.count", { n: out ? out.split("\n").length : 0 })}</span>} />
    </>
  );
}

export function Stats(): JSX.Element {
  const [input, setInput] = useState("");
  const s = textStats(input);
  const rows: [MessageKey, string][] = [
    ["tools.stats.chars", fmt.number(s.chars)],
    ["tools.stats.charsNoSpaces", fmt.number(s.charsNoSpaces)],
    ["tools.stats.words", fmt.number(s.words)],
    ["tools.stats.lines", fmt.number(s.lines)],
    ["tools.stats.sentences", fmt.number(s.sentences)],
    ["tools.stats.paragraphs", fmt.number(s.paragraphs)],
    ["tools.stats.bytes", fmt.number(s.bytes)],
    ["tools.stats.reading", t("tools.stats.minutes", { n: s.readingMinutes })],
  ];
  return (
    <>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={10} mono={false} />
      <dl className="tools-stats">
        {rows.map(([k, v]) => (
          <div key={k}>
            <dt>{t(k)}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}

export function Diff(): JSX.Element {
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  const [words, setWords] = useState(false);
  const result = useMemo(() => {
    try {
      return words ? diffWords(a, b) : diffLines(a, b);
    } catch {
      return null;
    }
  }, [a, b, words]);
  const add = result?.filter((l) => l.kind === "add").length ?? 0;
  const del = result?.filter((l) => l.kind === "del").length ?? 0;
  return (
    <>
      <div className="tools-two">
        <TextBox label={t("tools.diff.before")} value={a} onChange={setA} rows={10} />
        <TextBox label={t("tools.diff.after")} value={b} onChange={setB} rows={10} />
      </div>
      <Check label={t("tools.diff.words")} checked={words} onChange={setWords} />
      {result === null ? (
        <p role="alert">{t("tools.diff.tooBig")}</p>
      ) : (a || b) && add + del === 0 ? (
        <p>{t("tools.diff.same")}</p>
      ) : (
        (a || b) && (
          <>
            <p className="muted">{t(words ? "tools.diff.summaryWords" : "tools.diff.summary", { add, del })}</p>
            {words ? (
              <p className="tools-diff">
                {result.map((l, i) =>
                  l.kind === "add" ? (
                    <ins key={i} className="tools-diff-add">
                      {l.text}
                    </ins>
                  ) : l.kind === "del" ? (
                    <del key={i} className="tools-diff-del">
                      {l.text}
                    </del>
                  ) : (
                    <span key={i}>{l.text}</span>
                  ),
                )}
              </p>
            ) : (
              <pre className="tools-diff">
                {result.map((l, i) => (
                  <div key={i} className={`tools-diff-${l.kind}`}>
                    {l.kind === "add" ? "+ " : l.kind === "del" ? "- " : "  "}
                    {l.text}
                  </div>
                ))}
              </pre>
            )}
          </>
        )
      )}
    </>
  );
}

export function Lorem(): JSX.Element {
  const [paragraphs, setParagraphs] = useState(3);
  const [sentences, setSentences] = useState(5);
  const [seed, setSeed] = useState(1);
  const out = lorem(paragraphs, sentences, seed);
  return (
    <>
      <Row>
        <NumberInput label={t("tools.lorem.paragraphs")} value={paragraphs} min={1} max={50} onChange={setParagraphs} />
        <NumberInput label={t("tools.lorem.sentences")} value={sentences} min={1} max={30} onChange={setSentences} />
        <Button icon="restore" onClick={() => setSeed(seed + 1)}>
          {t("tools.uuid.generate")}
        </Button>
        <CopyButton text={out} />
      </Row>
      <div className="tools-prose">
        {out.split("\n\n").map((p, i) => (
          <p key={i}>{p}</p>
        ))}
      </div>
    </>
  );
}
