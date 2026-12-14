// Agenda's delen (BACKLOG punt 14), onder Agenda → Verbinden: per eigen agenda wie hem ziet,
// iemand of een groep erbij zoeken (dezelfde zoeklijst als bij mappen delen) en om te lezen
// of te bewerken delen. De ander ziet de agenda in de web-app en in zijn agenda-app.

import { type JSX, useEffect, useState } from "react";
import { api, type Directory } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";
import { type CalendarShare, calendarShares, type DavCollection, shareCalendar, unshareCalendar } from "./api";

export function ShareCalendar({ c, onClose }: { c: DavCollection; onClose: () => void }): JSX.Element {
  const [shares, setShares] = useState<CalendarShare[] | null>(null);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<Directory | null>(null);
  const [permission, setPermission] = useState<"read" | "write">("read");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    calendarShares(c.id)
      .then(setShares)
      .catch((e) => toast(errorText(e), { kind: "error" }));
  }, [c.id]);

  useEffect(() => {
    const needle = q.trim();
    if (!needle) {
      setFound(null);
      return;
    }
    let live = true;
    const timer = setTimeout(() => {
      api
        .directory(needle)
        .then((d) => live && setFound(d))
        .catch(() => live && setFound(null));
    }, 250);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [q]);

  async function add(to: { user_id: string } | { group_id: string }, name: string) {
    setBusy(true);
    try {
      setShares(await shareCalendar(c.id, to, permission));
      toast(t("agenda.share.added", { name }));
      setQ("");
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  async function remove(s: CalendarShare) {
    try {
      await unshareCalendar(s.id);
      setShares((cur) => (cur ?? []).filter((x) => x.id !== s.id));
      toast(t("agenda.share.removed", { name: s.name }));
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  return (
    <div className="agenda-share" role="group" aria-label={t("agenda.share.title", { name: c.name })}>
      <p className="muted">{t("agenda.share.intro")}</p>
      {shares && shares.length === 0 && <p className="muted">{t("agenda.share.none")}</p>}
      {shares && shares.length > 0 && (
        <ul>
          {shares.map((s) => (
            <li key={s.id}>
              {s.name} <span className="muted">({t(`agenda.share.${s.permission}`)})</span>{" "}
              <Button onClick={() => void remove(s)}>{t("agenda.share.stop")}</Button>
            </li>
          ))}
        </ul>
      )}
      {!c.source_url && (
        <label>
          {t("agenda.share.permission")}{" "}
          <select value={permission} onChange={(e) => setPermission(e.target.value as "read" | "write")}>
            <option value="read">{t("agenda.share.read")}</option>
            <option value="write">{t("agenda.share.write")}</option>
          </select>
        </label>
      )}
      <label className="agenda-share-search">
        {t("agenda.share.search")}
        <input type="search" value={q} autoComplete="off" onChange={(e) => setQ(e.target.value)} />
      </label>
      {found && (
        <ul className="agenda-share-found">
          {found.users.map((p) => (
            <li key={p.id}>
              <Button busy={busy} onClick={() => void add({ user_id: p.id }, p.display_name)}>
                {p.display_name} <span className="muted">{p.email}</span>
              </Button>
            </li>
          ))}
          {found.groups.map((g) => (
            <li key={g.id}>
              <Button busy={busy} onClick={() => void add({ group_id: g.id }, g.name)}>
                {t("agenda.share.group", { name: g.name })}
              </Button>
            </li>
          ))}
          {found.users.length + found.groups.length === 0 && <li className="muted">{t("agenda.share.nobody")}</li>}
        </ul>
      )}
      <Button variant="ghost" onClick={onClose}>
        {t("common.close")}
      </Button>
    </div>
  );
}
