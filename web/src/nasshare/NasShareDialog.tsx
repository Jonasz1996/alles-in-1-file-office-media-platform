// Delen via NAS (plugin nas-shares, docs/nas-protocollen.md "Shares"): een map als eigen SMB- en
// NFS-share, met het verbindingspad om te kopiëren. Vanuit Bestanden (rechtsklik op een map),
// een bibliotheek in Media en Games. Een eigen chunk met een eigen woordenboek (nasshare).
import { type FormEvent, type JSX, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api } from "../api";
import { errorText, loadAreas, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";

const API = "/api/v1/nas/shares";

export interface NasShare {
  id: string;
  name: string;
  node_id: string;
  folder: string;
  owner: string;
  mine: boolean;
  paths: Record<string, string>;
  rights: Record<string, string>;
  expires_at?: string | null;
  read_only?: boolean;
  allowed_ips?: string;
  expired?: boolean;
}

/** ISO → waarde voor <input type="datetime-local"> in de lokale tijd. */
function toLocalInput(iso: string): string {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** Geavanceerd (13-12): vervaldatum, alleen lezen, toegelaten IP-adressen. */
function Advanced({ share, onSaved }: { share: NasShare; onSaved(s: NasShare): void }): JSX.Element {
  const [expires, setExpires] = useState(share.expires_at ? toLocalInput(share.expires_at) : "");
  const [readOnly, setReadOnly] = useState(!!share.read_only);
  const [ips, setIps] = useState(share.allowed_ips ?? "");
  const [busy, setBusy] = useState(false);

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      onSaved(
        await api.request<NasShare>("PATCH", `${API}/${encodeURIComponent(share.id)}`, {
          expires_at: expires ? new Date(expires).toISOString() : null,
          read_only: readOnly,
          allowed_ips: ips,
        }),
      );
      toast(t("nasshare.saved"), { kind: "ok" });
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <details>
      <summary>{t("nasshare.advanced")}</summary>
      <form className="stack" onSubmit={(e) => void save(e)}>
        <Field label={t("nasshare.expires")} hint={t("nasshare.expiresHint")}>
          {(c) => <input {...c} type="datetime-local" value={expires} onChange={(e) => setExpires(e.target.value)} />}
        </Field>
        <label>
          <input type="checkbox" checked={readOnly} onChange={(e) => setReadOnly(e.target.checked)} /> {t("nasshare.readOnly")}
        </label>
        <Field label={t("nasshare.ips")} hint={t("nasshare.ipsHint")}>
          {(c) => <textarea {...c} rows={2} value={ips} placeholder="192.168.1.0/24" onChange={(e) => setIps(e.target.value)} />}
        </Field>
        <p className="muted">{t("nasshare.downloadsHint")}</p>
        <div className="dialog-actions">
          <Button type="submit" busy={busy}>
            {t("nasshare.save")}
          </Button>
        </div>
      </form>
    </details>
  );
}

/** Hetzelfde voorstel als de server (shares.slug): "Mijn films" → "Mijn-films". */
export function suggestName(folder: string): string {
  const out = folder
    .trim()
    .replace(/[^A-Za-z0-9_.-]+/g, "-")
    .replace(/^[-.]+|[-.]+$/g, "");
  return (out || "share").slice(0, 63);
}

/** De protocollen in een vaste volgorde, met het recht van de vrager erbij. */
export function rows(share: Pick<NasShare, "paths" | "rights">): { proto: string; path: string; right: string }[] {
  return ["smb", "nfs", "sftp", "ftp"]
    .filter((p) => share.paths[p])
    .map((p) => ({ proto: p, path: share.paths[p], right: share.rights[p] ?? "off" }));
}

function ShareView({ share, onRemoved, onSaved }: { share: NasShare; onRemoved(): void; onSaved(s: NasShare): void }): JSX.Element {
  const [busy, setBusy] = useState(false);
  const list = rows(share);
  const noRights = list.every((r) => r.right === "off");

  async function remove() {
    setBusy(true);
    try {
      await api.request<void>("DELETE", `${API}/${encodeURIComponent(share.id)}`);
      toast(t("nasshare.removed", { name: share.name }), { kind: "ok" });
      onRemoved();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
      setBusy(false);
    }
  }

  function copy(text: string) {
    navigator.clipboard.writeText(text).then(
      () => toast(t("nasshare.copied"), { kind: "ok" }),
      () => toast(t("nasshare.copyFailed"), { kind: "error" }),
    );
  }

  return (
    <div className="stack">
      <p>{t("nasshare.isShare", { name: share.name, folder: share.folder })}</p>
      {share.expired && (
        <p className="field-error" role="alert">
          {t("nasshare.expired")}
        </p>
      )}
      {list.length === 0 ? (
        <p className="muted">{t("nasshare.noProtocols")}</p>
      ) : (
        <ul className="stack">
          {list.map((r) => (
            <li key={r.proto}>
              <strong>{t(`nasshare.protocols.${r.proto}` as "nasshare.protocols.smb")}</strong>
              {r.right === "off" ? ` (${t("nasshare.noRight")})` : ""}
              <br />
              <code>{r.path}</code>{" "}
              <Button onClick={() => copy(r.path)}>{t("nasshare.copy")}</Button>
            </li>
          ))}
        </ul>
      )}
      {noRights && list.length > 0 && <p className="muted">{t("nasshare.askAdmin")}</p>}
      <p className="muted">{t("nasshare.login")}</p>
      {share.mine && <Advanced share={share} onSaved={onSaved} />}
      {share.mine && (
        <div className="dialog-actions">
          <Button busy={busy} onClick={() => void remove()}>
            {t("nasshare.remove")}
          </Button>
        </div>
      )}
    </div>
  );
}

function NasShareDialog({ node, onClose }: { node: { id: string; name: string }; onClose(): void }): JSX.Element {
  const [share, setShare] = useState<NasShare | null | undefined>(undefined);
  const [name, setName] = useState(() => suggestName(node.name));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    api.request<NasShare | null>("GET", `${API}/for/${encodeURIComponent(node.id)}`).then(
      (s) => live && setShare(s),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [node.id]);

  async function create(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setShare(await api.request<NasShare>("POST", API, { node_id: node.id, name: name.trim() || undefined }));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("nasshare.title", { name: node.name })} size="s" onClose={onClose}>
      {share === undefined && !error && <Spinner />}
      {share && <ShareView share={share} onRemoved={onClose} onSaved={setShare} />}
      {share === null && (
        <form className="stack" onSubmit={(e) => void create(e)}>
          <p>{t("nasshare.intro")}</p>
          <Field label={t("nasshare.name")} hint={t("nasshare.nameHint")}>
            {(c) => (
              <input
                {...c}
                value={name}
                maxLength={63}
                pattern="[A-Za-z0-9][A-Za-z0-9_.\-]*"
                autoComplete="off"
                onChange={(e) => setName(e.target.value)}
              />
            )}
          </Field>
          <div className="dialog-actions">
            <Button onClick={onClose}>{t("common.cancel")}</Button>
            <Button type="submit" variant="primary" busy={busy}>
              {t("nasshare.create")}
            </Button>
          </div>
        </form>
      )}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
    </Dialog>
  );
}

/** Opent Delen via NAS voor deze map (laadt eerst de teksten). */
export async function openNasShare(node: { id: string; name: string }): Promise<void> {
  await loadAreas(["nasshare"]);
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    queueMicrotask(() => {
      root.unmount();
      host.remove();
    });
  };
  root.render(<NasShareDialog node={node} onClose={close} />);
}
