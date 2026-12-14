// Bouwstenen die elke tool deelt: een invoerveld, een uitvoerveld met Kopiëren, een vinkje en
// een keuzelijst. Klein gehouden; de stijl staat in tools.css.

import { type DragEvent, type JSX, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { t } from "../i18n";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";
import { askSave, FromFiles } from "./cloud";

/** Kopiëren werkt ook op http (zonder navigator.clipboard): dan via een tijdelijk tekstveld. */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // val terug op de oude manier
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.className = "tools-offscreen";
  document.body.appendChild(ta);
  ta.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  ta.remove();
  return ok;
}

export function CopyButton({ text, label }: { text: string; label?: string }): JSX.Element {
  const [done, setDone] = useState(false);
  return (
    <Button
      icon={done ? "check" : "copy"}
      variant="ghost"
      disabled={!text}
      onClick={async () => {
        if (await copyText(text)) {
          setDone(true);
          window.setTimeout(() => setDone(false), 1500);
        } else toast(t("tools.copyFailed"));
      }}
    >
      {label ?? (done ? t("tools.copied") : t("tools.copy"))}
    </Button>
  );
}

export function TextBox({
  label,
  value,
  onChange,
  rows = 6,
  mono = true,
  placeholder,
  error,
}: {
  label: string;
  value: string;
  onChange(v: string): void;
  rows?: number;
  mono?: boolean;
  placeholder?: string;
  error?: string | null;
}): JSX.Element {
  const id = useId();
  return (
    <div className="tools-box">
      <label htmlFor={id}>{label}</label>
      <textarea
        id={id}
        rows={rows}
        className={mono ? "tools-mono" : undefined}
        value={value}
        spellCheck={false}
        placeholder={placeholder}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-e` : undefined}
        onChange={(e) => onChange(e.target.value)}
      />
      {error && (
        <p id={`${id}-e`} className="field-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

export function OutBox({
  label,
  value,
  rows = 6,
  extra,
}: {
  label?: string;
  value: string;
  rows?: number;
  extra?: ReactNode;
}): JSX.Element {
  const id = useId();
  return (
    <div className="tools-box">
      <div className="tools-box-head">
        <label htmlFor={id}>{label ?? t("tools.output")}</label>
        <span className="tools-box-actions">
          {extra}
          <CopyButton text={value} />
        </span>
      </div>
      <textarea id={id} rows={rows} className="tools-mono" value={value} readOnly spellCheck={false} />
    </div>
  );
}

/** Eén regel uitvoer met een kopieerknop (voor een tabel van resultaten). */
export function OutLine({ label, value }: { label: string; value: string }): JSX.Element {
  return (
    <div className="tools-line">
      <span className="tools-line-label">{label}</span>
      <code className="tools-line-value">{value}</code>
      <CopyButton text={value} label="" />
    </div>
  );
}

export function Check({
  label,
  checked,
  onChange,
  hideLabel = false,
}: {
  label: string;
  checked: boolean;
  onChange(v: boolean): void;
  /** Alleen voor schermlezers (in een tabel met koppen) */
  hideLabel?: boolean;
}): JSX.Element {
  return (
    <label className="check">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {hideLabel ? <span className="tools-offscreen">{label}</span> : label}
    </label>
  );
}

export function Pick<T extends string | number>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: readonly (readonly [NoInfer<T>, string])[];
  onChange(v: NoInfer<T>): void;
}): JSX.Element {
  const id = useId();
  return (
    <span className="tools-pick">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        value={String(value)}
        onChange={(e) => {
          const hit = options.find(([v]) => String(v) === e.target.value);
          if (hit) onChange(hit[0]);
        }}
      >
        {options.map(([v, text]) => (
          <option key={String(v)} value={String(v)}>
            {text}
          </option>
        ))}
      </select>
    </span>
  );
}

export function NumberInput({
  label,
  value,
  min,
  max,
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  onChange(v: number): void;
}): JSX.Element {
  const id = useId();
  return (
    <span className="tools-pick">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="number"
        min={min}
        max={max}
        value={value}
        onChange={(e) => {
          const n = Math.round(Number(e.target.value));
          if (Number.isFinite(n)) onChange(Math.max(min, Math.min(max, n)));
        }}
      />
    </span>
  );
}

export function Row({ children }: { children: ReactNode }): JSX.Element {
  return <div className="tools-row">{children}</div>;
}

/** Een bestand als bytes inlezen (met een grens: alles gebeurt in de browser). */
export function readFileBytes(file: File): Promise<Uint8Array> {
  return file.arrayBuffer().then((b) => new Uint8Array(b));
}

/** Past dit bestand bij accept ("image/*,.heic,application/pdf")? Leeg = alles. */
export function accepts(file: File, accept?: string): boolean {
  if (!accept) return true;
  const name = file.name.toLowerCase();
  const type = (file.type || "").toLowerCase();
  return accept
    .split(",")
    .map((x) => x.trim().toLowerCase())
    .filter(Boolean)
    .some((rule) =>
      rule.startsWith(".") ? name.endsWith(rule) : rule.endsWith("/*") ? type.startsWith(rule.slice(0, -1)) : type === rule,
    );
}

/** Bestanden kiezen met een knop, door ze op de knop te slepen, of (met paste) door ze te plakken
 * (Ctrl+V, bijv. een schermafbeelding). Wat niet bij accept past, valt weg. */
export function FilePicker({
  label,
  onFiles,
  accept,
  multiple = false,
  paste = false,
}: {
  label: string;
  onFiles(f: File[]): void;
  accept?: string;
  multiple?: boolean;
  paste?: boolean;
}): JSX.Element {
  const id = useId();
  const [over, setOver] = useState(false);
  const latest = useRef(onFiles);
  latest.current = onFiles;

  function take(list: FileList | File[] | null | undefined): boolean {
    const files = [...(list ?? [])].filter((f) => accepts(f, accept));
    if (!files.length) return false;
    latest.current(multiple ? files : files.slice(0, 1));
    return true;
  }

  // Plakken op de hele pagina, maar niet in een tekstveld met gewone tekst (alleen bestanden tellen)
  useEffect(() => {
    if (!paste) return;
    function onPaste(e: ClipboardEvent) {
      if (e.clipboardData?.files.length && take(e.clipboardData.files)) e.preventDefault();
    }
    document.addEventListener("paste", onPaste);
    return () => document.removeEventListener("paste", onPaste);
  }, [paste, accept, multiple]);

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setOver(false);
    take(e.dataTransfer.files);
  }

  return (
    <span
      className={over ? "tools-file tools-file-over" : "tools-file"}
      onDragOver={(e) => {
        if ([...e.dataTransfer.types].includes("Files")) {
          e.preventDefault();
          setOver(true);
        }
      }}
      onDragLeave={() => setOver(false)}
      onDrop={onDrop}
    >
      <input
        id={id}
        type="file"
        multiple={multiple}
        accept={accept}
        className="tools-offscreen"
        onChange={(e) => {
          take(e.target.files);
          e.target.value = "";
        }}
      />
      <label htmlFor={id} className="btn">
        {label}
      </label>
      <FromFiles
        onFile={(f) => {
          if (!take([f])) toast(t("tools.notAccepted", { name: f.name }), { kind: "error" });
        }}
      />
      <span className="muted tools-file-hint">{paste ? t("tools.dropOrPaste") : t("tools.drop")}</span>
    </span>
  );
}

export function FileButton({
  label,
  onFile,
  accept,
  paste = false,
}: {
  label: string;
  onFile(f: File): void;
  accept?: string;
  paste?: boolean;
}): JSX.Element {
  return <FilePicker label={label} accept={accept} paste={paste} onFiles={(f) => onFile(f[0])} />;
}

/** Wat een tool aanbiedt: eerst de vraag "Opslaan in Bestanden" of "Downloaden naar mijn pc"
 * (cloud.tsx; zonder die vraag op de pagina meteen downloaden). */
export function downloadBlob(blob: Blob, name: string): void {
  askSave(blob, name);
}

/** Een klein voorbeeld van een afbeelding van je computer (een object-URL, weer vrijgegeven). */
export function LocalThumb({ file }: { file: File }): JSX.Element {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    const u = URL.createObjectURL(file);
    setUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [file]);
  return <span className="thumb thumb-32">{url && <img src={url} alt="" loading="lazy" decoding="async" />}</span>;
}
