// Achtergrondwerk op /beheer (BACKLOG punt 55): per ronde die op één node tegelijk loopt
// (api/app/singleton.py) welke node hem het laatst draaide, wanneer en of het lukte. Zo zie je in
// het cluster dat het slot werkt. De API staat in api/app/routers/admin_background.py.
import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, type MessageKey, t } from "../i18n";

export interface BackgroundRound {
  name: string;
  node: string;
  started_at: string;
  seconds: number;
  error: string | null;
}

const KNOWN = ["agenda-abonnementen", "agenda-herinneringen", "mediabeheer", "nas-sync"] as const;

/** De naam van een ronde in gewone taal (een onbekende blijft zoals hij is). */
export function roundName(name: string): string {
  return (KNOWN as readonly string[]).includes(name) ? t(`admin.background.names.${name}` as MessageKey) : name;
}

export default function BackgroundBlock(): JSX.Element | null {
  const [rounds, setRounds] = useState<BackgroundRound[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api
      .request<{ rounds: BackgroundRound[] }>("GET", "/api/v1/admin/background")
      .then((r) => live && setRounds(r.rounds))
      .catch((e) => live && setError(errorText(e)));
    return () => {
      live = false;
    };
  }, []);

  if (!error && (!rounds || rounds.length === 0)) return null;
  return (
    <section aria-labelledby="admin-background">
      <h3 id="admin-background">{t("admin.background.title")}</h3>
      <p className="muted">{t("admin.background.intro")}</p>
      {error && <p className="field-error">{error}</p>}
      {rounds && (
        <div className="table-wrap">
          <table className="admin-table">
            <thead>
              <tr>
                <th>{t("admin.background.round")}</th>
                <th>{t("admin.overview.node")}</th>
                <th>{t("admin.background.last")}</th>
                <th>{t("admin.background.state")}</th>
              </tr>
            </thead>
            <tbody>
              {rounds.map((r) => (
                <tr key={r.name}>
                  <td>{roundName(r.name)}</td>
                  <td>{r.node}</td>
                  <td>{fmt.dateTime(r.started_at)}</td>
                  <td className={r.error ? "down" : "up"}>
                    {r.error ? t("admin.background.failed", { error: r.error }) : t("admin.background.ok", { seconds: r.seconds.toFixed(1) })}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
