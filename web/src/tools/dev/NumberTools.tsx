// Getallen, tijd, kleur en netwerk: tijdstempel, talstelsels, kleur, IPv4-subnet en chmod.

import { type JSX, useMemo, useState } from "react";
import { fmt, t } from "../../i18n";
import { Button } from "../../ui/Button";
import { chmod, contrast, parseBig, parseChmod, parseColor, parseMoment, rgbToHsl, subnet, toHex } from "../lib/conv";
import { Check, NumberInput, OutLine, Pick, Row, TextBox } from "../parts";

export function Time(): JSX.Element {
  const [input, setInput] = useState(() => String(Math.floor(Date.now() / 1000)));
  const d = useMemo(() => parseMoment(input), [input]);
  return (
    <>
      <Row>
        <Button icon="history" onClick={() => setInput(String(Math.floor(Date.now() / 1000)))}>
          {t("tools.time.now")}
        </Button>
      </Row>
      <TextBox label={t("tools.time.input")} value={input} onChange={setInput} rows={1} error={input.trim() && !d ? t("tools.time.unknown") : null} />
      {d && (
        <div className="tools-lines">
          <OutLine label={t("tools.time.local")} value={fmt.dateTime(d.toISOString())} />
          <OutLine label={t("tools.time.utc")} value={d.toUTCString()} />
          <OutLine label={t("tools.time.iso")} value={d.toISOString()} />
          <OutLine label={t("tools.time.unixS")} value={String(Math.floor(d.getTime() / 1000))} />
          <OutLine label={t("tools.time.unixMs")} value={String(d.getTime())} />
          <OutLine label={t("tools.time.relative")} value={fmt.relative(d.toISOString())} />
        </div>
      )}
    </>
  );
}

const BASES = [
  [2, "bin"],
  [8, "oct"],
  [10, "dec"],
  [16, "hex"],
  [36, "b36"],
] as const;

export function Base(): JSX.Element {
  const [input, setInput] = useState("255");
  const [from, setFrom] = useState(10);
  const [custom, setCustom] = useState(3);
  const n = useMemo(() => {
    try {
      return input.trim() ? parseBig(input, from) : null;
    } catch {
      return "error" as const;
    }
  }, [input, from]);
  return (
    <>
      <Row>
        <Pick
          label={t("tools.base.from")}
          value={from}
          options={BASES.map(([b, k]) => [b, t(`tools.base.${k}`)] as const)}
          onChange={setFrom}
        />
        <NumberInput label={t("tools.base.custom")} value={custom} min={2} max={36} onChange={setCustom} />
      </Row>
      <TextBox label={t("tools.base.input")} value={input} onChange={setInput} rows={1} error={n === "error" ? t("tools.invalid") : null} />
      {typeof n === "bigint" && (
        <div className="tools-lines">
          {BASES.map(([b, k]) => (
            <OutLine key={b} label={t(`tools.base.${k}`)} value={n.toString(b)} />
          ))}
          <OutLine label={`${t("tools.base.custom")}: ${custom}`} value={n.toString(custom)} />
        </div>
      )}
    </>
  );
}

