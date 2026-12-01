// Kleurcontrast: tekstkleur op achtergrond, met het oordeel van WCAG 2.2 (alles in de browser).

import { type JSX, useMemo, useState } from "react";
import { t } from "../../i18n";
import { Button } from "../../ui/Button";
import { contrast, contrastRatio, parseColor, toHex, wcag } from "../lib/conv";
import { Row, TextBox } from "../parts";

function ColorField({ label, value, onChange }: { label: string; value: string; onChange(v: string): void }): JSX.Element {
  const c = parseColor(value);
  return (
    <Row>
      <TextBox label={label} value={value} onChange={onChange} rows={1} error={value.trim() && !c ? t("tools.invalid") : null} />
      <label className="tools-pick">
        {t("tools.color.picker")}
        <input type="color" value={c ? toHex({ ...c, a: 1 }) : "#000000"} onChange={(e) => onChange(e.target.value)} />
      </label>
    </Row>
  );
}

export function Contrast(): JSX.Element {
  const [fg, setFg] = useState("#1d5fd1");
  const [bg, setBg] = useState("#ffffff");
  const r = useMemo(() => {
    const a = parseColor(fg);
    const b = parseColor(bg);
    if (!a || !b) return null;
    return { a, b, ratio: contrast(a, b), verdict: wcag(contrastRatio(a, b)) };
  }, [fg, bg]);
  const mark = (ok: boolean) => (ok ? t("tools.contrast.pass") : t("tools.contrast.fail"));

  return (
    <>
      <ColorField label={t("tools.contrast.fg")} value={fg} onChange={setFg} />
      <ColorField label={t("tools.contrast.bg")} value={bg} onChange={setBg} />
      {r && (
        <>
          <div className="tools-contrast-sample" style={{ color: toHex({ ...r.a, a: 1 }), background: toHex({ ...r.b, a: 1 }) }}>
            <p className="tools-contrast-big">{t("tools.contrast.sampleBig")}</p>
            <p>{t("tools.contrast.sample")}</p>
          </div>
          <p className="tools-contrast-ratio">{t("tools.contrast.ratio", { v: r.ratio })}</p>
          <table className="tools-table">
            <tbody>
              <tr>
                <th scope="row">{t("tools.contrast.aa")}</th>
                <td>{mark(r.verdict.aa)}</td>
              </tr>
              <tr>
                <th scope="row">{t("tools.contrast.aaLarge")}</th>
                <td>{mark(r.verdict.aaLarge)}</td>
              </tr>
              <tr>
                <th scope="row">{t("tools.contrast.aaa")}</th>
                <td>{mark(r.verdict.aaa)}</td>
              </tr>
              <tr>
                <th scope="row">{t("tools.contrast.aaaLarge")}</th>
                <td>{mark(r.verdict.aaaLarge)}</td>
              </tr>
              <tr>
                <th scope="row">{t("tools.contrast.ui")}</th>
                <td>{mark(r.verdict.ui)}</td>
              </tr>
            </tbody>
          </table>
          <Button
            onClick={() => {
              setFg(bg);
              setBg(fg);
            }}
          >
            {t("tools.contrast.swap")}
          </Button>
        </>
      )}
      <p className="muted">{t("tools.contrast.hint")}</p>
    </>
  );
}
