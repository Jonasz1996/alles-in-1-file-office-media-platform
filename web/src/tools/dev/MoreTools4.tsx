// De vierde reeks uit IT-Tools (7-12): bcrypt, tekst versleutelen, RSA-sleutelpaar, BIP39,
// dataformaten omzetten (JSON, YAML, TOML, XML, CSV; ook als bestand, ConvertX/Dasel-achtig),
// vCard naar CSV en base64 van een bestand. Het rekenwerk staat in lib/crypto2.ts en lib/data.ts.

import { type JSX, useMemo, useState } from "react";
import { errorText, t } from "../../i18n";
import { Button } from "../../ui/Button";
import { bcryptHash, bcryptVerify, decryptText, encryptText, generateMnemonic, mnemonicToEntropy, mnemonicToSeed, rsaKeyPair } from "../lib/crypto2";
import { base64ToBytes, bytesToBase64 } from "../lib/conv";
import { convertData, DATA_FORMATS, type DataFormat, formatOfName, vcardsToCsv } from "../lib/data";
import { hex } from "../lib/hash";
import { downloadBlob, FileButton, NumberInput, OutBox, OutLine, Pick, readFileBytes, Row, TextBox } from "../parts";

export function Bcrypt(): JSX.Element {
  const [pw, setPw] = useState("");
  const [cost, setCost] = useState(10);
  const [hash, setHash] = useState("");
  const [busy, setBusy] = useState(false);
  const [check, setCheck] = useState("");
  const [checkPw, setCheckPw] = useState("");
  const verdict = useMemo(() => (check.trim() && checkPw ? bcryptVerify(checkPw, check) : undefined), [check, checkPw]);
  return (
    <>
      <TextBox label={t("tools.x4.password")} value={pw} onChange={setPw} rows={1} />
      <Row>
        <NumberInput label={t("tools.x4.cost")} value={cost} min={4} max={15} onChange={setCost} />
        <Button
          variant="primary"
          busy={busy}
          disabled={!pw}
          onClick={() => {
            setBusy(true);
            // Even de knop laten tekenen: kosten 12+ duurt seconden
            window.setTimeout(() => {
              setHash(bcryptHash(pw, cost));
              setBusy(false);
            }, 20);
          }}
        >
          {t("tools.x4.makeHash")}
        </Button>
      </Row>
      {hash && <OutLine label="bcrypt" value={hash} />}
      <h2>{t("tools.x4.verify")}</h2>
      <TextBox label={t("tools.x4.hash")} value={check} onChange={setCheck} rows={1} />
      <TextBox label={t("tools.x4.password")} value={checkPw} onChange={setCheckPw} rows={1} />
      {verdict !== undefined && <p role="status">{verdict === null ? t("tools.x4.noHash") : verdict ? t("tools.x4.match") : t("tools.x4.noMatch")}</p>}
    </>
  );
}

export function Encrypt(): JSX.Element {
  const [mode, setMode] = useState<"enc" | "dec">("enc");
  const [text, setText] = useState("");
  const [pw, setPw] = useState("");
  const [out, setOut] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function run(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      setOut(mode === "enc" ? await encryptText(text, pw) : await decryptText(text, pw));
    } catch {
      setOut("");
      setError(t("tools.x4.decryptFailed"));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Row>
        <Pick
          label={t("tools.x4.mode")}
          value={mode}
          options={[
            ["enc", t("tools.x4.encrypt")],
            ["dec", t("tools.x4.decrypt")],
          ]}
          onChange={(v) => {
            setMode(v);
            setOut("");
          }}
        />
      </Row>
      <TextBox label={mode === "enc" ? t("tools.x4.plain") : t("tools.x4.cipher")} value={text} onChange={setText} rows={5} mono={mode === "dec"} />
      <TextBox label={t("tools.x4.password")} value={pw} onChange={setPw} rows={1} />
      <Button variant="primary" busy={busy} disabled={!text || !pw} onClick={() => void run()}>
        {mode === "enc" ? t("tools.x4.encrypt") : t("tools.x4.decrypt")}
      </Button>
      {error && <p role="alert">{error}</p>}
      {out && <OutBox label={t("tools.output")} value={out} rows={5} />}
      <p className="muted">{t("tools.x4.encryptHint")}</p>
    </>
  );
}

export function Rsa(): JSX.Element {
  const [bits, setBits] = useState<2048 | 3072 | 4096>(2048);
  const [keys, setKeys] = useState<{ publicPem: string; privatePem: string } | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <>
      <Row>
        <Pick
          label={t("tools.x4.bits")}
          value={bits}
          options={[
            [2048, "2048"],
            [3072, "3072"],
            [4096, "4096"],
          ]}
          onChange={setBits}
        />
        <Button
          variant="primary"
          busy={busy}
          onClick={async () => {
            setBusy(true);
            setKeys(await rsaKeyPair(bits));
            setBusy(false);
          }}
        >
          {t("tools.x4.makeKeys")}
        </Button>
      </Row>
      {keys && (
        <>
          <OutBox label={t("tools.x4.publicKey")} value={keys.publicPem} rows={8} />
          <OutBox label={t("tools.x4.privateKey")} value={keys.privatePem} rows={12} />
        </>
      )}
    </>
  );
}

