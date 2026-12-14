// Het belletje bovenaan (BACKLOG punt 7): het aantal ongelezen meldingen en een lijst die openklapt.
// Een eigen chunk (App.tsx laadt het lazy): de eerste lading blijft binnen het budget. Bijwerken
// gebeurt live: de server stuurt "notification" (app/notify.py), en na elke nieuwe verbinding
// ("connected") laden we opnieuw.

import { type JSX, useCallback, useEffect, useRef, useState } from "react";
import { useServerEvents } from "../events";
import { fmt, loadAreas, t } from "../i18n";
import { navigate } from "../router";
import { Button, IconButton } from "../ui/Button";
import { badge, groupOf, list, markRead, type Notice, type NoticeGroup, type Notices, noticeText, remove } from "./api";
import "./notify.css";

function useNotices(): [Notices | null, () => void] {
  const [data, setData] = useState<Notices | null>(null);
  const reload = useCallback(() => {
    list().then(setData, () => {
      /* geen verbinding: het belletje blijft zoals het was */
    });
  }, []);
  useEffect(reload, [reload]);
  useServerEvents((e) => {
    if (e.type === "notification" || e.type === "connected") reload();
  });
  return [data, reload];
}

function Row({ n, onOpen, onRemove }: { n: Notice; onOpen(n: Notice): void; onRemove(n: Notice): void }): JSX.Element {
  return (
    <li className={n.read ? "notice" : "notice unread"}>
      <button type="button" className="notice-text" onClick={() => onOpen(n)}>
        <span>{noticeText(n)}</span>
        <small className="muted">{fmt.relative(n.at)}</small>
      </button>
      <IconButton icon="close" label={t("notify.remove")} onClick={() => onRemove(n)} />
    </li>
  );
}

function Bell(): JSX.Element {
  const [data, reload] = useNotices();
  const [open, setOpen] = useState(false);
  const [only, setOnly] = useState<NoticeGroup | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const unread = data?.unread ?? 0;

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  const act = (p: Promise<void>) => p.then(reload, reload);
  const openNotice = (n: Notice) => {
    setOpen(false);
    if (!n.read) void act(markRead([n.id]));
    if (n.link) navigate(n.link);
  };
  const shown = badge(unread);
  return (
    <div className="notify" ref={box}>
      <IconButton
        icon="bell"
        label={t("notify.bell", { n: unread })}
        aria-expanded={open}
        aria-haspopup="true"
        onClick={() => setOpen((o) => !o)}
      />
      {shown && (
        <span className="notify-badge" aria-hidden="true">
          {shown}
        </span>
      )}
      {open && (
        <div className="notify-panel" role="region" aria-label={t("notify.title")}>
          <div className="notify-head">
            <strong>{t("notify.title")}</strong>
            {unread > 0 && (
              <Button variant="link" onClick={() => void act(markRead("all"))}>
                {t("notify.allRead")}
              </Button>
            )}
          </div>
          <div className="notify-filter" role="group" aria-label={t("notify.filter.label")}>
            {([null, "system", "people"] as const).map((g) => (
              <Button key={g ?? "all"} variant="ghost" aria-pressed={only === g} onClick={() => setOnly(g)}>
                {t(g === null ? "notify.filter.all" : g === "system" ? "notify.filter.system" : "notify.filter.people")}
              </Button>
            ))}
          </div>
          {data && data.items.length === 0 && <p className="muted">{t("notify.empty")}</p>}
          <ul>
            {data?.items.filter((n) => only === null || groupOf(n.kind) === only).map((n) => (
              <Row key={n.id} n={n} onOpen={openNotice} onRemove={(x) => void act(remove(x.id))} />
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** Voor App.tsx (lazy): eerst de teksten, dan het belletje. */
export default function BellSlot(): JSX.Element | null {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    let live = true;
    loadAreas(["notify"]).then(() => live && setReady(true), () => {});
    return () => {
      live = false;
    };
  }, []);
  return ready ? <Bell /> : null;
}
