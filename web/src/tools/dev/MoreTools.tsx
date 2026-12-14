// Meer hulpjes zoals in IT-Tools, zodat die container weg kan: TOTP, Basic-auth, cron, datums,
// eenheden, Romeinse cijfers, NATO-alfabet, tekst als bits, JSON naar YAML, XML, docker run naar
// compose, IPv6, MAC-adressen, rekenmachine, HTTP-statuscodes en MIME-types. Het rekenwerk staat
// in lib/more.ts.

import { type JSX, useEffect, useMemo, useState } from "react";
import { api } from "../../api";
import { errorText, fmt, t } from "../../i18n";
import { pluginOn } from "../../plugins";
import { Button } from "../../ui/Button";
import { bytesToBase64 } from "../lib/conv";
import {
  base32Encode,
  basicAuth,
  calc,
  convertUnit,
  dateDiff,
  dockerRunToCompose,
  formatMac,
  formatXml,
  fromRoman,
  HTTP_STATUS,
  ipv6Compress,
  ipv6Expand,
  ipv6Kind,
  isoWeek,
  type MacStyle,
  MIME,
  nato,
  nextRuns,
  parseIpv6,
  parseMac,
  randomMac,
  randomUla,
  type TextForm,
  textFrom,
  textTo,
  toRoman,
  totp,
  otpauthUri,
  toYaml,
  UNITS,
  type UnitGroup,
} from "../lib/more";
import { Check, NumberInput, OutBox, OutLine, Pick, Row, TextBox } from "../parts";

function useNow(ms: number): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), ms);
    return () => window.clearInterval(id);
  }, [ms]);
  return now;
}

function newSecret(): string {
  return base32Encode(crypto.getRandomValues(new Uint8Array(20)));
}

export function Totp(): JSX.Element {
  const [secret, setSecret] = useState(newSecret);
  const [label, setLabel] = useState("jonas");
  const [issuer, setIssuer] = useState("Platform");
  const now = useNow(1000);
  const r = useMemo(() => {
    if (!secret.trim()) return null;
    try {
      return { prev: totp(secret, now - 30_000), cur: totp(secret, now), next: totp(secret, now + 30_000) };
    } catch {
      return "error" as const;
    }
  }, [secret, now]);
  const left = 30 - (Math.floor(now / 1000) % 30);
  return (
    <>
      <Row>
        <Button icon="rotate" onClick={() => setSecret(newSecret())}>
          {t("tools.totp.new")}
        </Button>
      </Row>
      <TextBox label={t("tools.totp.secret")} value={secret} onChange={setSecret} rows={1} error={r === "error" ? t("tools.totp.badSecret") : null} />
      {r && r !== "error" && (
        <div className="tools-lines">
          <OutLine label={t("tools.totp.now", { s: left })} value={r.cur} />
          <OutLine label={t("tools.totp.prev")} value={r.prev} />
          <OutLine label={t("tools.totp.next")} value={r.next} />
        </div>
      )}
      <div className="tools-two">
        <TextBox label={t("tools.totp.label")} value={label} onChange={setLabel} rows={1} />
        <TextBox label={t("tools.totp.issuer")} value={issuer} onChange={setIssuer} rows={1} />
      </div>
      {r && r !== "error" && <OutLine label={t("tools.totp.uri")} value={otpauthUri(secret, label, issuer)} />}
      <p className="muted">{t("tools.totp.hint")}</p>
    </>
  );
}

export function BasicAuth(): JSX.Element {
  const [user, setUser] = useState("");
  const [pass, setPass] = useState("");
  const header = user || pass ? basicAuth(user, pass) : "";
  return (
    <>
      <div className="tools-two">
        <TextBox label={t("tools.basicauth.user")} value={user} onChange={setUser} rows={1} />
        <TextBox label={t("tools.basicauth.pass")} value={pass} onChange={setPass} rows={1} />
      </div>
      {header && (
        <div className="tools-lines">
          <OutLine label={t("tools.basicauth.header")} value={`Authorization: ${header}`} />
          <OutLine label={t("tools.basicauth.value")} value={header} />
        </div>
      )}
    </>
  );
}

