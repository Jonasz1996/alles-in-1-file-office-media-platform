// De vijfde reeks uit IT-Tools (7-12): lijsten, URL's, apparaatinfo, metatags, placeholders,
// camera, spiekbriefjes, poorten, e-mail, IPv4, ETA, stopwatch, emoji, ASCII-art, telefoon, een
// HTML-editor en benchmarks. Het rekenwerk staat in lib/more4.ts.

import { type JSX, useEffect, useMemo, useRef, useState } from "react";
import { fmt, locale, type MessageKey, t } from "../../i18n";
import { Button } from "../../ui/Button";
import { svgToPng } from "../lib/svgpng";
import { asciiArt, benchmark, convertList, decodeSafelink, duration, eta, ipv4Forms, LIST_DEFAULTS, type ListOptions, metaTags, type MetaInput, normalizeEmail, PHONE_COUNTRIES, parsePhone, parseUrl, randomPort, rangeToCidrs, svgPlaceholder } from "../lib/more4";
import { Check, CopyButton, downloadBlob, NumberInput, OutBox, OutLine, Pick, Row, TextBox } from "../parts";

function Field({ label, value, onChange, placeholder }: { label: string; value: string; onChange(v: string): void; placeholder?: string }): JSX.Element {
  return (
    <label className="tools-pick">
      {label}
      <input type="text" value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

export function ListConvert(): JSX.Element {
  const [input, setInput] = useState("appel\nbanaan\nkers\nappel");
  const [o, setO] = useState<ListOptions>(LIST_DEFAULTS);
  const set = (p: Partial<ListOptions>) => setO({ ...o, ...p });
  return (
    <>
      <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={8} />
      <Row>
        <Check label={t("tools.x5.trim")} checked={o.trim} onChange={(v) => set({ trim: v })} />
        <Check label={t("tools.x5.unique")} checked={o.unique} onChange={(v) => set({ unique: v })} />
        <Check label={t("tools.x5.removeEmpty")} checked={o.removeEmpty} onChange={(v) => set({ removeEmpty: v })} />
        <Check label={t("tools.x5.lower")} checked={o.lower} onChange={(v) => set({ lower: v, upper: false })} />
        <Check label={t("tools.x5.upper")} checked={o.upper} onChange={(v) => set({ upper: v, lower: false })} />
        <Check label={t("tools.x5.reverse")} checked={o.reverse} onChange={(v) => set({ reverse: v })} />
      </Row>
      <Row>
        <Pick
          label={t("tools.x5.sort")}
          value={o.sort}
          options={[
            ["", t("tools.x5.noSort")],
            ["asc", "A → Z"],
            ["desc", "Z → A"],
          ]}
          onChange={(v) => set({ sort: v })}
        />
        <Field label={t("tools.x5.splitOn")} value={o.splitOn} onChange={(v) => set({ splitOn: v })} placeholder={t("tools.x5.lines")} />
        <Field label={t("tools.x5.separator")} value={o.separator} onChange={(v) => set({ separator: v })} />
        <Field label={t("tools.x5.wrap")} value={o.wrap} onChange={(v) => set({ wrap: v })} />
        <Field label={t("tools.x5.prefix")} value={o.prefix} onChange={(v) => set({ prefix: v })} />
        <Field label={t("tools.x5.suffix")} value={o.suffix} onChange={(v) => set({ suffix: v })} />
      </Row>
      <OutBox label={t("tools.output")} value={convertList(input, o)} rows={6} />
      <p className="muted">{t("tools.x5.listHint")}</p>
    </>
  );
}

export function UrlParse(): JSX.Element {
  const [input, setInput] = useState("https://gebruiker:wachtwoord@voorbeeld.be:8443/pad/pagina?zoek=foto&pagina=2#boven");
  const safelink = decodeSafelink(input);
  const r = useMemo(() => {
    try {
      return parseUrl(safelink ?? input);
    } catch {
      return null;
    }
  }, [input, safelink]);
  return (
    <>
      <TextBox label="URL" value={input} onChange={setInput} rows={2} error={input.trim() && !r ? t("tools.x5.badUrl") : null} />
      {safelink && <OutLine label={t("tools.x5.safelink")} value={safelink} />}
      {r && (
        <>
          {(["protocol", "username", "password", "hostname", "port", "pathname", "search", "hash", "origin"] as const).map((k) => r[k] && <OutLine key={k} label={k} value={r[k]} />)}
          {r.params.length > 0 && (
            <table className="tools-table">
              <thead>
                <tr>
                  <th scope="col">{t("tools.x5.param")}</th>
                  <th scope="col">{t("tools.x5.value")}</th>
                </tr>
              </thead>
              <tbody>
                {r.params.map(([k, v], i) => (
                  <tr key={`${k}-${i}`}>
                    <td>
                      <code>{k}</code>
                    </td>
                    <td>
                      <code>{v}</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
      <p className="muted">{t("tools.x5.safelinkHint")}</p>
    </>
  );
}

export function DeviceInfo(): JSX.Element {
  const [size, setSize] = useState(() => `${window.innerWidth} × ${window.innerHeight}`);
  useEffect(() => {
    const on = () => setSize(`${window.innerWidth} × ${window.innerHeight}`);
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);
  const nav = navigator as Navigator & { deviceMemory?: number; connection?: { effectiveType?: string } };
  const rows: [string, string][] = [
    [t("tools.x5.screen"), `${screen.width} × ${screen.height}`],
    [t("tools.x5.window"), size],
    [t("tools.x5.pixelRatio"), String(window.devicePixelRatio)],
    [t("tools.x5.colorDepth"), `${screen.colorDepth} bit`],
    [t("tools.x5.orientation"), screen.orientation?.type ?? "-"],
    [t("tools.x5.languages"), navigator.languages.join(", ")],
    [t("tools.x5.timezone"), Intl.DateTimeFormat().resolvedOptions().timeZone],
    [t("tools.x5.cores"), String(navigator.hardwareConcurrency ?? "-")],
    [t("tools.x5.memory"), nav.deviceMemory ? `${nav.deviceMemory} GB` : "-"],
    [t("tools.x5.touch"), navigator.maxTouchPoints > 0 ? t("tools.x5.yes") : t("tools.x5.no")],
    [t("tools.x5.online"), navigator.onLine ? t("tools.x5.yes") : t("tools.x5.no")],
    [t("tools.x5.connection"), nav.connection?.effectiveType ?? "-"],
    [t("tools.x5.darkMode"), matchMedia("(prefers-color-scheme: dark)").matches ? t("tools.x5.yes") : t("tools.x5.no")],
    ["User-Agent", navigator.userAgent],
  ];
  return (
    <>
      {rows.map(([k, v]) => (
        <OutLine key={k} label={k} value={v} />
      ))}
    </>
  );
}

/** Voorbeelden in de velden (geen tekst om te vertalen). */
const PH = { url: "https://", image: "https://example.com/image.jpg", twitter: "@account", color: "#1e66f5" };

export function MetaTags(): JSX.Element {
  const [m, setM] = useState<MetaInput>({ title: "", description: "", url: "", image: "", siteName: "", type: "website", twitter: "", themeColor: "" });
  const set = (p: Partial<MetaInput>) => setM({ ...m, ...p });
  return (
    <>
      <Row>
        <Field label={t("tools.x5.title")} value={m.title} onChange={(v) => set({ title: v })} />
        <Field label={t("tools.x5.siteName")} value={m.siteName} onChange={(v) => set({ siteName: v })} />
        <Pick
          label={t("tools.x5.kind")}
          value={m.type}
          options={[
            ["website", "website"],
            ["article", "article"],
          ]}
          onChange={(v) => set({ type: v })}
        />
      </Row>
      <TextBox label={t("tools.x5.description")} value={m.description} onChange={(v) => set({ description: v })} rows={2} mono={false} />
      <Row>
        <Field label="URL" value={m.url} onChange={(v) => set({ url: v })} placeholder={PH.url} />
        <Field label={t("tools.x5.image")} value={m.image} onChange={(v) => set({ image: v })} placeholder={PH.image} />
        <Field label="X / Twitter" value={m.twitter} onChange={(v) => set({ twitter: v })} placeholder={PH.twitter} />
        <Field label={t("tools.x5.themeColor")} value={m.themeColor} onChange={(v) => set({ themeColor: v })} placeholder={PH.color} />
      </Row>
      <OutBox label="HTML" value={metaTags(m)} rows={10} />
    </>
  );
}

export function SvgPlaceholder(): JSX.Element {
  const [w, setW] = useState(600);
  const [h, setH] = useState(400);
  const [bg, setBg] = useState("#cccccc");
  const [fg, setFg] = useState("#333333");
  const [text, setText] = useState("");
  const [size, setSize] = useState(32);
  const svg = svgPlaceholder({ width: w, height: h, bg, fg, text, fontSize: size });
  const url = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  return (
    <>
      <Row>
        <NumberInput label={t("tools.x5.width")} value={w} min={1} max={8000} onChange={setW} />
        <NumberInput label={t("tools.x5.height")} value={h} min={1} max={8000} onChange={setH} />
        <NumberInput label={t("tools.x5.fontSize")} value={size} min={4} max={400} onChange={setSize} />
        <label className="tools-pick">
          {t("tools.x5.background")}
          <input type="color" value={bg} onChange={(e) => setBg(e.target.value)} />
        </label>
        <label className="tools-pick">
          {t("tools.x5.textColor")}
          <input type="color" value={fg} onChange={(e) => setFg(e.target.value)} />
        </label>
        <Field label={t("tools.x5.text")} value={text} onChange={setText} placeholder={`${w}×${h}`} />
      </Row>
      <img className="tools-collage" src={url} alt={t("tools.x5.preview")} />
      <OutBox label="SVG" value={svg} rows={3} />
      <OutLine label="Data-URL" value={url} />
      <Row>
        <Button icon="download" onClick={() => downloadBlob(new Blob([svg], { type: "image/svg+xml" }), `placeholder-${w}x${h}.svg`)}>
          {"SVG"}
        </Button>
        <Button icon="download" onClick={async () => downloadBlob(await svgToPng(svg, 1), `placeholder-${w}x${h}.png`)}>
          {"PNG"}
        </Button>
      </Row>
    </>
  );
}

export function Camera(): JSX.Element {
  const video = useRef<HTMLVideoElement>(null);
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [recorder, setRecorder] = useState<MediaRecorder | null>(null);
  const [shots, setShots] = useState<{ url: string; blob: Blob; name: string }[]>([]);
  const [audio, setAudio] = useState(true);
  useEffect(() => () => stream?.getTracks().forEach((tr) => tr.stop()), [stream]);
  useEffect(() => () => shots.forEach((s) => URL.revokeObjectURL(s.url)), []);
  async function start(): Promise<void> {
    setError(null);
    try {
      const s = await navigator.mediaDevices.getUserMedia({ video: true, audio });
      setStream(s);
      if (video.current) video.current.srcObject = s;
    } catch {
      setError(t("tools.x5.noCamera"));
    }
  }
  function stop(): void {
    stream?.getTracks().forEach((tr) => tr.stop());
    setStream(null);
  }
  function photo(): void {
    const v = video.current;
    if (!v) return;
    const c = document.createElement("canvas");
    c.width = v.videoWidth;
    c.height = v.videoHeight;
    c.getContext("2d")?.drawImage(v, 0, 0);
    c.toBlob((b) => b && setShots((x) => [{ url: URL.createObjectURL(b), blob: b, name: `foto-${Date.now()}.png` }, ...x]), "image/png");
  }
  function record(): void {
    if (!stream) return;
    if (recorder) {
      recorder.stop();
      setRecorder(null);
      return;
    }
    const chunks: Blob[] = [];
    const r = new MediaRecorder(stream);
    r.ondataavailable = (e) => chunks.push(e.data);
    r.onstop = () => {
      const b = new Blob(chunks, { type: r.mimeType || "video/webm" });
      const ext = (r.mimeType || "").includes("mp4") ? "mp4" : "webm";
      setShots((x) => [{ url: URL.createObjectURL(b), blob: b, name: `video-${Date.now()}.${ext}` }, ...x]);
    };
    r.start();
    setRecorder(r);
  }
  return (
    <>
      <Row>
        {!stream ? (
          <>
            <Check label={t("tools.x5.withSound")} checked={audio} onChange={setAudio} />
            <Button variant="primary" onClick={() => void start()}>
              {t("tools.x5.startCamera")}
            </Button>
          </>
        ) : (
          <>
            <Button onClick={photo}>{t("tools.x5.photo")}</Button>
            <Button variant={recorder ? "danger" : undefined} onClick={record}>
              {recorder ? t("tools.x5.stopRecording") : t("tools.x5.record")}
            </Button>
            <Button variant="ghost" onClick={stop}>
              {t("tools.x5.stopCamera")}
            </Button>
          </>
        )}
      </Row>
      {error && <p role="alert">{error}</p>}
      <video ref={video} className="tools-collage" autoPlay muted playsInline hidden={!stream} />
      <ul className="tools-list">
        {shots.map((s) => (
          <li key={s.url}>
            {s.name.startsWith("foto") ? <img src={s.url} alt={s.name} width={160} /> : <video src={s.url} controls width={240} />}{" "}
            <Button icon="download" onClick={() => downloadBlob(s.blob, s.name)}>
              {t("tools.download")}
            </Button>
          </li>
        ))}
      </ul>
    </>
  );
}

type Section = [string, [string, string][]];

function Cheatsheet({ sections }: { sections: Section[] }): JSX.Element {
  const [q, setQ] = useState("");
  const f = q.trim().toLowerCase();
  return (
    <>
      <input type="search" className="tools-search" value={q} placeholder={t("tools.x5.filter")} aria-label={t("tools.x5.filter")} onChange={(e) => setQ(e.target.value)} />
      {sections.map(([title, rows]) => {
        const hits = rows.filter(([c, d]) => !f || c.toLowerCase().includes(f) || d.toLowerCase().includes(f));
        if (!hits.length) return null;
        return (
          <section key={title}>
            <h2>{title}</h2>
            <table className="tools-table">
              <tbody>
                {hits.map(([c, d]) => (
                  <tr key={c}>
                    <td>
                      <code>{c}</code> <CopyButton text={c} />
                    </td>
                    <td>{d}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        );
      })}
    </>
  );
}

// Tweetaligheid (webcheck 14/12 ronde 2): de spiekbriefjes in het Engels
const GIT_EN: Section[] = [
  ["Start", [["git init", "New repository here"], ["git clone <url>", "Copy a repository"], ["git config --global user.name \"Name\"", "Set your name"], ["git config --global user.email \"mail@example.com\"", "Set your email"]]],
  ["Daily", [["git status", "What changed"], ["git add -A", "Stage everything"], ["git commit -m \"message\"", "Commit"], ["git commit --amend", "Change the last commit"], ["git push", "To the server"], ["git pull --rebase", "Fetch and put your work on top"], ["git diff", "Difference with the last commit"], ["git diff --staged", "Difference of what is staged"]]],
  ["Branches", [["git switch -c <branch>", "Create a branch and switch to it"], ["git switch <branch>", "Switch to a branch"], ["git branch -d <branch>", "Delete a branch"], ["git merge <branch>", "Merge a branch"], ["git rebase <branch>", "Put your commits on another branch"], ["git push -u origin <branch>", "Push a branch for the first time"]]],
  ["History", [["git log --oneline --graph", "Compact history"], ["git log -p <file>", "Changes of one file"], ["git blame <file>", "Who wrote which line"], ["git show <commit>", "View one commit"], ["git reflog", "Everything HEAD did (to find things back)"]]],
  ["Undo", [["git restore <file>", "Discard changes in a file"], ["git restore --staged <file>", "Unstage"], ["git revert <commit>", "Undo a commit with a new commit"], ["git reset --soft HEAD~1", "Undo the last commit, keep the changes"], ["git stash", "Put changes aside"], ["git stash pop", "Bring stashed changes back"]]],
  ["Tags", [["git tag v1.0.0", "Create a tag"], ["git push --tags", "Push tags"]]],
];

const REGEX_EN: Section[] = [
  ["Characters", [[".", "Any character except a newline"], ["\\d  \\D", "Digit / not a digit"], ["\\w  \\W", "Word character (a-z, 0-9, _) / not"], ["\\s  \\S", "Whitespace / not"], ["[abc]", "One of a, b, c"], ["[^abc]", "Anything except a, b, c"], ["[a-z]", "Range"], ["\\.", "A literal dot (escaped)"]]],
  ["Anchors", [["^", "Start (of the line with m)"], ["$", "End"], ["\\b", "Word boundary"]]],
  ["Repetition", [["*", "0 or more"], ["+", "1 or more"], ["?", "0 or 1"], ["{3}", "Exactly 3"], ["{2,5}", "2 to 5"], ["*?  +?", "As few as possible (lazy)"]]],
  ["Groups", [["(abc)", "Group (captures)"], ["(?:abc)", "Group without capturing"], ["(?<name>abc)", "Named group"], ["a|b", "a or b"], ["\\1", "Back-reference to group 1"]]],
  ["Lookahead and lookbehind", [["(?=abc)", "Followed by"], ["(?!abc)", "Not followed by"], ["(?<=abc)", "Preceded by"], ["(?<!abc)", "Not preceded by"]]],
  ["Flags", [["g", "All matches"], ["i", "Ignore case"], ["m", "^ and $ per line"], ["s", "Dot also matches newlines"], ["u", "Unicode"]]],
  ["Examples", [["^[\\w.+-]+@[\\w-]+\\.[\\w.]+$", "Email address (simple)"], ["^BE\\d{2}( ?\\d{4}){3}$", "Belgian IBAN"], ["^\\d{4}-\\d{2}-\\d{2}$", "Date YYYY-MM-DD"], ["\\b(?:\\d{1,3}\\.){3}\\d{1,3}\\b", "IPv4 address"]]],
];

export function GitCheat(): JSX.Element {
  if (locale() === "en") return <Cheatsheet sections={GIT_EN} />;
  return (
    <Cheatsheet
      sections={[
        ["Begin", [["git init", "Nieuwe repository hier"], ["git clone <url>", "Een repository kopiëren"], ["git config --global user.name \"Naam\"", "Je naam instellen"], ["git config --global user.email \"mail@voorbeeld.be\"", "Je e-mail instellen"]]],
        ["Dagelijks", [["git status", "Wat is er gewijzigd"], ["git add -A", "Alles klaarzetten"], ["git commit -m \"bericht\"", "Vastleggen"], ["git commit --amend", "De laatste commit aanpassen"], ["git push", "Naar de server"], ["git pull --rebase", "Ophalen en je werk erbovenop zetten"], ["git diff", "Verschil met de laatste commit"], ["git diff --staged", "Verschil van wat klaarstaat"]]],
        ["Takken", [["git switch -c <tak>", "Nieuwe tak maken en erheen"], ["git switch <tak>", "Naar een tak"], ["git branch -d <tak>", "Tak verwijderen"], ["git merge <tak>", "Tak samenvoegen"], ["git rebase <tak>", "Je commits op een andere tak zetten"], ["git push -u origin <tak>", "Tak voor het eerst pushen"]]],
        ["Geschiedenis", [["git log --oneline --graph", "Compacte geschiedenis"], ["git log -p <bestand>", "Wijzigingen van één bestand"], ["git blame <bestand>", "Wie schreef welke regel"], ["git show <commit>", "Eén commit bekijken"], ["git reflog", "Alles wat HEAD deed (om terug te vinden)"]]],
        ["Ongedaan maken", [["git restore <bestand>", "Wijzigingen in een bestand weggooien"], ["git restore --staged <bestand>", "Uit de klaargezette wijzigingen halen"], ["git revert <commit>", "Een commit terugdraaien met een nieuwe commit"], ["git reset --soft HEAD~1", "Laatste commit ongedaan, wijzigingen blijven"], ["git stash", "Wijzigingen opzij zetten"], ["git stash pop", "Opzijgezette wijzigingen terug"]]],
        ["Tags", [["git tag v1.0.0", "Tag maken"], ["git push --tags", "Tags pushen"]]],
      ]}
    />
  );
}

export function RegexCheat(): JSX.Element {
  if (locale() === "en") return <Cheatsheet sections={REGEX_EN} />;
  return (
    <Cheatsheet
      sections={[
        ["Tekens", [[".", "Elk teken behalve een nieuwe regel"], ["\\d  \\D", "Cijfer / geen cijfer"], ["\\w  \\W", "Woordteken (a-z, 0-9, _) / geen"], ["\\s  \\S", "Witruimte / geen"], ["[abc]", "Eén van a, b, c"], ["[^abc]", "Alles behalve a, b, c"], ["[a-z]", "Bereik"], ["\\.", "Een echte punt (escapen)"]]],
        ["Ankers", [["^", "Begin (van de regel met m)"], ["$", "Einde"], ["\\b", "Woordgrens"]]],
        ["Herhaling", [["*", "0 of meer"], ["+", "1 of meer"], ["?", "0 of 1"], ["{3}", "Precies 3"], ["{2,5}", "2 tot 5"], ["*?  +?", "Zo weinig mogelijk (lui)"]]],
        ["Groepen", [["(abc)", "Groep (vangt)"], ["(?:abc)", "Groep zonder vangen"], ["(?<naam>abc)", "Groep met naam"], ["a|b", "a of b"], ["\\1", "Terugverwijzing naar groep 1"]]],
        ["Vooruit en achteruit kijken", [["(?=abc)", "Gevolgd door"], ["(?!abc)", "Niet gevolgd door"], ["(?<=abc)", "Voorafgegaan door"], ["(?<!abc)", "Niet voorafgegaan door"]]],
        ["Vlaggen", [["g", "Alle treffers"], ["i", "Hoofdletters negeren"], ["m", "^ en $ per regel"], ["s", "Punt vangt ook nieuwe regels"], ["u", "Unicode"]]],
        ["Voorbeelden", [["^[\\w.+-]+@[\\w-]+\\.[\\w.]+$", "E-mailadres (eenvoudig)"], ["^BE\\d{2}( ?\\d{4}){3}$", "Belgisch IBAN"], ["^\\d{4}-\\d{2}-\\d{2}$", "Datum JJJJ-MM-DD"], ["\\b(?:\\d{1,3}\\.){3}\\d{1,3}\\b", "IPv4-adres"]]],
      ]}
    />
  );
}

export function RandomPort(): JSX.Element {
  const [dynamic, setDynamic] = useState(false);
  const [port, setPort] = useState(() => randomPort());
  return (
    <>
      <Check label={t("tools.x5.dynamicPorts")} checked={dynamic} onChange={setDynamic} />
      <OutLine label={t("tools.x5.port")} value={String(port)} />
      <Button variant="primary" onClick={() => setPort(randomPort(Math.random, dynamic))}>
        {t("tools.x5.another")}
      </Button>
    </>
  );
}

export function EmailNormalize(): JSX.Element {
  const [input, setInput] = useState("Jan.Peeters+nieuwsbrief@GoogleMail.com");
  const rows = input
    .split(/\r?\n/)
    .filter((x) => x.trim())
    .map((x) => [x.trim(), normalizeEmail(x) ?? t("tools.x5.noEmail")] as const);
  return (
    <>
      <TextBox label={t("tools.x5.emails")} value={input} onChange={setInput} rows={5} />
      <OutBox label={t("tools.output")} value={rows.map(([, n]) => n).join("\n")} rows={5} />
      <p className="muted">{t("tools.x5.emailHint")}</p>
    </>
  );
}

export function Ipv4Convert(): JSX.Element {
  const [input, setInput] = useState("192.168.1.10");
  const r = useMemo(() => {
    try {
      return ipv4Forms(input);
    } catch {
      return null;
    }
  }, [input]);
  return (
    <>
      <TextBox label={t("tools.x5.ipv4")} value={input} onChange={setInput} rows={1} error={input.trim() && !r ? t("tools.x5.badIp") : null} />
      {r && (["dotted", "decimal", "hex", "binary", "octal", "ipv6"] as const).map((k) => <OutLine key={k} label={t(`tools.x5.ipForm.${k}`)} value={r[k]} />)}
    </>
  );
}

export function Ipv4Range(): JSX.Element {
  const [start, setStart] = useState("192.168.1.100");
  const [end, setEnd] = useState("192.168.1.200");
  const r = useMemo(() => {
    try {
      return rangeToCidrs(start.trim(), end.trim());
    } catch {
      return null;
    }
  }, [start, end]);
  return (
    <>
      <Row>
        <Field label={t("tools.x5.first")} value={start} onChange={setStart} />
        <Field label={t("tools.x5.last")} value={end} onChange={setEnd} />
      </Row>
      {r ? <OutBox label={t("tools.x5.cidrs", { n: r.length })} value={r.join("\n")} rows={Math.min(12, r.length + 1)} /> : <p role="alert">{t("tools.x5.badRange")}</p>}
    </>
  );
}

export function Eta(): JSX.Element {
  const [total, setTotal] = useState(1000);
  const [done, setDone] = useState(150);
  const [minutes, setMinutes] = useState(12);
  const r = eta(total, done, minutes * 60);
  return (
    <>
      <Row>
        <NumberInput label={t("tools.x5.total")} value={total} min={1} max={1e12} onChange={setTotal} />
        <NumberInput label={t("tools.x5.done")} value={done} min={0} max={1e12} onChange={setDone} />
        <NumberInput label={t("tools.x5.minutes")} value={minutes} min={0} max={1e7} onChange={setMinutes} />
      </Row>
      {r ? (
        <>
          <OutLine label={t("tools.x5.left")} value={duration(r.leftS)} />
          <OutLine label={t("tools.x5.ready")} value={fmt.dateTime(r.at.toISOString())} />
          <OutLine label={t("tools.x5.speed")} value={`${(r.perS * 60).toFixed(2)} / min`} />
        </>
      ) : (
        <p className="muted">{t("tools.x5.etaHint")}</p>
      )}
    </>
  );
}

function clockText(ms: number): string {
  const h = Math.floor(ms / 3600000);
  const m = Math.floor((ms % 3600000) / 60000);
  const s = Math.floor((ms % 60000) / 1000);
  const cs = Math.floor((ms % 1000) / 10);
  return `${h ? `${h}:` : ""}${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}.${String(cs).padStart(2, "0")}`;
}

export function Stopwatch(): JSX.Element {
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [before, setBefore] = useState(0);
  const [now, setNow] = useState(0);
  const [laps, setLaps] = useState<number[]>([]);
  useEffect(() => {
    if (startedAt === null) return;
    let raf = 0;
    const tick = () => {
      setNow(performance.now());
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [startedAt]);
  const elapsed = before + (startedAt === null ? 0 : Math.max(0, now - startedAt));
  return (
    <>
      <p className="tools-stopwatch" aria-live="off">
        {clockText(elapsed)}
      </p>
      <Row>
        {startedAt === null ? (
          <Button variant="primary" onClick={() => setStartedAt(performance.now())}>
            {elapsed ? t("tools.x5.resume") : t("tools.x5.start")}
          </Button>
        ) : (
          <Button
            variant="primary"
            onClick={() => {
              setBefore(elapsed);
              setStartedAt(null);
            }}
          >
            {t("tools.x5.pause")}
          </Button>
        )}
        <Button disabled={startedAt === null} onClick={() => setLaps([elapsed, ...laps])}>
          {t("tools.x5.lap")}
        </Button>
        <Button
          variant="ghost"
          onClick={() => {
            setStartedAt(null);
            setBefore(0);
            setLaps([]);
          }}
        >
          {t("tools.x5.reset")}
        </Button>
      </Row>
      {laps.length > 0 && (
        <ol reversed>
          {laps.map((l, i) => (
            <li key={i}>
              {clockText(l)} <span className="muted">(+{clockText(l - (laps[i + 1] ?? 0))})</span>
            </li>
          ))}
        </ol>
      )}
    </>
  );
}

export function EmojiPicker(): JSX.Element {
  const [all, setAll] = useState<{ ch: string; cat: string; name: string }[]>([]);
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("");
  useEffect(() => {
    void import("../lib/emoji-data").then((m) => setAll(m.EMOJI.split("\n").map((l) => {
      const [ch, c, name] = l.split("\t");
      return { ch, cat: c, name };
    })));
  }, []);
  const cats = [...new Set(all.map((e) => e.cat))];
  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const shown = all.filter((e) => (!cat || e.cat === cat) && words.every((w) => e.name.includes(w))).slice(0, 600);
  return (
    <>
      <Row>
        <input type="search" className="tools-search" value={q} placeholder={t("tools.x5.emojiSearch")} aria-label={t("tools.x5.emojiSearch")} onChange={(e) => setQ(e.target.value)} />
        <Pick label={t("tools.x5.group")} value={cat} options={[["", t("tools.x5.all")], ...cats.map((c) => [c, c] as const)]} onChange={setCat} />
      </Row>
      <div className="tools-emoji">
        {shown.map((e) => (
          <button
            key={e.ch}
            type="button"
            className="ghost"
            title={e.name}
            aria-label={e.name}
            onClick={() => void navigator.clipboard?.writeText(e.ch)}
          >
            {e.ch}
          </button>
        ))}
      </div>
      <p className="muted">{t("tools.x5.emojiHint")}</p>
    </>
  );
}

export function AsciiArt(): JSX.Element {
  const [text, setText] = useState("Hallo");
  const [char, setChar] = useState("#");
  return (
    <>
      <Row>
        <Field label={t("tools.x5.text")} value={text} onChange={setText} />
        <Field label={t("tools.x5.char")} value={char} onChange={(v) => setChar(v.slice(-1) || "#")} />
      </Row>
      <OutBox label={t("tools.output")} value={asciiArt(text, char)} rows={6} />
    </>
  );
}

export function PhoneParse(): JSX.Element {
  const [input, setInput] = useState("0470 12 34 56");
  const [country, setCountry] = useState("BE");
  const r = input.trim() ? parsePhone(input, country) : null;
  return (
    <>
      <Row>
        <Field label={t("tools.x5.phone")} value={input} onChange={setInput} />
        <Pick label={t("tools.x5.country")} value={country} options={Object.entries(PHONE_COUNTRIES).map(([k, c]) => [k, `${c.name} (+${c.code})`] as const)} onChange={setCountry} />
      </Row>
      {r && (
        <>
          <OutLine label={t("tools.x5.valid")} value={r.valid ? t("tools.x5.yes") : t("tools.x5.no")} />
          <OutLine label={t("tools.x5.country")} value={r.country ? PHONE_COUNTRIES[r.country].name : "-"} />
          <OutLine label="E.164" value={r.e164} />
          <OutLine label={t("tools.x5.international")} value={r.international} />
          <OutLine label={t("tools.x5.national")} value={r.national} />
          {r.mobile !== null && <OutLine label={t("tools.x5.mobile")} value={r.mobile ? t("tools.x5.yes") : t("tools.x5.no")} />}
          <OutLine label={t("tools.x5.telLink")} value={`tel:${r.e164}`} />
        </>
      )}
    </>
  );
}

const COMMANDS: [string, string][] = [
  ["bold", "B"],
  ["italic", "I"],
  ["underline", "U"],
  ["strikeThrough", "S"],
  ["insertUnorderedList", "•"],
  ["insertOrderedList", "1."],
  ["formatBlock:h2", "H2"],
  ["formatBlock:h3", "H3"],
  ["formatBlock:p", "¶"],
  ["createLink", "🔗"],
  ["removeFormat", "⨯"],
];

export function HtmlEditor(): JSX.Element {
  const box = useRef<HTMLDivElement>(null);
  const [html, setHtml] = useState(() =>
    locale() === "en" ? "<h2>Title</h2><p>Type your <strong>text</strong> here.</p>" : "<h2>Titel</h2><p>Typ hier je <strong>tekst</strong>.</p>",
  );
  useEffect(() => {
    if (box.current) box.current.innerHTML = html;
  }, []);
  function run(cmd: string): void {
    const [name, arg] = cmd.split(":");
    if (name === "createLink") {
      const url = window.prompt("URL");
      if (!url) return;
      document.execCommand(name, false, url);
    } else document.execCommand(name, false, arg);
    box.current?.focus();
    setHtml(box.current?.innerHTML ?? "");
  }
  return (
    <>
      <div className="tools-wysiwyg-bar" role="toolbar" aria-label={t("tools.x5.formatting")}>
        {COMMANDS.map(([c, label]) => (
          <button key={c} type="button" className="ghost" aria-label={t(`tools.x5.cmd.${c.split(":").join("_")}` as MessageKey)} onMouseDown={(e) => e.preventDefault()} onClick={() => run(c)}>
            {label}
          </button>
        ))}
      </div>
      <div
        ref={box}
        className="tools-wysiwyg"
        contentEditable
        role="textbox"
        aria-multiline="true"
        aria-label={t("tools.x5.editor")}
        onInput={() => setHtml(box.current?.innerHTML ?? "")}
      />
      <OutBox label="HTML" value={html} rows={6} />
    </>
  );
}

export function Benchmark(): JSX.Element {
  const [series, setSeries] = useState([
    { name: "A", values: "12.1 11.8 12.4 12.0" },
    { name: "B", values: "9.6 9.9 10.1 9.7" },
  ]);
  const stats = benchmark(series);
  const n = (x: number) => x.toLocaleString(undefined, { maximumFractionDigits: 3 });
  return (
    <>
      {series.map((s, i) => (
        <Row key={i}>
          <Field label={t("tools.x5.suite")} value={s.name} onChange={(v) => setSeries(series.map((x, j) => (j === i ? { ...x, name: v } : x)))} />
          <Field label={t("tools.x5.measurements")} value={s.values} onChange={(v) => setSeries(series.map((x, j) => (j === i ? { ...x, values: v } : x)))} />
          <Button variant="ghost" disabled={series.length < 2} onClick={() => setSeries(series.filter((_, j) => j !== i))}>
            {t("tools.x5.remove")}
          </Button>
        </Row>
      ))}
      <Button onClick={() => setSeries([...series, { name: String.fromCharCode(65 + series.length), values: "" }])}>{t("tools.x5.addSuite")}</Button>
      {stats.length > 0 && (
        <table className="tools-table">
          <thead>
            <tr>
              {["suite", "n", "mean", "median", "min", "max", "stdev", "vsBest"].map((k) => (
                <th key={k} scope="col">
                  {t(`tools.x5.col.${k}` as "tools.x5.col.n")}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {stats.map((s) => (
              <tr key={s.name}>
                <td>{s.name}</td>
                <td>{s.n}</td>
                <td>{n(s.mean)}</td>
                <td>{n(s.median)}</td>
                <td>{n(s.min)}</td>
                <td>{n(s.max)}</td>
                <td>{n(s.stdev)}</td>
                <td>{s.vsBest === 1 ? "🏆" : `× ${n(s.vsBest)}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
