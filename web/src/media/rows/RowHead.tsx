// De kop van een rij kaarten met pijltjes links en rechts (UX 1-12): een klik schuift de rij
// een scherm verder, in plaats van een schuifbalk. Alleen voor de muis: met het toetsenbord
// verplaatsen ← en → de focus al (CardRow, ContinueRow), dus de pijltjes zitten niet in de
// tabvolgorde en niet in de toegankelijkheidsboom. Ze staan er alleen als de rij niet past.

import { type JSX, type RefObject, useEffect, useState } from "react";
import { Icon } from "../../ui/Icon";

export function RowHead({ id, title, list }: { id: string; title: string; list: RefObject<HTMLUListElement | null> }): JSX.Element {
  const [ends, setEnds] = useState({ start: true, end: true });
  useEffect(() => {
    const el = list.current;
    if (!el) return;
    const measure = () =>
      setEnds({ start: el.scrollLeft <= 1, end: el.scrollLeft + el.clientWidth >= el.scrollWidth - 1 });
    measure();
    el.addEventListener("scroll", measure, { passive: true });
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => {
      el.removeEventListener("scroll", measure);
      ro.disconnect();
    };
  }, [list]);
  const go = (dir: 1 | -1) => {
    const el = list.current;
    if (el) el.scrollBy({ left: dir * el.clientWidth * 0.9, behavior: "smooth" });
  };
  return (
    <div className="media-row-head">
      <h2 id={`media-row-${id}`}>{title}</h2>
      {!(ends.start && ends.end) && (
        <span className="media-row-arrows" aria-hidden="true">
          <button type="button" className="icon-button ghost" tabIndex={-1} disabled={ends.start} onClick={() => go(-1)}>
            <Icon name="chevron-left" size={20} />
          </button>
          <button type="button" className="icon-button ghost" tabIndex={-1} disabled={ends.end} onClick={() => go(1)}>
            <Icon name="chevron-right" size={20} />
          </button>
        </span>
      )}
    </div>
  );
}
