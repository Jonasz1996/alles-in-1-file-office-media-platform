// Beheer → Plugins → Navigatie → Regio's (plugin navigatie, docs/navigatie.md): welke kaarten er
// op het platform staan, hoe groot ze zijn (schatting, of exact na "Grootte berekenen"), de vrije
// ruimte in de opslagmap, installeren en verwijderen, en de stand van de routeserver met de
// OSM-extracten die hij bouwt. Een eigen chunk: laadt pas als je het blok openklapt.
import { type JSX, useState } from "react";
import { usePolling } from "../admin/usePolling";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { toast } from "../ui/toast";
import { computeSize, getRegions, install, type RegionRow, removeRegion, size } from "./api";
import "./navigatie.css";

function progressText(r: RegionRow): string {
  const j = r.job;
  if (!j) return "";
  if (j.fase === "tegels" || j.fase === "downloaden") {
    const pct = j.total ? Math.floor((100 * j.done) / j.total) : 0;
    return t("admin.plugins.navigatie.progress", { fase: j.fase, pct, done: size(j.done), total: size(j.total) });
  }
  return j.fase;
}

export default function RegiosPanel(): JSX.Element {
  const polled = usePolling(() => getRegions(), 3000, { timeoutMs: 20_000 });
  const [busy, setBusy] = useState<string | null>(null);
  const data = polled.data;

  async function act(id: string, fn: () => Promise<unknown>, done?: string) {
    setBusy(id);
    try {
      await fn();
      if (done) toast(done, { kind: "ok" });
      await polled.reload();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(null);
    }
  }

  if (!data) return <p>{polled.error ? errorText(polled.error) : t("common.loading")}</p>;
  const rs = data.routeserver;
  return (
    <div className="stack nav-admin">
      <p>
        {t("admin.plugins.navigatie.storage", { path: data.storage })}
        {data.free != null && <> · {t("admin.plugins.navigatie.free", { free: size(data.free) })}</>}
      </p>
      <table className="nav-admin-table">
        <thead>
          <tr>
            <th>{t("admin.plugins.navigatie.region")}</th>
            <th>{t("admin.plugins.navigatie.map")}</th>
            <th>{t("admin.plugins.navigatie.routes")}</th>
            <th>{t("admin.plugins.navigatie.status")}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {data.regions.map((r) => {
            const mapSize = r.installed?.bytes ?? r.exact?.kaart ?? r.estimate.kaart;
            const exact = r.installed != null || r.exact != null;
            const tooBig = data.free != null && r.status === "niet" && mapSize > data.free;
            return (
              <tr key={r.id}>
                <th scope="row">{r.name}</th>
                <td>
                  {exact ? "" : "± "}
                  {size(mapSize)}
                  {tooBig && <div className="nav-warn">{t("admin.plugins.navigatie.tooBig")}</div>}
                </td>
                <td>
                  ± {size(r.estimate.routes)}
                  <div className="muted nav-small">{t("admin.plugins.navigatie.ram", { ram: size(r.estimate.ram_bouwen) })}</div>
                </td>
                <td>
                  {t(`admin.plugins.navigatie.st.${r.status}`)}
                  {r.status === "bezig" && <div className="muted nav-small">{progressText(r)}</div>}
                  {r.job?.error && <div className="nav-warn">{r.job.error}</div>}
                </td>
                <td className="nav-admin-actions">
                  {r.status !== "klaar" && r.status !== "bezig" && (
                    <>
                      {!r.exact && (
                        <Button variant="ghost" busy={busy === `${r.id}:size`} onClick={() => void act(`${r.id}:size`, () => computeSize(r.id))}>
                          {t("admin.plugins.navigatie.compute")}
                        </Button>
                      )}
                      <Button
                        variant="primary"
                        busy={busy === r.id}
                        onClick={async () => {
                          const yes = await confirm({
                            title: t("admin.plugins.navigatie.install"),
                            message: t("admin.plugins.navigatie.confirmInstall", { name: r.name, size: size(mapSize) }),
                            confirm: t("admin.plugins.navigatie.install"),
                          });
                          if (yes) await act(r.id, () => install(r.id), t("admin.plugins.navigatie.started"));
                        }}
                      >
                        {t(r.status === "fout" || r.status === "onderbroken" ? "admin.plugins.navigatie.retry" : "admin.plugins.navigatie.install")}
                      </Button>
                    </>
                  )}
                  {(r.status === "klaar" || r.status === "bezig") && (
                    <Button
                      variant="danger"
                      busy={busy === `${r.id}:rm`}
                      onClick={async () => {
                        const yes = await confirm({
                          title: t("admin.plugins.navigatie.remove"),
                          message: t("admin.plugins.navigatie.confirmRemove", { name: r.name }),
                          confirm: t(r.status === "bezig" ? "admin.plugins.navigatie.cancel" : "admin.plugins.navigatie.remove"),
                        });
                        if (yes) await act(`${r.id}:rm`, () => removeRegion(r.id));
                      }}
                    >
                      {t(r.status === "bezig" ? "admin.plugins.navigatie.cancel" : "admin.plugins.navigatie.remove")}
                    </Button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="muted nav-small">{t("admin.plugins.navigatie.estimates")}</p>
      <h4>{t("admin.plugins.navigatie.routeserver")}</h4>
      <p>
        {rs.ok ? t("admin.plugins.navigatie.rsOk", { version: rs.version ?? "?" }) : t("admin.plugins.navigatie.rsDown", { error: rs.error ?? "" })}
      </p>
      {data.routedata.length > 0 ? (
        <>
          <p className="muted nav-small">{t("admin.plugins.navigatie.routedata")}</p>
          <ul className="nav-small">
            {data.routedata.map((u) => (
              <li key={u}>
                <code>{u}</code>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="muted nav-small">{t("admin.plugins.navigatie.noRoutedata")}</p>
      )}
    </div>
  );
}
