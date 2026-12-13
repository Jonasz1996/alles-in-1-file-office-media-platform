// /meldingen (plugin meldingen, docs/meldingen.md): het centrale meldingsysteem, Communicatie →
// Meldingen (Jonas 8/12: alle meldingen van de hele cluster op één plek). Bovenaan het
// statusbord (per applicatie groen/oranje/rood en de open problemen), daaronder de lijst: één regel
// per probleem (herhalingen gebundeld op probleem-ID), filteren op kanaal, de 5 niveaus, open of
// opgelost en ongelezen; sorteren op tijd of ernst. Gelezen per gebruiker. De server haalt elke
// minuut op; de pagina ververst bij de live gebeurtenis "meldingen" en met Vernieuwen.

import { type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { useReloadOn } from "../events";
import { errorText, fmt, t } from "../i18n";
import type { RouteProps } from "../router";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  filterQuery,
  type Filters,
  LEVELS,
  safeLink,
  pollText,
  stateLabel,
} from "./filters";
import "./meldingen.css";
import { MessagesTabs } from "../messages/MessagesTabs";

const API = "/api/v1/meldingen";

export interface Kanaal {
  topic: string;
  name: string;
  state: "ok" | "warn" | "problem" | "down" | "unknown";
  open: number;
  top: number;
  unread: number;
  error: string | null;
  error_since?: string | null;
  detail?: string | null;
  polled_at: string | null;
  /** Testronde 13/12: het laatste bericht van dit kanaal, en of het al lang stil is */
  last_at?: string | null;
  silent?: boolean;
  silent_hours?: number;
}
interface Board {
  kanalen: Kanaal[];
  unread: number;
  server: string;
}
export interface Probleem {
  id: string;
  kanaal: string;
  kanaal_naam: string;
  title: string;
  message: string;
  priority: number;
  tags: string[];
  click: string | null;
  first_at: string;
  last_at: string;
  count: number;
  open: boolean;
  closed_at: string | null;
  unread: boolean;
}
interface Bericht {
  id: string;
  at: string;
  title: string;
  message: string;
  priority: number;
  opgelost: boolean;
}

