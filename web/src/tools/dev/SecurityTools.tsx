// Beveiliging: hashes (eigen code), UUID/ULID, wachtwoorden en de QR-code (via de server).

import { type JSX, useEffect, useMemo, useState } from "react";
import { api } from "../../api";
import { errorText, fmt, t } from "../../i18n";
import { Button } from "../../ui/Button";
import { Spinner } from "../../ui/Spinner";
import { entropyBits, type PasswordOptions, password, passwordAlphabet, ulid, uuid4, uuid7 } from "../lib/conv";
import { digest, HASHES, type HashName, hex, hmac, utf8 } from "../lib/hash";
import { svgToPng } from "../lib/svgpng";
import { Check, CopyButton, downloadBlob, FileButton, NumberInput, OutBox, OutLine, Pick, Row, TextBox } from "../parts";

const MAX_HASH_FILE = 64 * 1024 * 1024;
const LABEL: Record<HashName, string> = { md5: "MD5", sha1: "SHA-1", sha256: "SHA-256", sha512: "SHA-512" };

export function Hash(): JSX.Element {
  const [input, setInput] = useState("");
  const [key, setKey] = useState("");
  const [upper, setUpper] = useState(false);
  const [file, setFile] = useState<{ name: string; bytes: Uint8Array } | null>(null);
  const [tooBig, setTooBig] = useState(false);
  const data = useMemo(() => (file ? file.bytes : utf8(input)), [file, input]);
  const out = useMemo(() => {
    const k = key ? utf8(key) : null;
    return HASHES.map((h) => {
      const s = hex(k ? hmac(h, k, data) : digest(h, data));
      return [h, upper ? s.toUpperCase() : s] as const;
    });
  }, [data, key, upper]);
  return (
    <>
      <Row>
        <FileButton
          label={t("tools.hash.file")}
          onFile={async (f) => {
            setTooBig(f.size > MAX_HASH_FILE);
            if (f.size > MAX_HASH_FILE) return;
            setFile({ name: f.name, bytes: new Uint8Array(await f.arrayBuffer()) });
          }}
        />
        {file && (
          <Button variant="ghost" icon="close" onClick={() => setFile(null)}>
            {file.name}
          </Button>
        )}
        <Check label={t("tools.hash.upper")} checked={upper} onChange={setUpper} />
      </Row>
      {tooBig && <p role="alert">{t("tools.hash.tooBig", { size: fmt.bytes(MAX_HASH_FILE) })}</p>}
      {!file && <TextBox label={t("tools.hash.text")} value={input} onChange={setInput} rows={5} />}
      <TextBox label={t("tools.hash.key")} value={key} onChange={setKey} rows={1} />
      <div className="tools-lines">
        {out.map(([h, v]) => (
          <OutLine key={h} label={key ? `HMAC-${LABEL[h]}` : LABEL[h]} value={v} />
        ))}
      </div>
    </>
  );
}

type IdKind = "v4" | "v7" | "ulid";

export function Uuid(): JSX.Element {
  const [kind, setKind] = useState<IdKind>("v4");
  const [count, setCount] = useState(5);
  const [upper, setUpper] = useState(false);
  const [round, setRound] = useState(0);
  const out = useMemo(() => {
    void round;
    const make = kind === "v4" ? uuid4 : kind === "v7" ? () => uuid7() : () => ulid();
    const list = Array.from({ length: count }, make);
    return (upper ? list.map((s) => s.toUpperCase()) : list).join("\n");
  }, [kind, count, upper, round]);
  return (
    <>
      <Row>
        <Pick
          label={t("tools.uuid.kind")}
          value={kind}
          options={[
            ["v4", t("tools.uuid.v4")],
            ["v7", t("tools.uuid.v7")],
            ["ulid", t("tools.uuid.ulid")],
          ]}
          onChange={setKind}
        />
        <NumberInput label={t("tools.uuid.count")} value={count} min={1} max={500} onChange={setCount} />
        <Check label={t("tools.uuid.upper")} checked={upper} onChange={setUpper} />
        <Button icon="restore" onClick={() => setRound(round + 1)}>
          {t("tools.uuid.generate")}
        </Button>
      </Row>
      <OutBox value={out} rows={Math.min(14, count + 1)} />
    </>
  );
}