export function Color(): JSX.Element {
  const [input, setInput] = useState("#1d5fd1");
  const c = useMemo(() => parseColor(input), [input]);
  const hsl = c ? rgbToHsl(c) : null;
  const white = { r: 255, g: 255, b: 255, a: 1 };
  const black = { r: 0, g: 0, b: 0, a: 1 };
  return (
    <>
      <Row>
        <TextBox label={t("tools.color.input")} value={input} onChange={setInput} rows={1} error={input.trim() && !c ? t("tools.invalid") : null} />
        <label className="tools-pick">
          {t("tools.color.picker")}
          <input type="color" value={c ? toHex({ ...c, a: 1 }) : "#000000"} onChange={(e) => setInput(e.target.value)} />
        </label>
      </Row>
      {c && hsl && (
        <>
          <div className="tools-swatch" style={{ background: toHex(c) }} aria-hidden="true" />
          <div className="tools-lines">
            <OutLine label={t("tools.color.hex")} value={toHex(c)} />
            <OutLine label={t("tools.color.rgb")} value={c.a < 1 ? `rgb(${c.r} ${c.g} ${c.b} / ${c.a})` : `rgb(${c.r}, ${c.g}, ${c.b})`} />
            <OutLine label={t("tools.color.hsl")} value={c.a < 1 ? `hsl(${hsl.h} ${hsl.s}% ${hsl.l}% / ${c.a})` : `hsl(${hsl.h}, ${hsl.s}%, ${hsl.l}%)`} />
          </div>
          <p>{t("tools.color.contrastWhite", { v: contrast(c, white) })}</p>
          <p>{t("tools.color.contrastBlack", { v: contrast(c, black) })}</p>
        </>
      )}
    </>
  );
}

export function Subnet(): JSX.Element {
  const [input, setInput] = useState("192.168.10.0/24");
  const s = useMemo(() => {
    try {
      return subnet(input);
    } catch {
      return null;
    }
  }, [input]);
  return (
    <>
      <TextBox label={t("tools.subnet.input")} value={input} onChange={setInput} rows={1} error={input.trim() && !s ? t("tools.invalid") : null} />
      {s && (
        <div className="tools-lines">
          <OutLine label={t("tools.subnet.network")} value={`${s.network}/${s.prefix}`} />
          <OutLine label={t("tools.subnet.mask")} value={s.mask} />
          <OutLine label={t("tools.subnet.wildcard")} value={s.wildcard} />
          <OutLine label={t("tools.subnet.broadcast")} value={s.broadcast} />
          <OutLine label={t("tools.subnet.first")} value={s.first} />
          <OutLine label={t("tools.subnet.last")} value={s.last} />
          <OutLine label={t("tools.subnet.hosts")} value={fmt.number(s.hosts)} />
          <OutLine label={t("tools.subnet.cls")} value={`${s.cls} · ${s.private ? t("tools.subnet.private") : t("tools.subnet.public")}`} />
        </div>
      )}
    </>
  );
}

const WHO = ["owner", "group", "others"] as const;
const WHAT = ["read", "write", "exec"] as const;

export function Chmod(): JSX.Element {
  const [bits, setBits] = useState<boolean[][]>(() => parseChmod("755")!);
  const [typed, setTyped] = useState("");
  const r = chmod(bits);
  return (
    <>
      <table className="tools-chmod">
        <thead>
          <tr>
            <th />
            {WHAT.map((w) => (
              <th key={w} scope="col">
                {t(`tools.chmod.${w}`)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {WHO.map((who, g) => (
            <tr key={who}>
              <th scope="row">{t(`tools.chmod.${who}`)}</th>
              {WHAT.map((w, i) => (
                <td key={w}>
                  <Check
                    hideLabel
                    label={`${t(`tools.chmod.${who}`)}: ${t(`tools.chmod.${w}`)}`}
                    checked={bits[g][i]}
                    onChange={(v) => setBits(bits.map((row, gg) => row.map((b, ii) => (gg === g && ii === i ? v : b))))}
                  />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <TextBox
        label={t("tools.chmod.input")}
        value={typed}
        rows={1}
        onChange={(v) => {
          setTyped(v);
          const p = parseChmod(v);
          if (p) setBits(p);
        }}
        error={typed.trim() && !parseChmod(typed) ? t("tools.invalid") : null}
      />
      <div className="tools-lines">
        <OutLine label={t("tools.chmod.octal")} value={r.octal} />
        <OutLine label={t("tools.chmod.symbolic")} value={r.symbolic} />
        <OutLine label={t("tools.chmod.command")} value={`chmod ${r.octal} ${t("tools.chmod.file")}`} />
      </div>
    </>
  );
}
