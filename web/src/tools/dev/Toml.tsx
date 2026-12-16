// TOML naar JSON en terug (lib/toml.ts), alles in de browser.

import { type JSX, useMemo, useState } from "react";
import { locale, t } from "../../i18n";
import { parseToml, toToml } from "../lib/toml";
import { OutBox, Pick, Row, TextBox } from "../parts";

type Way = "toJson" | "toToml";

const START = '[server]\nnaam = "platform"\npoorten = [80, 443]\n\n[[gebruiker]]\nnaam = "jonas"\nbeheerder = true\n';
const START_EN = '[server]\nname = "platform"\nports = [80, 443]\n\n[[user]]\nname = "jonas"\nadmin = true\n';

export function Toml(): JSX.Element {
  const [way, setWay] = useState<Way>("toJson");
  const [input, setInput] = useState(() => (locale() === "en" ? START_EN : START));
  const r = useMemo(() => {
    if (!input.trim()) return { out: "", error: null };
    try {
      return { out: way === "toJson" ? JSON.stringify(parseToml(input), null, 2) : toToml(JSON.parse(input)), error: null };
    } catch (e) {
      return { out: "", error: (e as Error).message };
    }
  }, [input, way]);
  return (
    <>
      <Row>
        <Pick
          label={t("tools.toml.way")}
          value={way}
          options={[
            ["toJson", t("tools.toml.toJson")],
            ["toToml", t("tools.toml.toToml")],
          ]}
          onChange={(v) => {
            // Het resultaat wordt de nieuwe invoer: zo ga je makkelijk heen en terug
            if (r.out) setInput(r.out);
            setWay(v);
          }}
        />
      </Row>
      <TextBox label={way === "toJson" ? "TOML" : "JSON"} value={input} onChange={setInput} rows={12} error={r.error} />
      <OutBox label={way === "toJson" ? "JSON" : "TOML"} value={r.out} rows={14} />
      <p className="muted">{t("tools.toml.hint")}</p>
    </>
  );
}
