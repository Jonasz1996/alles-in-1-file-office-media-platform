// De launcher (tabbladbalk, testronde 8/12): alle apps als tegels per categorie, met een zoekveld,
// je favorieten en "Recent gebruikt". Een ster pint een app vast: hij komt rechts in de balk (op
// een telefoon in de onderbalk). Opent met de knop naast het zoekveld, Ctrl/Cmd+K, of Alles in de
// onderbalk. Een eigen chunk: pas bij het eerste openen.
import { type JSX, useEffect, useMemo, useState } from "react";
import { errorText, type MessageKey, t } from "../i18n";
import { Link } from "../links";
import { navigate } from "../router";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { toast } from "../ui/toast";
import { type App, CATEGORIES, sections } from "./apps";
import { launcherShown, MAX_FAVORITES, recentApps, toggleFavorite, typedSoFar, useFavorites } from "./favorites";
import "./launcher.css";

/** Kleine letters, zonder accenten. */
function fold(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

/** De apps die bij de zoekopdracht passen: elk woord in de naam, de categorie of de kop. */
export function findApps(apps: readonly App[], q: string): App[] {
  const words = fold(q).split(/\s+/).filter(Boolean);
  if (words.length === 0) return [...apps];
  return apps.filter((a) => {
    const hay = fold(
      [t(a.label), t(`shell.nav.cat.${a.cat}`), a.sub ? t(`shell.nav.sub.${a.sub}` as MessageKey) : "", a.id].join(" "),
    );
    return words.every((w) => hay.includes(w));
  });
}

export default function Launcher({
  apps,
  userId,
  onClose,
}: {
  apps: readonly App[];
  userId: string;
  onClose: () => void;
}): JSX.Element {
  // Wat je al typte terwijl de launcher nog laadde (nav/favorites.ts), en wat daarna nog kwam
  // voor de focus in het zoekveld stond
  const [q, setQ] = useState(typedSoFar);
  useEffect(() => {
    const all = launcherShown();
    if (all) setQ(all);
  }, []);
  const favorites = useFavorites();
  const recent = useMemo(() => recentApps(userId), [userId]);
  const byId = (ids: readonly string[]) => ids.flatMap((id) => apps.filter((a) => a.id === id));
  const found = q.trim() ? findApps(apps, q) : null;
  const shown = new Set(apps.map((a) => a.id));

  async function pin(app: App) {
    try {
      const ok = await toggleFavorite(app.id, shown);
      if (!ok) toast(t("shell.launcher.full", { n: MAX_FAVORITES }));
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  const grid = (list: readonly App[], label: string) => (
    <ul className="launcher-grid" aria-label={label}>
      {list.map((a) => {
        const pinned = favorites.includes(a.id);
        const name = t(a.label);
        return (
          <li key={a.id} className="launcher-tile">
            <Link to={a.href} onClick={onClose}>
              <Icon name={a.icon} size={24} />
              <span>{name}</span>
            </Link>
            <button
              type="button"
              className="launcher-pin"
              aria-pressed={pinned}
              aria-label={t(pinned ? "shell.launcher.unpin" : "shell.launcher.pin", { name })}
              title={t(pinned ? "shell.launcher.unpin" : "shell.launcher.pin", { name })}
              onClick={() => void pin(a)}
            >
              <Icon name="star" size={16} />
            </button>
          </li>
        );
      })}
    </ul>
  );

  const favs = byId(favorites);
  const last = byId(recent).slice(0, 6);
  return (
    <Dialog title={t("shell.launcher.title")} onClose={onClose} size="l">
      <div className="launcher">
        <input
          type="search"
          className="launcher-search"
          data-autofocus=""
          value={q}
          maxLength={100}
          placeholder={t("shell.launcher.search")}
          aria-label={t("shell.launcher.search")}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            // Enter: de eerste app die past
            if (e.key !== "Enter" || !found?.length) return;
            e.preventDefault();
            onClose();
            navigate(found[0].href);
          }}
        />
        {found ? (
          found.length > 0 ? (
            grid(found, t("shell.launcher.results"))
          ) : (
            <p className="muted">{t("shell.launcher.none")}</p>
          )
        ) : (
          <>
            {favs.length > 0 ? (
              <section>
                <h3>{t("shell.nav.favorites")}</h3>
                {grid(favs, t("shell.nav.favorites"))}
              </section>
            ) : (
              <p className="muted">{t("shell.launcher.hint", { n: MAX_FAVORITES })}</p>
            )}
            {last.length > 0 && (
              <section>
                <h3>{t("shell.launcher.recent")}</h3>
                {grid(last, t("shell.launcher.recent"))}
              </section>
            )}
            {CATEGORIES.map((cat) => {
              const parts = sections(apps, cat);
              if (parts.length === 0) return null;
              const title = t(`shell.nav.cat.${cat}`);
              return (
                <section key={cat}>
                  <h3>{title}</h3>
                  {parts.map((part) =>
                    part.sub ? (
                      <div key={part.sub} className="launcher-part">
                        <h4>{t(`shell.nav.sub.${part.sub}` as MessageKey)}</h4>
                        {grid(part.apps, t(`shell.nav.sub.${part.sub}` as MessageKey))}
                      </div>
                    ) : (
                      <div key={cat}>{grid(part.apps, title)}</div>
                    ),
                  )}
                </section>
              );
            })}
          </>
        )}
      </div>
    </Dialog>
  );
}
