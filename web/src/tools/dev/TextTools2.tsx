// Tekst-hulpjes uit IT-Tools: numeronym, tekst verbergen en tekens bekijken (lib/text2.ts).

import { type JSX, useMemo, useState } from "react";
import { type MessageKey, t } from "../../i18n";
import { inspectChars, numeronym, obfuscate } from "../lib/text2";
import { Check, NumberInput, OutBox, Row, TextBox } from "../parts";

export function Numeronym(): JSX.Element {
  const [input, setInput] = useState("internationalization localization accessibility");
  return (
    <>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={3} mono={false} />
      <OutBox value={numeronym(input)} rows={3} />
    </>
  );
}

export function Obfuscate(): JSX.Element {
  const [input, setInput] = useState("");
  const [keep, setKeep] = useState(4);
  const [keepEnd, setKeepEnd] = useState(0);
  const [spaces, setSpaces] = useState(true);
  return (
    <>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={2} />
      <Row>
        <NumberInput label={t("tools.obfuscate.keep")} value={keep} min={0} max={100} onChange={setKeep} />
        <NumberInput label={t("tools.obfuscate.keepEnd")} value={keepEnd} min={0} max={100} onChange={setKeepEnd} />
        <Check label={t("tools.obfuscate.spaces")} checked={spaces} onChange={setSpaces} />
      </Row>
      <OutBox value={obfuscate(input, keep, keepEnd, "*", spaces)} rows={2} />
    </>
  );
}

export function Chars(): JSX.Element {
  const [input, setInput] = useState("Café​ ✓");
  const list = useMemo(() => inspectChars(input), [input]);
  return (
    <>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={2} />
      <p className="muted">{t("tools.chars.count", { n: list.length })}</p>
      {list.length > 0 && (
        <table className="tools-chmod">
          <thead>
            <tr>
              <th scope="col">{t("tools.chars.char")}</th>
              <th scope="col">{t("tools.chars.code")}</th>
              <th scope="col">{t("tools.chars.utf8")}</th>
              <th scope="col">{t("tools.chars.kind")}</th>
            </tr>
          </thead>
          <tbody>
            {list.map((c, i) => (
              <tr key={`${i}-${c.code}`}>
                <td className="tools-mono">{c.kind === "control" || c.kind === "space" ? "·" : c.char}</td>
                <td className="tools-mono">{c.code}</td>
                <td className="tools-mono">{c.utf8}</td>
                <td>{t(`tools.chars.kinds.${c.kind}` as MessageKey)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
