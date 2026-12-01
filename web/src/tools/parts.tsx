// Bouwstenen die elke tool deelt: een invoerveld, een uitvoerveld met Kopiëren, een vinkje en
// een keuzelijst. Klein gehouden; de stijl staat in tools.css.

import { type JSX, type ReactNode, useId, useState } from "react";
import { t } from "../i18n";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";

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

export function FileButton({
  label,
  onFile,
  accept,
}: {
  label: string;
  onFile(f: File): void;
  accept?: string;
}): JSX.Element {
  const id = useId();
  return (
    <span className="tools-file">
      <input
        id={id}
        type="file"
        accept={accept}
        className="tools-offscreen"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) onFile(f);
          e.target.value = "";
        }}
      />
      <label htmlFor={id} className="btn">
        {label}
      </label>
    </span>
  );
}

export function downloadBlob(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
