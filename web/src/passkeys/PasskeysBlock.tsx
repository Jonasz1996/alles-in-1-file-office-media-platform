// De passkeys op /account (BACKLOG punt 8): de lijst, toevoegen en weghalen. Account.tsx laadt dit
// lazy, met het gebied passkeys.

import { type FormEvent, type JSX, useCallback, useEffect, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";
import { add, list, type Passkey, remove, supported } from "./webauthn";

export default function PasskeysBlock(): JSX.Element {
  const [rows, setRows] = useState<Passkey[] | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const can = supported();

  const load = useCallback(async () => {
    try {
      setRows(await list());
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function make(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const made = await add(name.trim());
      if (made) {
        toast(t("passkeys.added", { name: made.name }), { kind: "ok" });
        setName("");
        await load();
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function drop(p: Passkey) {
    const yes = await confirm({
      title: t("passkeys.removeTitle", { name: p.name }),
      message: t("passkeys.removeText"),
      confirm: t("passkeys.remove"),
      danger: true,
    });
    if (!yes) return;
    try {
      await remove(p.id);
      toast(t("passkeys.removed", { name: p.name }), { kind: "ok" });
      await load();
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <section aria-labelledby="account-passkeys">
      <h2 id="account-passkeys">{t("passkeys.title")}</h2>
      <p className="muted">{t("passkeys.help")}</p>
      {error && <p role="alert">{error}</p>}
      {rows && rows.length === 0 && <p className="muted">{t("passkeys.none")}</p>}
      {rows && rows.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("passkeys.name")}</th>
                <th>{t("passkeys.created")}</th>
                <th>{t("passkeys.lastUsed")}</th>
                <th>
                  <span className="sr-only">{t("passkeys.remove")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.id}>
                  <td>{p.name}</td>
                  <td>{fmt.date(p.created_at)}</td>
                  <td>{p.last_used_at ? fmt.dateTime(p.last_used_at) : t("passkeys.never")}</td>
                  <td className="actions">
                    <Button aria-label={t("passkeys.removeLabel", { name: p.name })} onClick={() => void drop(p)}>
                      {t("passkeys.remove")}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {can ? (
        <form className="toolbar" onSubmit={(e) => void make(e)}>
          <Field label={t("passkeys.name")}>
            {(c) => <input {...c} value={name} maxLength={100} onChange={(e) => setName(e.target.value)} />}
          </Field>
          <Button type="submit" busy={busy}>
            {t("passkeys.add")}
          </Button>
        </form>
      ) : (
        <p className="muted">{t("passkeys.unsupported")}</p>
      )}
    </section>
  );
}
