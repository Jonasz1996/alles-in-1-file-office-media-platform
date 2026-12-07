// Het hoofdmenu per categorie (Jonas 6-12, "menu bovenaan herschikken per categorie"): een knop
// per categorie met een uitklaplijst. Een categorie met maar één onderdeel (voor jou) is gewoon
// een link; een lege valt weg. Op een telefoon (hamburger) klapt de lijst open onder de knop.
// Het paneel staat "fixed" onder de knop: het menu zelf scrolt opzij (overflow), en dat zou een
// gewoon uitklapvenster afknippen.
import { type JSX, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { Icon } from "./Icon";

export interface NavItem {
  key: string;
  node: ReactNode;
  current: boolean;
}

export function NavGroup({ label, items }: { label: string; items: readonly NavItem[] }): JSX.Element | null {
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const id = useId();
  const current = items.some((i) => i.current);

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
      <div ref={panel} id={id} className="nav-panel" hidden={!open}>
        {items.map((i) => (
          <span key={i.key}>{i.node}</span>
        ))}
      </div>
    </span>
  );
}