export function Cron(): JSX.Element {
  const [expr, setExpr] = useState("*/15 9-17 * * mon-fri");
  const r = useMemo(() => {
    try {
      return nextRuns(expr, new Date(), 8);
    } catch {
      return null;
    }
  }, [expr]);
  return (
    <>
      <TextBox label={t("tools.cron.expr")} value={expr} onChange={setExpr} rows={1} error={expr.trim() && !r ? t("tools.cron.bad") : null} />
      <p className="muted">{t("tools.cron.fields")}</p>
      {r && (
        <>
          <h3>{t("tools.cron.next")}</h3>
          {r.length ? (
            <ol className="tools-matches">
              {r.map((d) => (
                <li key={d.getTime()}>{fmt.dateTime(d.toISOString())}</li>
              ))}
            </ol>
          ) : (
            <p>{t("tools.cron.never")}</p>
          )}
        </>
      )}
    </>
  );
}

function localInput(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function DateCalc(): JSX.Element {
  const [a, setA] = useState(() => localInput(new Date()));
  const [b, setB] = useState(() => localInput(new Date(Date.now() + 30 * 86_400_000)));
  const [add, setAdd] = useState(14);
  const da = new Date(a);
  const db = new Date(b);
  const ok = !Number.isNaN(da.getTime()) && !Number.isNaN(db.getTime());
  const d = ok ? dateDiff(da, db) : null;
  const plus = ok ? new Date(da.getTime() + add * 86_400_000) : null;
  return (
    <>
      <div className="tools-two">
        <label className="tools-box">
          {t("tools.dates.from")}
          <input type="datetime-local" value={a} onChange={(e) => setA(e.target.value)} />
        </label>
        <label className="tools-box">
          {t("tools.dates.to")}
          <input type="datetime-local" value={b} onChange={(e) => setB(e.target.value)} />
        </label>
      </div>
      {d && (
        <div className="tools-lines">
          <OutLine label={t("tools.dates.diff")} value={`${d.negative ? "−" : ""}${t("tools.dates.ymd", { y: d.years, m: d.months, d: d.days })}`} />
          <OutLine label={t("tools.dates.days")} value={fmt.number(d.totalDays)} />
          <OutLine label={t("tools.dates.weeks")} value={fmt.number(d.weeks)} />
          <OutLine label={t("tools.dates.workdays")} value={fmt.number(d.workdays)} />
          <OutLine label={t("tools.dates.hours")} value={fmt.number(d.totalHours)} />
          <OutLine label={t("tools.dates.minutes")} value={fmt.number(d.totalMinutes)} />
          <OutLine label={t("tools.dates.week")} value={t("tools.dates.weekOf", { ...isoWeek(da) })} />
        </div>
      )}
      <Row>
        <NumberInput label={t("tools.dates.addDays")} value={add} min={-100000} max={100000} onChange={setAdd} />
      </Row>
      {plus && <OutLine label={t("tools.dates.result")} value={fmt.dateTime(plus.toISOString())} />}
    </>
  );
}

const GROUPS = Object.keys(UNITS) as UnitGroup[];

export function Units(): JSX.Element {
  const [group, setGroup] = useState<UnitGroup>("length");
  const [value, setValue] = useState("1");
  const [from, setFrom] = useState("km");
  const units = Object.keys(UNITS[group]);
  const src = units.includes(from) ? from : units[0];
  const n = Number(value.replace(",", "."));
  return (
    <>
      <Row>
        <Pick label={t("tools.units.group")} value={group} options={GROUPS.map((g) => [g, t(`tools.units.${g}`)] as const)} onChange={setGroup} />
        <Pick label={t("tools.units.from")} value={src} options={units.map((u) => [u, u] as const)} onChange={setFrom} />
      </Row>
      <TextBox label={t("tools.input")} value={value} onChange={setValue} rows={1} error={value.trim() && !Number.isFinite(n) ? t("tools.invalid") : null} />
      {value.trim() && Number.isFinite(n) && (
        <div className="tools-lines">
          {units
            .filter((u) => u !== src)
            .map((u) => (
              <OutLine key={u} label={u} value={String(Number(convertUnit(group, n, src, u).toPrecision(10)))} />
            ))}
        </div>
      )}
    </>
  );
}

export function Roman(): JSX.Element {
  const [input, setInput] = useState("2026");
  const out = useMemo(() => {
    const s = input.trim();
    if (!s) return "";
    try {
      return /^\d+$/.test(s) ? toRoman(Number(s)) : String(fromRoman(s));
    } catch {
      return null;
    }
  }, [input]);
  return (
    <>
      <TextBox label={t("tools.roman.input")} value={input} onChange={setInput} rows={1} error={out === null ? t("tools.roman.bad") : null} />
      {out && <OutLine label={t("tools.output")} value={out} />}
    </>
  );
}

export function Nato(): JSX.Element {
  const [input, setInput] = useState("");
  return (
    <>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={2} mono={false} />
      <OutBox value={nato(input)} rows={4} />
    </>
  );
}

const FORMS: readonly TextForm[] = ["binary", "hex", "decimal", "unicode"];

export function TextBits(): JSX.Element {
  const [input, setInput] = useState("Hallo");
  const [form, setForm] = useState<TextForm>("binary");
  const [back, setBack] = useState(false);
  const out = useMemo(() => {
    try {
      return back ? textFrom(form, input) : textTo(form, input);
    } catch {
      return null;
    }
  }, [input, form, back]);
  return (
    <>
      <Row>
        <Pick label={t("tools.bits.form")} value={form} options={FORMS.map((f) => [f, t(`tools.bits.${f}`)] as const)} onChange={setForm} />
        <Check label={t("tools.bits.back")} checked={back} onChange={setBack} />
      </Row>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={4} error={out === null ? t("tools.invalid") : null} />
      <OutBox value={out ?? ""} rows={6} />
    </>
  );
}

export function Yaml(): JSX.Element {
  const [input, setInput] = useState('{\n  "naam": "platform",\n  "poorten": [80, 443]\n}');
  const r = useMemo(() => {
    if (!input.trim()) return { out: "", error: null };
    try {
      return { out: toYaml(JSON.parse(input)), error: null };
    } catch (e) {
      return { out: "", error: (e as Error).message };
    }
  }, [input]);
  return (
    <>
      <TextBox label={t("tools.yaml.json")} value={input} onChange={setInput} rows={10} error={r.error} />
      <OutBox label="YAML" value={r.out} rows={12} />
    </>
  );
}

export function Xml(): JSX.Element {
  const [input, setInput] = useState("");
  const [indent, setIndent] = useState<number>(2);
  const r = useMemo(() => {
    if (!input.trim()) return "";
    try {
      return formatXml(input, indent);
    } catch {
      return null;
    }
  }, [input, indent]);
  return (
    <>
      <Row>
        <Pick
          label={t("tools.json.indent")}
          value={indent}
          options={[
            [2, "2"],
            [4, "4"],
            [0, t("tools.xml.oneLine")],
          ]}
          onChange={setIndent}
        />
      </Row>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={10} error={r === null ? t("tools.xml.bad") : null} />
      <OutBox value={r ?? ""} rows={12} />
    </>
  );
}

export function Docker(): JSX.Element {
  const [input, setInput] = useState("docker run -d --name web -p 8080:80 -v /srv/www:/usr/share/nginx/html:ro --restart unless-stopped nginx:1.27");
  const r = useMemo(() => {
    if (!input.trim()) return null;
    try {
      return dockerRunToCompose(input);
    } catch {
      return "error" as const;
    }
  }, [input]);
  return (
    <>
      <TextBox label={t("tools.docker.input")} value={input} onChange={setInput} rows={4} error={r === "error" ? t("tools.docker.bad") : null} />
      <OutBox label="docker-compose.yml" value={r && r !== "error" ? r.yaml : ""} rows={14} />
      {r && r !== "error" && r.skipped.length > 0 && <p className="muted">{t("tools.docker.skipped", { n: r.skipped.length })}</p>}
    </>
  );
}

export function Ipv6(): JSX.Element {
  const [input, setInput] = useState("2001:db8::1");
  const [ula, setUla] = useState(() => randomUla());
  const g = useMemo(() => {
    try {
      return input.trim() ? parseIpv6(input) : null;
    } catch {
      return "error" as const;
    }
  }, [input]);
  return (
    <>
      <TextBox label={t("tools.ipv6.input")} value={input} onChange={setInput} rows={1} error={g === "error" ? t("tools.invalid") : null} />
      {g && g !== "error" && (
        <div className="tools-lines">
          <OutLine label={t("tools.ipv6.short")} value={ipv6Compress(g)} />
          <OutLine label={t("tools.ipv6.long")} value={ipv6Expand(g)} />
          <OutLine label={t("tools.ipv6.kind")} value={t(`tools.ipv6.kinds.${ipv6Kind(g)}`)} />
          <OutLine label={t("tools.ipv6.arpa")} value={`${ipv6Expand(g).replace(/:/g, "").split("").reverse().join(".")}.ip6.arpa`} />
        </div>
      )}
      <h3>{t("tools.ipv6.ula")}</h3>
      <Row>
        <Button icon="rotate" onClick={() => setUla(randomUla())}>
          {t("tools.ipv6.newUla")}
        </Button>
      </Row>
      <OutLine label={t("tools.ipv6.prefix")} value={ula} />
    </>
  );
}

const STYLES: readonly MacStyle[] = ["colon", "dash", "dot", "plain"];

interface Vendor {
  prefix: string;
  vendor: string | null;
  address: string | null;
  local?: boolean;
}

/** De fabrikant via de server (plugin tools: de lijsten van de IEEE); "" zolang er niets is. */
function useVendor(bytes: Uint8Array | null): string {
  const [text, setText] = useState("");
  const key = bytes ? formatMac(bytes) : "";
  useEffect(() => {
    setText("");
    if (!key || !pluginOn("tools")) return;
    let live = true;
    const timer = window.setTimeout(() => {
      api
        .request<Vendor>("GET", `/api/v1/tools/mac/vendor?mac=${encodeURIComponent(key)}`)
        .then((v) => live && setText(v.local ? t("tools.mac.vendorLocal") : v.vendor ? `${v.vendor}${v.address ? ` (${v.address})` : ""}` : t("tools.mac.vendorUnknown")))
        .catch((e) => live && setText(errorText(e)));
    }, 400);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [key]);
  return text;
}

export function Mac(): JSX.Element {
  const [input, setInput] = useState(() => formatMac(randomMac()));
  const [upper, setUpper] = useState(false);
  const b = useMemo(() => {
    try {
      return parseMac(input);
    } catch {
      return null;
    }
  }, [input]);
  const vendor = useVendor(b);
  return (
    <>
      <Row>
        <Button icon="rotate" onClick={() => setInput(formatMac(randomMac()))}>
          {t("tools.mac.new")}
        </Button>
        <Check label={t("tools.mac.upper")} checked={upper} onChange={setUpper} />
      </Row>
      <TextBox label={t("tools.mac.input")} value={input} onChange={setInput} rows={1} error={input.trim() && !b ? t("tools.invalid") : null} />
      {b && (
        <div className="tools-lines">
          {STYLES.map((s) => (
            <OutLine key={s} label={t(`tools.mac.${s}`)} value={formatMac(b, s, upper)} />
          ))}
          <OutLine label={t("tools.mac.kind")} value={`${b[0] & 1 ? t("tools.mac.multicast") : t("tools.mac.unicast")}, ${b[0] & 2 ? t("tools.mac.local") : t("tools.mac.global")}`} />
          <OutLine label="Base64" value={bytesToBase64(b)} />
          {vendor && <OutLine label={t("tools.mac.vendor")} value={vendor} />}
        </div>
      )}
    </>
  );
}

export function Calc(): JSX.Element {
  const [input, setInput] = useState("(1250 * 21%) + 2^10");
  const r = useMemo(() => {
    if (!input.trim()) return "";
    try {
      const v = calc(input);
      return Number.isFinite(v) ? String(Number(v.toPrecision(15))) : null;
    } catch {
      return null;
    }
  }, [input]);
  return (
    <>
      <TextBox label={t("tools.calc.input")} value={input} onChange={setInput} rows={2} error={r === null ? t("tools.calc.bad") : null} />
      {r && <OutLine label={t("tools.calc.result")} value={r} />}
      <p className="muted">{t("tools.calc.hint")}</p>
    </>
  );
}

export function HttpStatus(): JSX.Element {
  const [q, setQ] = useState("");
  const list = HTTP_STATUS.filter(([c, n]) => !q.trim() || `${c} ${n}`.toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <>
      <TextBox label={t("tools.http.search")} value={q} onChange={setQ} rows={1} mono={false} />
      <table className="tools-table">
        <tbody>
          {list.map(([c, n]) => (
            <tr key={c}>
              <th scope="row">
                <code>{c}</code>
              </th>
              <td>{n}</td>
              <td className="muted">{t(`tools.http.class${Math.floor(c / 100) as 1 | 2 | 3 | 4 | 5}`)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

export function Mime(): JSX.Element {
  const [q, setQ] = useState("");
  const s = q.trim().toLowerCase().replace(/^\./, "");
  const list = Object.entries(MIME).filter(([ext, type]) => !s || ext.includes(s) || type.includes(s));
  return (
    <>
      <TextBox label={t("tools.mime.input")} value={q} onChange={setQ} rows={1} mono={false} />
      <table className="tools-table">
        <tbody>
          {list.map(([ext, type]) => (
            <tr key={ext}>
              <th scope="row">
                <code>.{ext}</code>
              </th>
              <td>
                <code>{type}</code>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
