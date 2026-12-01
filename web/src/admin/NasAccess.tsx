// Beheer → Plugins → NAS-toegang (docs/nas-protocollen.md): per gebruiker en per protocol geen
// toegang, lezen, of lezen en schrijven. De API staat in api/app/routers/nas_access.py. Een eigen
// chunk: laadt alleen als je de kaart van NAS-toegang openklapt.
import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { toast } from "../ui/toast";

const URL = "/api/v1/admin/nas-access";

export type NasLevel = "off" | "read" | "write";

export interface NasAccessData {
  protocols: { id: string; plugin: string; on: boolean; port: number | null; fingerprint: string | null }[];
  users: { id: string; email: string; name: string; levels: Record<string, NasLevel> }[];
}

const LEVELS: readonly NasLevel[] = ["off", "read", "write"];

/** Hoe je verbindt, bv. "sftp://media.example:2222"; bij NFS het mount-commando (geen portmapper). */
export function connectUrl(protocol: string, host: string, port: number | null): string {
  if (protocol === "nfs") {
    const p = port ?? 2049;
    return `mount -t nfs -o vers=3,proto=tcp,port=${p},mountport=${p},mountproto=tcp,nolock ${host}:/ /mnt/platform`;
  }
  if (protocol === "smb") return port && port !== 445 ? `smb://${host}:${port}/platform` : `\\\\${host}\\platform`;
  return port ? `${protocol}://${host}:${port}` : `${protocol}://${host}`;
}

export default function NasAccess(): JSX.Element {
  const [data, setData] = useState<NasAccessData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    api
      .request<NasAccessData>("GET", URL)
      .then(setData)
      .catch((e: unknown) => setError(errorText(e)));
  }, []);

  async function change(userId: string, protocol: string, level: NasLevel) {
    setBusy(`${userId}:${protocol}`);
    try {
      setData(await api.request<NasAccessData>("PUT", `${URL}/${userId}`, { protocol, level }));
      toast(t("admin.nasAccess.saved"), { kind: "ok" });
      setError(null);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  if (error && !data) {
    return (
      <p role="alert" className="error">
        {error}
      </p>
    );
  }
  if (!data) return <p>{t("common.loading")}</p>;
  return (
    <div className="nas-access">
      <p className="muted">{t("admin.nasAccess.intro")}</p>
      <ul>
        {data.protocols.map((p) => (
          <li key={p.id}>
            <strong>{p.id.toUpperCase()}</strong>: {p.on ? t("admin.nasAccess.on") : t("admin.nasAccess.off")}
            {p.on && (
              <>
                {" · "}
                <code>{connectUrl(p.id, location.hostname, p.port)}</code>
              </>
            )}
            {p.fingerprint && (
              <>
                {" · "}
                {t("admin.nasAccess.fingerprint")} <code>{p.fingerprint}</code>
              </>
            )}
          </li>
        ))}
      </ul>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <table className="nas-table">
        <thead>
          <tr>
            <th scope="col">{t("admin.nasAccess.user")}</th>
            {data.protocols.map((p) => (
              <th scope="col" key={p.id}>
                {p.id.toUpperCase()}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.users.map((u) => (
            <tr key={u.id}>
              <th scope="row">
                {u.name} <span className="muted">{u.email}</span>
              </th>
              {data.protocols.map((p) => (
                <td key={p.id}>
                  <select
                    aria-label={t("admin.nasAccess.levelFor", { user: u.name, protocol: p.id.toUpperCase() })}
                    value={u.levels[p.id] ?? "off"}
                    disabled={busy === `${u.id}:${p.id}`}
                    onChange={(e) => void change(u.id, p.id, e.target.value as NasLevel)}
                  >
                    {LEVELS.map((l) => (
                      <option key={l} value={l}>
                        {t(`admin.nasAccess.level.${l}`)}
                      </option>
                    ))}
                  </select>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
