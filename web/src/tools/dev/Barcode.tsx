// Streepjescode maken (lib/barcode.ts): Code 128 of EAN-13, als SVG, alles in de browser.

import { type JSX, useMemo, useState } from "react";
import { t } from "../../i18n";
import { Button } from "../../ui/Button";
import { BarcodeError, code128, ean13, toSvg } from "../lib/barcode";
import { svgToPng } from "../lib/svgpng";
import { Check, CopyButton, downloadBlob, NumberInput, Pick, Row, TextBox } from "../parts";

type Kind = "code128" | "ean13";

export function Barcode(): JSX.Element {
  const [kind, setKind] = useState<Kind>("code128");
  const [text, setText] = useState("PLATFORM-0001");
  const [height, setHeight] = useState(80);
  const [module, setModule] = useState(2);
  const [caption, setCaption] = useState(true);

  const r = useMemo(() => {
    const value = text.trim();
    if (!value) return { svg: "", error: null };
    try {
      const { modules, label } = kind === "ean13" ? (({ modules, digits }) => ({ modules, label: digits }))(ean13(value)) : { modules: code128(value), label: value };
      return { svg: toSvg(modules, label, { module, height, text: caption }), error: null };
    } catch (e) {
      const code = e instanceof BarcodeError ? e.code : "chars";
      return { svg: "", error: t(`tools.barcode.err.${code}`) };
    }
  }, [text, kind, height, module, caption]);

  return (
    <>
      <Row>
        <Pick
          label={t("tools.barcode.kind")}
          value={kind}
          options={[
            ["code128", "Code 128"],
            ["ean13", "EAN-13"],
          ]}
          onChange={(v) => {
            setKind(v);
            if (v === "ean13" && !/^\d{12,13}$/.test(text.trim())) setText("400638133393");
          }}
        />
        <NumberInput label={t("tools.barcode.height")} value={height} min={20} max={300} onChange={setHeight} />
        <NumberInput label={t("tools.barcode.module")} value={module} min={1} max={6} onChange={setModule} />
        <Check label={t("tools.barcode.caption")} checked={caption} onChange={setCaption} />
      </Row>
      <TextBox label={kind === "ean13" ? t("tools.barcode.digits") : t("tools.barcode.text")} value={text} onChange={setText} rows={1} error={r.error} />
      {r.svg && (
        <>
          <img className="tools-qr" src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(r.svg)}`} alt={t("tools.barcode.alt")} />
          <Row>
            <Button icon="download" onClick={() => downloadBlob(new Blob([r.svg], { type: "image/svg+xml" }), `${kind}.svg`)}>
              {t("tools.download")}
            </Button>
            <Button icon="download" onClick={() => void svgToPng(r.svg, 4).then((png) => downloadBlob(png, `${kind}.png`))}>
              {t("tools.qr.png")}
            </Button>
            <CopyButton text={r.svg} label={t("tools.barcode.copySvg")} />
          </Row>
        </>
      )}
      <p className="muted">{t("tools.barcode.hint")}</p>
    </>
  );
}
