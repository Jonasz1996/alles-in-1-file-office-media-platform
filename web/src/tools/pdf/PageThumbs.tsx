// Kleine voorbeelden van de pagina's (POST /api/v1/tools/pdf/thumbs): klik op een pagina om haar
// nummer achteraan in het bereik te zetten. Voor "Pagina's kiezen of herschikken" en "weghalen".
// Met `order` herschik je door te slepen (of met de pijltjes) en haal je pagina's weg.

import { type JSX, useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { t } from "../../i18n";
import { IconButton } from "../../ui/Button";

/** Een paginanummer achteraan een bereik zetten ("1-3" + 5 = "1-3, 5"). */
export function appendPage(spec: string, n: number): string {
  const s = spec.trim().replace(/,\s*$/, "");
  return s ? `${s}, ${n}` : String(n);
}

/** Draaien per pagina: de volgende hoek na een klik (0, 90, 180, 270, 0, ...). */
export function nextTurn(turns: Record<number, number>, n: number): Record<number, number> {
  const next = { ...turns, [n]: ((turns[n] ?? 0) + 90) % 360 };
  if (!next[n]) delete next[n];
  return next;
}

/** Voorbeelden die al opgehaald zijn, per bestand en wachtwoord, zolang de pagina openstaat: wie
 * van tool wisselt (kiezen, weghalen, draaien) vraagt ze niet opnieuw. Hooguit CACHE_SIZE
 * bestanden; het oudst gebruikte valt eruit. */
const CACHE_SIZE = 4;
/** Zoveel voorbeelden komen eerst (backlog-tools punt 97) */
export const FIRST = 12;

const cache = new Map<string, { thumbs: string[]; pages: number }>();

export function cacheGet(key: string): { thumbs: string[]; pages: number } | undefined {
  const hit = cache.get(key);
  if (hit) {
    cache.delete(key);
    cache.set(key, hit);
  }
  return hit;
}

export function cachePut(key: string, value: { thumbs: string[]; pages: number }): void {
  cache.delete(key);
  cache.set(key, value);
  while (cache.size > CACHE_SIZE) cache.delete(cache.keys().next().value as string);
}

/** Een volgorde van paginanummers als bereik: opeenvolgende reeksen (op of af) worden "a-b". */
export function orderToSpec(order: number[]): string {
  const parts: string[] = [];
  let i = 0;
  while (i < order.length) {
    let j = i;
    const step = order[i + 1] - order[i];
    if (step === 1 || step === -1) while (j + 1 < order.length && order[j + 1] - order[j] === step) j++;
    parts.push(j > i ? `${order[i]}-${order[j]}` : String(order[i]));
    i = j + 1;
  }
  return parts.join(", ");
}

/** Een item van plaats `from` naar plaats `to` verplaatsen. */
export function moveTo<T>(list: T[], from: number, to: number): T[] {
  if (from === to || to < 0 || to >= list.length) return list;
  const next = [...list];
  const [x] = next.splice(from, 1);
  next.splice(to, 0, x);
  return next;
}

export function PageThumbs({
  source,
  password,
  onPick,
  turns,
  order,
  onOrder,
}: {
  source: { file?: File; id?: string; key: string; size?: number } | null;
  password: string;
  onPick?(n: number): void;
  /** Bij draaien: de hoek per pagina (de voorbeelden draaien mee) */
  turns?: Record<number, number>;
  /** Herschikken: de paginanummers in hun nieuwe volgorde */
  order?: number[];
  onOrder?(order: number[]): void;
}): JSX.Element | null {
  const dragged = useRef<number | null>(null);
  const [over, setOver] = useState<number | null>(null);
  const [thumbs, setThumbs] = useState<string[] | null>(null);
  const [pages, setPages] = useState(0);
  const key = source?.key ?? "";

  useEffect(() => {
    setThumbs(null);
    if (!source) return;
    // De grootte erbij: een nieuwe versie van hetzelfde bestand (zelfde id) krijgt nieuwe voorbeelden
    const cacheKey = `${key}\n${source.size ?? ""}\n${password}`;
    const hit = cacheGet(cacheKey);
    if (hit) {
      setThumbs(hit.thumbs);
      setPages(hit.pages);
      return;
    }
    let live = true;
    // Eerst de eerste FIRST pagina's (snel iets te zien), dan de rest in één tweede vraag
    async function part(start: number, count?: number): Promise<{ pages: number; thumbs: string[] } | null> {
      const form = new FormData();
      if (source?.file) form.append("files", source.file);
      if (source?.id) form.append("ids", source.id);
      form.append("opts", JSON.stringify({ height: 120, password: password || undefined, start, count }));
      // Bij 429 (één zware tool per gebruiker) even wachten
      for (let attempt = 0; attempt < 5 && live; attempt++) {
        const r = await api.rawRequest("/api/v1/tools/pdf/thumbs", { method: "POST", body: form }).catch(() => null);
        if (r?.status === 429) {
          await new Promise((done) => window.setTimeout(done, 700));
          continue;
        }
        return r?.ok ? ((await r.json()) as { pages: number; thumbs: string[] }) : null;
      }
      return null;
    }
    (async () => {
      const first = await part(0, FIRST);
      if (!live || !first) return;
      setThumbs(first.thumbs);
      setPages(first.pages);
      let all = first.thumbs;
      if (first.pages > all.length && all.length === FIRST) {
        const rest = await part(FIRST);
        if (rest) all = [...all, ...rest.thumbs];
        if (live) setThumbs(all);
      }
      cachePut(cacheKey, { thumbs: all, pages: first.pages });
    })();
    return () => {
      live = false;
    };
  }, [key, source?.size, password]);

  if (!thumbs?.length) return null;
  if (order && onOrder) {
    const drop = (to: number) => {
      if (dragged.current !== null) onOrder(moveTo(order, dragged.current, to));
      dragged.current = null;
      setOver(null);
    };
    return (
      <div className="tools-thumbs-wrap">
        <p className="muted">{t("tools.pdf.thumbsOrderHint")}</p>
        <ol className="tools-thumbs" aria-label={t("tools.pdf.thumbsOrder")}>
          {order.map((n, i) => (
            <li
              // biome-ignore lint/suspicious/noArrayIndexKey: dezelfde pagina mag twee keer voorkomen
              key={`${n}-${i}`}
              className={over === i ? "tools-thumb-over" : undefined}
              draggable
              onDragStart={(e) => {
                dragged.current = i;
                e.dataTransfer.effectAllowed = "move";
                e.dataTransfer.setData("text/plain", String(n));
              }}
              onDragOver={(e) => {
                e.preventDefault();
                setOver(i);
              }}
              onDragLeave={() => setOver((v) => (v === i ? null : v))}
              onDrop={(e) => {
                e.preventDefault();
                drop(i);
              }}
              onDragEnd={() => {
                dragged.current = null;
                setOver(null);
              }}
            >
              <div className="tools-thumb-card">
                {thumbs[n - 1] ? <img src={thumbs[n - 1]} alt={t("tools.pdf.thumbPage", { n })} draggable={false} /> : null}
                <span>{n}</span>
                <span className="tools-thumb-tools">
                  <IconButton icon="chevron-left" label={t("tools.pdf.thumbEarlier", { n })} disabled={i === 0} onClick={() => onOrder(moveTo(order, i, i - 1))} />
                  <IconButton icon="chevron-right" label={t("tools.pdf.thumbLater", { n })} disabled={i === order.length - 1} onClick={() => onOrder(moveTo(order, i, i + 1))} />
                  <IconButton icon="close" label={t("tools.pdf.thumbDrop", { n })} disabled={order.length === 1} onClick={() => onOrder(order.filter((_, k) => k !== i))} />
                </span>
              </div>
            </li>
          ))}
        </ol>
      </div>
    );
  }
  return (
    <div className="tools-thumbs-wrap">
      <p className="muted">{turns ? t("tools.pdf.thumbsRotateHint") : t("tools.pdf.thumbsHint")}</p>
      <ul className="tools-thumbs">
        {thumbs.map((src, i) => (
          <li key={i}>
            <button
              type="button"
              onClick={() => onPick?.(i + 1)}
              aria-label={turns ? t("tools.pdf.thumbRotate", { n: i + 1, deg: turns[i + 1] ?? 0 }) : t("tools.pdf.thumbAdd", { n: i + 1 })}
            >
              <img src={src} alt="" style={turns?.[i + 1] ? { transform: `rotate(${turns[i + 1]}deg)` } : undefined} />
              <span>
                {i + 1}
                {turns?.[i + 1] ? ` · ${turns[i + 1]}°` : ""}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {pages > thumbs.length && <p className="muted">{t("tools.pdf.thumbsMore", { n: thumbs.length, total: pages })}</p>}
    </div>
  );
}
