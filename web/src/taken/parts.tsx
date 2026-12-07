// Kleine onderdelen van Taken: het ronde vinkje, de ster en een categorie.

import type { CSSProperties, JSX } from "react";
import { Icon } from "../ui/Icon";
import { catColor } from "./model";

/** Het ronde vinkje van To Do: een echte checkbox (toetsenbord en schermlezer), anders getekend. */
export function Check({
  checked,
  label,
  disabled,
  onChange,
  small,
}: {
  checked: boolean;
  label: string;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
  small?: boolean;
}): JSX.Element {
  return (
    <label className={small ? "taken-check small" : "taken-check"} data-checked={checked || undefined} title={label}>
      <input type="checkbox" checked={checked} disabled={disabled} aria-label={label} onChange={(e) => onChange(e.target.checked)} />
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="9" />
        <path d="M8 12.5l3 3 5-6" />
      </svg>
    </label>
  );
}

export function Star({
  on,
  label,
  disabled,
  onChange,
}: {
  on: boolean;
  label: string;
  disabled?: boolean;
  onChange: (on: boolean) => void;
}): JSX.Element {
  return (
    <button
      type="button"
      className="taken-star"
      aria-pressed={on}
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={(e) => {
        e.stopPropagation();
        onChange(!on);
      }}
    >
      <Icon name="star" size={20} />
    </button>
  );
}

export function Category({ name, onRemove, removeLabel }: { name: string; onRemove?: () => void; removeLabel?: string }): JSX.Element {
  return (
    <span className="taken-cat" style={{ "--cat": `var(--tag-${catColor(name)})` } as CSSProperties}>
      {name}
      {onRemove && (
        <button type="button" aria-label={removeLabel} title={removeLabel} onClick={onRemove}>
          <Icon name="close" size={16} />
        </button>
      )}
    </span>
  );
}
