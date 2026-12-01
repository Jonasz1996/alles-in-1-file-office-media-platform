// Data-tools: JSON, CSV ↔ JSON, JWT lezen en een reguliere expressie testen.

import { type JSX, useMemo, useState } from "react";
import { fmt, t } from "../../i18n";
import { csvToJson, decodeJwt, formatJson, jsonErrorAt, jsonToCsv } from "../lib/conv";
import { Check, OutBox, Pick, Row, TextBox } from "../parts";

export function Json(): JSX.Element {
  const [input, setInput] = useState("");
  const [indent, setIndent] = useState<number | "min">(2);
  const [sortKeys, setSortKeys] = useState(false);
  const r = useMemo(() => {
    if (!input.trim()) return { out: "", error: null as string | null };
    try {
      return { out: formatJson(input, indent, sortKeys), error: null };
    } catch (e) {
      const at = jsonErrorAt(input, e);
      return { out: "", error: at ? t("tools.json.errorAt", at) : t("tools.invalid") };
    }
  }, [input, indent, sortKeys]);
  return (
    <>
      <Row>
        <Pick
          label={t("tools.json.indent")}
          value={indent}
          options={[
            [2, "2"],
            [4, "4"],
            ["min", t("tools.json.minify")],
          ]}
          onChange={setIndent}
        />
        <Check label={t("tools.json.sortKeys")} checked={sortKeys} onChange={setSortKeys} />
        {r.out && <span className="tools-ok">{t("tools.json.valid")}</span>}
      </Row>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={10} error={r.error} />
      <OutBox value={r.out} rows={12} />
    </>
  );
}

export function Csv(): JSX.Element {
  const [input, setInput] = useState("");
  const [toCsv, setToCsv] = useState(false);
  const [sep, setSep] = useState(",");
  const r = useMemo(() => {
    if (!input.trim()) return { out: "", error: null as string | null };
    try {
      return { out: toCsv ? jsonToCsv(input, sep) : csvToJson(input, sep), error: null };
    } catch {
      return { out: "", error: toCsv ? t("tools.csv.notArray") : t("tools.invalid") };
    }
  }, [input, toCsv, sep]);
  return (
    <>
      <Row>
        <Pick
          label={t("tools.output")}
          value={toCsv ? "c" : "j"}
          options={[
            ["j", t("tools.csv.toJson")],
            ["c", t("tools.csv.toCsv")],
          ]}
          onChange={(v) => setToCsv(v === "c")}
        />
        <Pick
          label={t("tools.csv.separator")}
          value={sep}
          options={[
            [",", t("tools.csv.comma")],
            [";", t("tools.csv.semicolon")],
            ["\t", t("tools.csv.tab")],
          ]}
          onChange={setSep}
        />
      </Row>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={10} error={r.error} />
      <OutBox value={r.out} rows={12} />
    </>
  );
}

function when(v: unknown): string | null {
  return typeof v === "number" && Number.isFinite(v) ? fmt.dateTime(new Date(v * 1000).toISOString()) : null;
}

export function Jwt(): JSX.Element {
  const [input, setInput] = useState("");
  const r = useMemo(() => {
    if (!input.trim()) return null;
    try {
      return decodeJwt(input);
    } catch {
      return "error" as const;
    }
  }, [input]);
  const payload = r && r !== "error" ? (r.payload as Record<string, unknown>) : null;
  const exp = payload ? when(payload.exp) : null;
  const iat = payload ? when(payload.iat) : null;
  const expired = payload && typeof payload.exp === "number" && payload.exp * 1000 < Date.now();
  return (
    <>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={5} error={r === "error" ? t("tools.invalid") : null} />
      {r && r !== "error" && (
        <>
          <Row>
            {iat && <span>{t("tools.jwt.issued", { when: iat })}</span>}
            {exp && (
              <span className={expired ? "tools-bad" : "tools-ok"}>
                {expired ? t("tools.jwt.expired", { when: exp }) : t("tools.jwt.expires", { when: exp })}
              </span>
            )}
          </Row>
          <OutBox label={t("tools.jwt.header")} value={JSON.stringify(r.header, null, 2)} rows={5} />
          <OutBox label={t("tools.jwt.payload")} value={JSON.stringify(r.payload, null, 2)} rows={10} />
          <p className="muted">{t("tools.jwt.notChecked")}</p>
        </>
      )}
    </>
  );
}

export function Regex(): JSX.Element {
  const [pattern, setPattern] = useState("");
  const [flags, setFlags] = useState("g");
  const [text, setText] = useState("");
  const [replace, setReplace] = useState("");
  const r = useMemo(() => {
    if (!pattern) return null;
    try {
      const f = flags.includes("g") ? flags : `${flags}g`;
      const re = new RegExp(pattern, f);
      const matches = [...text.matchAll(re)].slice(0, 500);
      return { matches, replaced: text.replace(new RegExp(pattern, flags), replace), error: null };
    } catch (e) {
      return { matches: [], replaced: "", error: String((e as Error).message) };
    }
  }, [pattern, flags, text, replace]);
  return (
    <>
      <div className="tools-two">
        <TextBox label={t("tools.regex.pattern")} value={pattern} onChange={setPattern} rows={1} error={r?.error} />
        <TextBox label={t("tools.regex.flags")} value={flags} onChange={(v) => setFlags(v.replace(/[^dgimsuvy]/g, ""))} rows={1} />
      </div>
      <TextBox label={t("tools.regex.text")} value={text} onChange={setText} rows={8} />
      {r && !r.error && (
        <>
          <p>{t("tools.regex.matches", { n: r.matches.length })}</p>
          <ol className="tools-matches">
            {r.matches.slice(0, 100).map((m, i) => (
              <li key={i}>
                <code>{m[0]}</code>
                <span className="muted"> @{m.index}</span>
                {m.length > 1 && (
                  <span className="muted">
                    {" "}
                    · {t("tools.regex.groups")}: {m.slice(1).map((g) => JSON.stringify(g ?? null)).join(", ")}
                  </span>
                )}
              </li>
            ))}
          </ol>
          <TextBox label={t("tools.regex.replace")} value={replace} onChange={setReplace} rows={1} />
          {replace !== "" && <OutBox label={t("tools.regex.result")} value={r.replaced} rows={6} />}
        </>
      )}
    </>
  );
}
