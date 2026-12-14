// Het hoofdmenu per categorie (Jonas 6-12, "menu bovenaan herschikken per categorie"): een knop
// per categorie met een uitklaplijst. Een categorie met maar één onderdeel (voor jou) is gewoon
// een link; een lege valt weg. Op een telefoon (hamburger) klapt de lijst open onder de knop.
// Het paneel staat "fixed" onder de knop: het menu zelf scrolt opzij (overflow), en dat zou een
// gewoon uitklapvenster afknippen.
// Tabbladbalk (testronde 8/12): een mega-menu. Het paneel heeft koppen (Huishouden, Keuken, Geld)
// als kolommen, of zonder koppen de onderdelen in twee of drie kolommen, met iconen. Onderdelen
// zonder kop naast koppen (Studio, Tools; Jonas 8-12) staan bovenaan, over de hele breedte.
import { type CSSProperties, type JSX, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { Icon } from "./Icon";

export interface NavItem {
  key: string;
  node: ReactNode;
  current: boolean;
}

/** Een kop in het paneel met zijn onderdelen; title null: zonder kop. */
export interface NavPart {
  key: string;
  title: string | null;
  items: readonly NavItem[];
}

export function NavGroup({ label, parts }: { label: string; parts: readonly NavPart[] }): JSX.Element | null {
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const id = useId();
  const items = parts.flatMap((p) => p.items);
  const current = items.some((i) => i.current);
  const titled = parts.some((p) => p.title);
  const columns = parts.filter((p) => p.title).length;

  useEffect(() => {
    if (!open) return;
    const b = button.current;
    const p = panel.current;
    if (b && p) {
      const r = b.getBoundingClientRect();
      p.style.top = `${Math.round(r.bottom + 4)}px`;
      p.style.left = `${Math.round(Math.min(r.left, window.innerWidth - p.offsetWidth - 8))}px`;
    }
    const away = (e: Event) => {
      const target = e.target as Node | null;
      if (target && (button.current?.contains(target) || panel.current?.contains(target))) return;
      setOpen(false);
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        button.current?.focus();
      }
    };
    // Een klik op een link in het paneel: dicht (de navigatie volgt)
    const clicked = (e: MouseEvent) => {
      if ((e.target as HTMLElement | null)?.closest("a")) setOpen(false);
    };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", key);
    p?.addEventListener("click", clicked);
    const resized = () => setOpen(false);
    window.addEventListener("resize", resized);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", key);
      p?.removeEventListener("click", clicked);
      window.removeEventListener("resize", resized);
    };
  }, [open]);

  if (items.length === 0) return null;
  if (items.length === 1) return <>{items[0].node}</>;
  return (
    <span className="nav-group">
      <button
        ref={button}
        type="button"
        className={current ? "nav-group-button current" : "nav-group-button"}
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setOpen(true);
            requestAnimationFrame(() => panel.current?.querySelector<HTMLElement>("a")?.focus());
          }
        }}
      >
        {label}
        <Icon name="chevron-down" size={16} />
      </button>
      <div
        ref={panel}
        id={id}
        className={titled ? "nav-panel nav-mega nav-columns" : `nav-panel nav-mega${items.length > 4 ? " nav-wide" : ""}`}
        style={titled ? ({ "--nav-cols": columns } as CSSProperties) : undefined}
        hidden={!open}
      >
        {titled
          ? parts.map((p) =>
              p.title ? (
                <div key={p.key} className="nav-part" role="group" aria-labelledby={`${id}-${p.key}`}>
                  <span id={`${id}-${p.key}`} className="nav-heading">
                    {p.title}
                  </span>
                  {p.items.map((i) => (
                    <span key={i.key}>{i.node}</span>
                  ))}
                </div>
              ) : (
                <div key={p.key} className="nav-part nav-loose">
                  {p.items.map((i) => (
                    <span key={i.key}>{i.node}</span>
                  ))}
                </div>
              ),
            )
          : items.map((i) => <span key={i.key}>{i.node}</span>)}
      </div>
    </span>
  );
}
