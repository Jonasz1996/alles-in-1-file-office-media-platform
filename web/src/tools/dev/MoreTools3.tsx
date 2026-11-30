// De derde reeks hulpjes uit IT-Tools: JSON vergelijken, SQL opmaken, user-agent lezen en
// toetscodes. Alles in de browser; het rekenwerk staat in lib/more2.ts.

import { type JSX, type KeyboardEvent, useMemo, useState } from "react";
import { t } from "../../i18n";
import { formatSql, jsonDiff, parseUserAgent } from "../lib/more2";
import { OutBox, OutLine, Pick, Row, TextBox } from "../parts";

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
  const [input, setInput] = useState("select id, naam from gebruikers where actief = true and rol = 'admin' order by naam");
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