export function Password(): JSX.Element {
  const [o, setO] = useState<PasswordOptions>({ length: 20, lower: true, upper: true, digits: true, symbols: true, noLookalikes: false });
  const [round, setRound] = useState(0);
  const pw = useMemo(() => {
    void round;
    return password(o);
  }, [o, round]);
  const bits = entropyBits(o.length, passwordAlphabet(o).length);
  const level = bits < 60 ? "weak" : bits < 90 ? "ok" : "strong";
  const set = (p: Partial<PasswordOptions>) => setO({ ...o, ...p });
  return (
    <>
      <Row>
        <NumberInput label={t("tools.password.length")} value={o.length} min={4} max={128} onChange={(v) => set({ length: v })} />
        <Check label={t("tools.password.lower")} checked={o.lower} onChange={(v) => set({ lower: v })} />
        <Check label={t("tools.password.upper")} checked={o.upper} onChange={(v) => set({ upper: v })} />
        <Check label={t("tools.password.digits")} checked={o.digits} onChange={(v) => set({ digits: v })} />
        <Check label={t("tools.password.symbols")} checked={o.symbols} onChange={(v) => set({ symbols: v })} />
        <Check label={t("tools.password.noLookalikes")} checked={o.noLookalikes} onChange={(v) => set({ noLookalikes: v })} />
      </Row>
      <div className="tools-password">
        <code>{pw}</code>
        <CopyButton text={pw} />
        <Button icon="restore" onClick={() => setRound(round + 1)}>
          {t("tools.password.generate")}
        </Button>
      </div>
      <p className={level === "weak" ? "tools-bad" : level === "strong" ? "tools-ok" : undefined}>
        {t("tools.password.strength", { bits })} ({t(`tools.password.${level}`)})
      </p>
    </>
  );
}

type QrMode = "text" | "wifi";
type Ecc = "l" | "m" | "q" | "h";

/** De tekst voor een wifi-QR (WIFI:T:WPA;S:naam;P:wachtwoord;H:true;;), met de tekens ge-escaped. */
function wifiText(ssid: string, pass: string, sec: string, hidden: boolean): string {
  const e = (s: string) => s.replace(/([\\;,:"])/g, "\\$1");
  return `WIFI:T:${sec};S:${e(ssid)};${sec === "nopass" ? "" : `P:${e(pass)};`}${hidden ? "H:true;" : ""};`;
}

export function Qr(): JSX.Element {
  const [mode, setMode] = useState<QrMode>("text");
  const [text, setText] = useState("");
  const [ssid, setSsid] = useState("");
  const [pass, setPass] = useState("");
  const [sec, setSec] = useState("WPA");
  const [hidden, setHidden] = useState(false);
  const [ecc, setEcc] = useState<Ecc>("m");
  const [svg, setSvg] = useState<{ url: string; blob: Blob } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const content = mode === "wifi" ? (ssid ? wifiText(ssid, pass, sec, hidden) : "") : text;

  useEffect(() => () => {
    if (svg) URL.revokeObjectURL(svg.url);
  }, [svg]);

  async function make(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      const res = await api.rawRequest("/api/v1/tools/qr", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: content, ecc }),
      });
      if (!res.ok) throw new Error(String(res.status));
      const blob = await res.blob();
      setSvg({ url: URL.createObjectURL(blob), blob });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Row>
        <Pick
          label={t("tools.qr.mode")}
          value={mode}
          options={[
            ["text", t("tools.qr.modeText")],
            ["wifi", t("tools.qr.modeWifi")],
          ]}
          onChange={setMode}
        />
        <Pick
          label={t("tools.qr.ecc")}
          value={ecc}
          options={[
            ["l", t("tools.qr.eccL")],
            ["m", t("tools.qr.eccM")],
            ["q", t("tools.qr.eccQ")],
            ["h", t("tools.qr.eccH")],
          ]}
          onChange={setEcc}
        />
      </Row>
      {mode === "text" ? (
        <TextBox label={t("tools.qr.text")} value={text} onChange={setText} rows={3} mono={false} />
      ) : (
        <>
          <TextBox label={t("tools.qr.ssid")} value={ssid} onChange={setSsid} rows={1} />
          <TextBox label={t("tools.qr.wifiPassword")} value={pass} onChange={setPass} rows={1} />
          <Row>
            <Pick
              label={t("tools.qr.security")}
              value={sec}
              options={[
                ["WPA", "WPA/WPA2/WPA3"],
                ["WEP", "WEP"],
                ["nopass", t("tools.qr.none")],
              ]}
              onChange={setSec}
            />
            <Check label={t("tools.qr.hidden")} checked={hidden} onChange={setHidden} />
          </Row>
        </>
      )}
      <Row>
        <Button variant="primary" busy={busy} disabled={!content || content.length > 2000} onClick={() => void make()}>
          {t("tools.qr.make")}
        </Button>
        {svg && (
          <Button icon="download" onClick={() => downloadBlob(svg.blob, "qr.svg")}>
            {t("tools.download")}
          </Button>
        )}
        {svg && (
          <Button icon="download" onClick={() => void svgToPng(svg.blob, 2).then((png) => downloadBlob(png, "qr.png"))}>
            {t("tools.qr.png")}
          </Button>
        )}
      </Row>
      {error && <p role="alert">{error}</p>}
      {busy && !svg && <Spinner />}
      {svg && <img className="tools-qr" src={svg.url} alt={t("tools.qr.alt")} />}
    </>
  );
}