export function Bip39(): JSX.Element {
  const [count, setCount] = useState<12 | 15 | 18 | 21 | 24>(12);
  const [words, setWords] = useState(() => generateMnemonic(12));
  const [pass, setPass] = useState("");
  const [seed, setSeed] = useState("");
  const entropy = useMemo(() => mnemonicToEntropy(words), [words]);
  return (
    <>
      <Row>
        <Pick label={t("tools.x4.words")} value={count} options={([12, 15, 18, 21, 24] as const).map((n) => [n, String(n)] as const)} onChange={setCount} />
        <Button variant="primary" onClick={() => setWords(generateMnemonic(count))}>
          {t("tools.x4.generate")}
        </Button>
      </Row>
      <TextBox label={t("tools.x4.mnemonic")} value={words} onChange={setWords} rows={3} error={words.trim() && !entropy ? t("tools.x4.badMnemonic") : null} />
      {entropy && <OutLine label={t("tools.x4.entropy")} value={hex(entropy)} />}
      <TextBox label={t("tools.x4.passphrase")} value={pass} onChange={setPass} rows={1} />
      <Button disabled={!entropy} onClick={async () => setSeed(await mnemonicToSeed(words, pass))}>
        {t("tools.x4.seed")}
      </Button>
      {seed && <OutLine label="Seed" value={seed} />}
      <p className="muted">{t("tools.x4.bip39Hint")}</p>
    </>
  );
}

const FORMAT_LABEL: Record<DataFormat, string> = { json: "JSON", yaml: "YAML", toml: "TOML", xml: "XML", csv: "CSV" };

export function DataConvert(): JSX.Element {
  const [from, setFrom] = useState<DataFormat>("yaml");
  const [to, setTo] = useState<DataFormat>("json");
  const [input, setInput] = useState("naam: platform\npoorten:\n  - 80\n  - 443\n");
  const [name, setName] = useState("data");
  const r = useMemo(() => {
    if (!input.trim()) return { out: "", error: null };
    try {
      return { out: convertData(input, from, to), error: null };
    } catch (e) {
      return { out: "", error: (e as Error).message };
    }
  }, [input, from, to]);
  const options = DATA_FORMATS.map((f) => [f, FORMAT_LABEL[f]] as const);
  return (
    <>
      <Row>
        <Pick label={t("tools.x4.from")} value={from} options={options} onChange={setFrom} />
        <Pick label={t("tools.x4.to")} value={to} options={options} onChange={setTo} />
        <FileButton
          label={t("tools.x4.openFile")}
          accept=".json,.yaml,.yml,.toml,.xml,.csv"
          onFile={async (f) => {
            const fmt = formatOfName(f.name);
            if (fmt) setFrom(fmt);
            setName(f.name.replace(/\.[^.]+$/, ""));
            setInput(new TextDecoder().decode(await readFileBytes(f)));
          }}
        />
      </Row>
      <TextBox label={FORMAT_LABEL[from]} value={input} onChange={setInput} rows={12} error={r.error} />
      {r.out && (
        <OutBox
          label={FORMAT_LABEL[to]}
          value={r.out}
          rows={12}
          extra={
            <Button icon="download" onClick={() => downloadBlob(new Blob([r.out], { type: "text/plain" }), `${name}.${to === "yaml" ? "yaml" : to}`)}>
              {t("tools.download")}
            </Button>
          }
        />
      )}
    </>
  );
}

export function VcardCsv(): JSX.Element {
  const [input, setInput] = useState("");
  const r = useMemo(() => {
    if (!input.trim()) return { out: "", error: null };
    try {
      const out = vcardsToCsv(input);
      return { out, error: out.trim() ? null : t("tools.x4.noCards") };
    } catch (e) {
      return { out: "", error: (e as Error).message };
    }
  }, [input]);
  return (
    <>
      <Row>
        <FileButton label={t("tools.x4.openVcf")} accept=".vcf,text/vcard,text/x-vcard" onFile={async (f) => setInput(new TextDecoder().decode(await readFileBytes(f)))} />
      </Row>
      <TextBox label="vCard" value={input} onChange={setInput} rows={8} error={r.error} />
      {r.out && (
        <OutBox
          label="CSV"
          value={r.out}
          rows={8}
          extra={
            <Button icon="download" onClick={() => downloadBlob(new Blob([`﻿${r.out}`], { type: "text/csv" }), "contacten.csv")}>
              {t("tools.download")}
            </Button>
          }
        />
      )}
    </>
  );
}

export function Base64File(): JSX.Element {
  const [b64, setB64] = useState("");
  const [name, setName] = useState("bestand");
  const [mime, setMime] = useState("application/octet-stream");
  const [error, setError] = useState<string | null>(null);
  const dataUrl = b64 ? `data:${mime};base64,${b64}` : "";
  return (
    <>
      <Row>
        <FileButton
          label={t("tools.x4.fileToBase64")}
          onFile={async (f) => {
            if (f.size > 20 * 1024 * 1024) {
              setError(t("tools.x4.tooBig"));
              return;
            }
            setError(null);
            setName(f.name);
            setMime(f.type || "application/octet-stream");
            setB64(bytesToBase64(await readFileBytes(f)));
          }}
        />
      </Row>
      {error && <p role="alert">{error}</p>}
      <TextBox label={t("tools.x4.base64")} value={b64} onChange={(v) => {
          const m = /^data:([^;,]+);base64,/.exec(v);
          if (m) setMime(m[1]);
          setB64(v.replace(/^data:[^;,]+;base64,/, "").replace(/\s/g, ""));
        }} rows={6} />
      {dataUrl && <OutLine label="Data-URL" value={dataUrl.length > 2000 ? `${dataUrl.slice(0, 2000)}…` : dataUrl} />}
      <Row>
        <Button
          icon="download"
          disabled={!b64}
          onClick={() => {
            try {
              downloadBlob(new Blob([base64ToBytes(b64) as BlobPart], { type: mime }), name);
            } catch (e) {
              setError(errorText(e));
            }
          }}
        >
          {t("tools.x4.base64ToFile")}
        </Button>
      </Row>
      {mime.startsWith("image/") && b64 && <img className="tools-collage" src={dataUrl} alt={name} />}
    </>
  );
}
