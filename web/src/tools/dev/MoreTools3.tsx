// De derde reeks hulpjes uit IT-Tools: JSON vergelijken, SQL opmaken, user-agent lezen en
// toetscodes. Alles in de browser; het rekenwerk staat in lib/more2.ts.

import { type JSX, type KeyboardEvent, useId, useMemo, useState } from "react";
import { fmt, locale, t } from "../../i18n";
import { checkIban, compareLists, formatSql, jsonDiff, parseUserAgent, passwordStrength, percentChange, percentOf, whatPercent } from "../lib/more2";
import { Check, OutBox, OutLine, Pick, Row, TextBox } from "../parts";

function parse(text: string): { value?: unknown; error: string | null } {
  if (!text.trim()) return { error: null };
  try {
    return { value: JSON.parse(text), error: null };
  } catch (e) {
    return { error: (e as Error).message };
  }
}

const show = (v: unknown) => (v === undefined ? "" : JSON.stringify(v));

export function JsonDiff(): JSX.Element {
  const [a, setA] = useState('{\n  "naam": "platform",\n  "poorten": [80, 443]\n}');
  const [b, setB] = useState('{\n  "naam": "platform",\n  "poorten": [443],\n  "tls": true\n}');
  const pa = parse(a);
  const pb = parse(b);
  const changes = useMemo(
    () => (pa.error || pb.error || !a.trim() || !b.trim() ? null : jsonDiff(pa.value, pb.value)),
    [a, b, pa.error, pb.error],
  );
  return (
    <>
      <div className="tools-two">
        <TextBox label={t("tools.jsondiff.a")} value={a} onChange={setA} rows={10} error={pa.error} />
        <TextBox label={t("tools.jsondiff.b")} value={b} onChange={setB} rows={10} error={pb.error} />
      </div>
      {changes &&
        (changes.length ? (
          <table className="tools-table">
            <thead>
              <tr>
                <th scope="col">{t("tools.jsondiff.path")}</th>
                <th scope="col">{t("tools.jsondiff.kind")}</th>
                <th scope="col">{t("tools.jsondiff.a")}</th>
                <th scope="col">{t("tools.jsondiff.b")}</th>
              </tr>
            </thead>
            <tbody>
              {changes.map((c) => (
                <tr key={`${c.path}-${c.kind}`}>
                  <td>
                    <code>{c.path}</code>
                  </td>
                  <td>{t(`tools.jsondiff.${c.kind}`)}</td>
                  <td>
                    <code>{show(c.from)}</code>
                  </td>
                  <td>
                    <code>{show(c.to)}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p>{t("tools.jsondiff.same")}</p>
        ))}
    </>
  );
}

export function SqlFormat(): JSX.Element {
  const [input, setInput] = useState(() =>
    locale() === "en"
      ? "select id, name from users where active = true and role = 'admin' order by name"
      : "select id, naam from gebruikers where actief = true and rol = 'admin' order by naam",
  );
  const [indent, setIndent] = useState<number>(2);
  const out = useMemo(() => (input.trim() ? formatSql(input, indent) : ""), [input, indent]);
  return (
    <>
      <Row>
        <Pick
          label={t("tools.json.indent")}
          value={indent}
          options={[
            [2, "2"],
            [4, "4"],
          ]}
          onChange={setIndent}
        />
      </Row>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={6} />
      <OutBox value={out} rows={12} />
    </>
  );
}

export function UserAgentTool(): JSX.Element {
  const [ua, setUa] = useState(() => navigator.userAgent);
  const r = useMemo(() => parseUserAgent(ua), [ua]);
  const dash = (v: string) => v || "–";
  return (
    <>
      <TextBox label={t("tools.ua.input")} value={ua} onChange={setUa} rows={3} />
      <OutLine label={t("tools.ua.browser")} value={dash(`${r.browser} ${r.version}`.trim())} />
      <OutLine label={t("tools.ua.engine")} value={dash(r.engine)} />
      <OutLine label={t("tools.ua.os")} value={dash(r.os)} />
      <OutLine label={t("tools.ua.device")} value={t(`tools.ua.devices.${r.device}`)} />
    </>
  );
}

interface KeyInfo {
  key: string;
  code: string;
  keyCode: number;
  location: number;
  mods: string;
}

export function KeyCodes(): JSX.Element {
  const [k, setK] = useState<KeyInfo | null>(null);
  function down(e: KeyboardEvent<HTMLDivElement>): void {
    // Tab blijft werken: anders kom je het vak niet meer uit
    if (e.key === "Tab") return;
    e.preventDefault();
    const mods = [e.ctrlKey && "Ctrl", e.altKey && "Alt", e.shiftKey && "Shift", e.metaKey && "Meta"].filter(Boolean).join(" + ");
    setK({ key: e.key, code: e.code, keyCode: e.keyCode, location: e.location, mods });
  }
  return (
    <>
      {/* biome-ignore lint/a11y/noNoninteractiveTabindex: het vak vangt toetsen op, zoals een invoerveld */}
      <div className="tools-keybox" tabIndex={0} role="textbox" aria-label={t("tools.keys.box")} onKeyDown={down}>
        {k ? <kbd>{k.key === " " ? "Space" : k.key}</kbd> : <span className="muted">{t("tools.keys.box")}</span>}
      </div>
      {k && (
        <>
          <OutLine label="event.key" value={k.key} />
          <OutLine label="event.code" value={k.code} />
          <OutLine label="event.keyCode" value={String(k.keyCode)} />
          <OutLine label="event.location" value={String(k.location)} />
          <OutLine label={t("tools.keys.mods")} value={k.mods || "–"} />
        </>
      )}
    </>
  );
}

function duration(seconds: number): string {
  if (seconds < 1) return t("tools.pw.instant");
  const units: [number, string][] = [
    [31_557_600 * 1000, "tools.pw.millennia"],
    [31_557_600, "tools.pw.years"],
    [86_400, "tools.pw.days"],
    [3600, "tools.pw.hours"],
    [60, "tools.pw.minutes"],
    [1, "tools.pw.seconds"],
  ];
  const [size, key] = units.find(([u]) => seconds >= u) ?? units[units.length - 1];
  const n = seconds / size;
  return t(key as "tools.pw.seconds", { n: n > 1e6 ? n.toExponential(1) : fmt.number(Math.round(n)) });
}

export function PasswordStrength(): JSX.Element {
  const id = useId();
  const [pw, setPw] = useState("");
  const [show, setShow] = useState(false);
  const s = useMemo(() => passwordStrength(pw), [pw]);
  return (
    <>
      <Row>
        <span className="tools-pick">
          <label htmlFor={id}>{t("tools.pw.input")}</label>
          <input id={id} type={show ? "text" : "password"} value={pw} autoComplete="off" spellCheck={false} onChange={(e) => setPw(e.target.value)} />
        </span>
        <Check label={t("tools.pw.show")} checked={show} onChange={setShow} />
      </Row>
      <p className="muted">{t("tools.pw.local")}</p>
      {pw && (
        <>
          <OutLine label={t("tools.pw.strength")} value={t(`tools.pw.labels.${s.label}`)} />
          <OutLine label={t("tools.pw.bits")} value={String(s.bits)} />
          <OutLine label={t("tools.pw.time")} value={duration(s.seconds)} />
          {s.notes.length > 0 && (
            <ul>
              {s.notes.map((n) => (
                <li key={n}>{t(`tools.pw.notes.${n as "short"}`)}</li>
              ))}
            </ul>
          )}
        </>
      )}
    </>
  );
}

const pct = (v: number) => (Number.isFinite(v) ? `${fmt.number(Math.round(v * 100) / 100)}` : "–");

function Decimal({ label, value, onChange }: { label: string; value: number; onChange(v: number): void }): JSX.Element {
  const id = useId();
  return (
    <span className="tools-pick">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="number"
        step="any"
        value={value}
        onChange={(e) => {
          const n = Number(e.target.value);
          if (Number.isFinite(n)) onChange(n);
        }}
      />
    </span>
  );
}

export function Percentage(): JSX.Element {
  const [a, setA] = useState(21);
  const [b, setB] = useState(200);
  return (
    <>
      <Row>
        <Decimal label="X" value={a} onChange={setA} />
        <Decimal label="Y" value={b} onChange={setB} />
      </Row>
      <OutLine label={t("tools.percent.of")} value={pct(percentOf(a, b))} />
      <OutLine label={t("tools.percent.what")} value={`${pct(whatPercent(a, b))} %`} />
      <OutLine label={t("tools.percent.change")} value={`${pct(percentChange(a, b))} %`} />
    </>
  );
}

export function Iban(): JSX.Element {
  const [input, setInput] = useState("BE68 5390 0754 7034");
  const r = useMemo(() => (input.trim() ? checkIban(input) : null), [input]);
  return (
    <>
      <TextBox label="IBAN" value={input} onChange={setInput} rows={1} />
      {r && (
        <>
          <OutLine label={t("tools.iban.result")} value={r.ok ? t("tools.iban.ok") : t(`tools.iban.bad.${r.reason as "checksum"}`)} />
          <OutLine label={t("tools.iban.country")} value={r.country} />
          <OutLine label={t("tools.iban.formatted")} value={r.formatted} />
        </>
      )}
    </>
  );
}

export function ListCompareTool(): JSX.Element {
  const [a, setA] = useState("appel\npeer\nkiwi");
  const [b, setB] = useState("kiwi\nbanaan\npeer");
  const [ignoreCase, setIgnoreCase] = useState(true);
  const r = useMemo(() => compareLists(a, b, ignoreCase), [a, b, ignoreCase]);
  return (
    <>
      <div className="tools-two">
        <TextBox label={t("tools.lists.a")} value={a} onChange={setA} rows={8} />
        <TextBox label={t("tools.lists.b")} value={b} onChange={setB} rows={8} />
      </div>
      <Check label={t("tools.lists.ignoreCase")} checked={ignoreCase} onChange={setIgnoreCase} />
      <div className="tools-two">
        <OutBox label={t("tools.lists.onlyA", { n: r.onlyA.length })} value={r.onlyA.join("\n")} rows={6} />
        <OutBox label={t("tools.lists.onlyB", { n: r.onlyB.length })} value={r.onlyB.join("\n")} rows={6} />
        <OutBox label={t("tools.lists.both", { n: r.both.length })} value={r.both.join("\n")} rows={6} />
        <OutBox label={t("tools.lists.union", { n: r.union.length })} value={r.union.join("\n")} rows={6} />
      </div>
    </>
  );
}