export default function MeldingenPage(_: RouteProps): JSX.Element {
  const [board, setBoard] = useState<Board | null>(null);
  const [items, setItems] = useState<Probleem[] | null>(null);
  const [more, setMore] = useState(false);
  const [filters, setFilters] = useState<Filters>({
    kanaal: null,
    levels: [],
    staat: "alle",
    ongelezen: false,
    sort: "tijd",
  });
  const [opened, setOpened] = useState<string | null>(null);

  const loadBoard = useCallback(() => {
    api
      .request<Board>("GET", API)
      .then(setBoard, (e) => toast(errorText(e), { kind: "error" }));
  }, []);
  const loadItems = useCallback(
    (from?: Probleem[]) => {
      api
        .request<{
          items: Probleem[];
        }>("GET", `${API}/problemen?${filterQuery(filters, from)}`)
        .then(
          (r) => {
            setItems(from ? [...from, ...r.items] : r.items);
            setMore(r.items.length === 50);
          },
          (e) => toast(errorText(e), { kind: "error" }),
        );
    },
    [filters],
  );
  const reload = useCallback(() => {
    loadBoard();
    loadItems();
  }, [loadBoard, loadItems]);
  useEffect(loadBoard, [loadBoard]);
  useEffect(() => {
    setItems(null);
    loadItems();
  }, [loadItems]);
  useReloadOn((e) => e.type === "meldingen", reload, 300);

  async function act(work: () => Promise<unknown>) {
    try {
      await work();
      reload();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function refresh() {
    try {
      const r = await api.request<{
        new: number;
        errors: Record<string, string>;
      }>("POST", `${API}/vernieuwen`);
      const bad = Object.keys(r.errors);
      if (bad.length)
        toast(t("meldingen.error", { topics: bad.join(", ") }), {
          kind: "error",
        });
      reload();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  const set = (change: Partial<Filters>) =>
    setFilters((f) => ({ ...f, ...change }));
  const read = (ids: string[], value: boolean) =>
    act(() => api.request("POST", `${API}/gelezen`, { ids, read: value }));

  return (
    <main className="meld-page wide">
      <MessagesTabs current="alerts" />
      <PageTitle
        actions={
          <Button onClick={() => void refresh()}>
            {t("meldingen.refresh")}
          </Button>
        }
      >
        {t("meldingen.title")}
      </PageTitle>
      {board === null && <Spinner />}
      {board && board.kanalen.length === 0 && (
        <EmptyState icon="list" title={t("meldingen.title")}>
          {t("meldingen.noChannels")}
        </EmptyState>
      )}
      {board && board.kanalen.length > 0 && (
        <>
          <section aria-label={t("meldingen.board")} className="meld-board">
            {board.kanalen.map((k) => (
              <button
                type="button"
                key={k.topic}
                className={`meld-tile state-${k.state}${filters.kanaal === k.topic ? " current" : ""}`}
                aria-pressed={filters.kanaal === k.topic}
                onClick={() =>
                  set({ kanaal: filters.kanaal === k.topic ? null : k.topic })
                }
                title={k.error ? t("meldingen.unreachable") : undefined}
              >
                <span className="meld-dot" aria-hidden="true" />
                <strong>{k.name}</strong>
                <span>
                  {k.open > 0
                    ? t("meldingen.openCount", { n: k.open })
                    : stateLabel(k)}
                </span>
                {k.unread > 0 && (
                  <span className="badge">
                    {t("meldingen.unreadCount", { n: k.unread })}
                  </span>
                )}
                {/* Testronde 13/12: ook met open problemen zien of het ophalen nog werkt */}
                {k.error && (
                  <span className="meld-alert">{pollText(k)}</span>
                )}
                {!k.error && k.silent && (
                  <span className="meld-alert">
                    {t("meldingen.silent", { n: k.silent_hours ?? 0 })}
                  </span>
                )}
                <small className="meld-last">
                  {k.last_at
                    ? t("meldingen.lastAt", { at: fmt.dateTime(k.last_at) })
                    : t("meldingen.lastNever")}
                </small>
              </button>
            ))}
          </section>

          <section aria-label={t("meldingen.list")} className="meld-list">
            <div className="meld-filters">
              <label>
                {t("meldingen.channel")}{" "}
                <select
                  value={filters.kanaal ?? ""}
                  onChange={(e) => set({ kanaal: e.target.value || null })}
                >
                  <option value="">{t("meldingen.allChannels")}</option>
                  {board.kanalen.map((k) => (
                    <option key={k.topic} value={k.topic}>
                      {k.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("meldingen.state")}{" "}
                <select
                  value={filters.staat}
                  onChange={(e) =>
                    set({ staat: e.target.value as Filters["staat"] })
                  }
                >
                  <option value="alle">{t("meldingen.stateAll")}</option>
                  <option value="open">{t("meldingen.stateOpen")}</option>
                  <option value="dicht">{t("meldingen.stateClosed")}</option>
                </select>
              </label>
              <label>
                {t("meldingen.sort")}{" "}
                <select
                  value={filters.sort}
                  onChange={(e) =>
                    set({ sort: e.target.value as Filters["sort"] })
                  }
                >
                  <option value="tijd">{t("meldingen.sortTime")}</option>
                  <option value="prio">{t("meldingen.sortPrio")}</option>
                </select>
              </label>
              <label className="meld-check">
                <input
                  type="checkbox"
                  checked={filters.ongelezen}
                  onChange={(e) => set({ ongelezen: e.target.checked })}
                />{" "}
                {t("meldingen.unreadOnly")}
              </label>
              <fieldset className="meld-levels">
                <legend>{t("meldingen.levels")}</legend>
                {LEVELS.map(([n, key]) => (
                  <label key={n} className={`prio-${n}`}>
                    <input
                      type="checkbox"
                      checked={filters.levels.includes(n)}
                      onChange={(e) =>
                        set({
                          levels: e.target.checked
                            ? [...filters.levels, n]
                            : filters.levels.filter((x) => x !== n),
                        })
                      }
                    />{" "}
                    {t(key)}
                  </label>
                ))}
              </fieldset>
              <Button
                onClick={() =>
                  void act(() =>
                    api.request("POST", `${API}/gelezen`, {
                      all: true,
                      kanaal: filters.kanaal,
                    }),
                  )
                }
              >
                {t("meldingen.readAll")}
              </Button>
            </div>
            {items === null && <Spinner />}
            {items?.length === 0 && (
              <p className="muted">{t("meldingen.empty")}</p>
            )}
            <ul className="meld-items">
              {items?.map((p) => (
                <Item
                  key={p.id}
                  p={p}
                  opened={opened === p.id}
                  onToggle={() => setOpened(opened === p.id ? null : p.id)}
                  onRead={read}
                />
              ))}
            </ul>
            {more && items && items.length > 0 && (
              <Button onClick={() => loadItems(items)}>
                {t("meldingen.more")}
              </Button>
            )}
          </section>
        </>
      )}
    </main>
  );
}

function Item({
  p,
  opened,
  onToggle,
  onRead,
}: {
  p: Probleem;
  opened: boolean;
  onToggle: () => void;
  onRead: (ids: string[], value: boolean) => void;
}): JSX.Element {
  const [history, setHistory] = useState<Bericht[] | null>(null);
  useEffect(() => {
    if (!opened) return;
    api
      .request<{ berichten: Bericht[] }>("GET", `${API}/problemen/${p.id}`)
      .then(
        (r) => setHistory(r.berichten),
        (e) => toast(errorText(e), { kind: "error" }),
      );
  }, [opened, p.id, p.last_at]);
  const link = safeLink(p.click);
  return (
    <li
      className={`prio-${p.priority}${p.unread ? " unread" : ""}${p.open ? " open" : " closed"}`}
    >
      <div className="meld-head">
        <span className={`meld-prio prio-${p.priority}`}>{p.priority}</span>
        <strong>{p.title || p.message.slice(0, 80)}</strong>
        {p.count > 1 && (
          <span className="meld-count">
            {t("meldingen.times", { n: p.count })}
          </span>
        )}
        {!p.open && p.priority >= 3 && (
          <span className="meld-resolved">{t("meldingen.resolved")}</span>
        )}
        <span className="muted">
          {p.kanaal_naam} · {fmt.dateTime(p.last_at)}
          {p.count > 1
            ? ` · ${t("meldingen.since", { at: fmt.dateTime(p.first_at) })}`
            : ""}
          {p.closed_at && p.priority >= 3
            ? ` · ${t("meldingen.closedAt", { at: fmt.dateTime(p.closed_at) })}`
            : ""}
        </span>
      </div>
      {p.title && p.message && <p className="meld-text">{p.message}</p>}
      <p className="meld-actions">
        {link && (
          <a href={link} target="_blank" rel="noopener noreferrer">
            {t("meldingen.open")}
          </a>
        )}{" "}
        <button
          type="button"
          className="link"
          onClick={() => onRead([p.id], p.unread)}
        >
          {p.unread ? t("meldingen.markRead") : t("meldingen.markUnread")}
        </button>{" "}
        <button
          type="button"
          className="link"
          aria-expanded={opened}
          onClick={onToggle}
        >
          {opened ? t("meldingen.hide") : t("meldingen.details")}
        </button>
      </p>
      {opened && history === null && <Spinner />}
      {opened && history && (
        <ol className="meld-history">
          {history.map((b) => (
            <li
              key={b.id}
              className={b.opgelost ? "resolved" : `prio-${b.priority}`}
            >
              <span className="muted">{fmt.dateTime(b.at)}</span>{" "}
              {b.title || b.message}
            </li>
          ))}
        </ol>
      )}
    </li>
  );
}
