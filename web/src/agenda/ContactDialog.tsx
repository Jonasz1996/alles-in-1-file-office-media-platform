// Een contact maken, wijzigen of verwijderen op /agenda (BACKLOG punt 18). De server schrijft een
// vCard in hetzelfde adresboek; foto, adres en de rest die een app zette, blijven staan.

import { type FormEvent, type JSX, useEffect, useState } from "react";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { type ContactDetail, createContact, type DavCollection, deleteContact, getContact, linesOf, updateContact } from "./api";

interface Form {
  addressbook_id: string;
  name: string;
  emails: string;
  phones: string;
  org: string;
}

export function ContactDialog({
  contactId,
  books,
  onClose,
  onSaved,
}: {
  contactId: string | null;
  books: DavCollection[];
  onClose: () => void;
  onSaved: () => void;
}): JSX.Element {
  const [detail, setDetail] = useState<ContactDetail | null>(null);
  const [form, setForm] = useState<Form | null>(
    contactId ? null : { addressbook_id: books[0]?.id ?? "", name: "", emails: "", phones: "", org: "" },
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!contactId) return;
    let live = true;
    getContact(contactId).then(
      (c) => {
        if (!live) return;
        setDetail(c);
        setForm({ addressbook_id: c.addressbook_id, name: c.name, emails: c.emails.join("\n"), phones: c.phones.join("\n"), org: c.org ?? "" });
      },
      (e: unknown) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [contactId]);

  const set = (patch: Partial<Form>) => setForm((f) => (f ? { ...f, ...patch } : f));

  async function save(ev?: FormEvent) {
    ev?.preventDefault();
    if (!form) return;
    if (!form.name.trim()) {
      setError(t("agenda.contactEdit.nameNeeded"));
      return;
    }
    const body = { addressbook_id: form.addressbook_id, name: form.name.trim(), emails: linesOf(form.emails), phones: linesOf(form.phones), org: form.org.trim() };
    setBusy(true);
    setError(null);
    try {
      if (detail) await updateContact(detail.id, body, detail.etag);
      else await createContact(body);
      onSaved();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!detail) return;
    const ok = await confirm({ title: t("agenda.contactEdit.deleteTitle"), message: detail.name, confirm: t("agenda.edit.delete"), danger: true });
    if (!ok) return;
    setBusy(true);
    try {
      await deleteContact(detail.id, detail.etag);
      onSaved();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  return (
    <Dialog
      title={contactId ? t("agenda.contactEdit.titleEdit") : t("agenda.contactEdit.titleNew")}
      onClose={onClose}
      actions={
        <>
          {detail && (
            <Button variant="danger" onClick={() => void remove()} disabled={busy}>
              {t("agenda.edit.delete")}
            </Button>
          )}
          <Button onClick={onClose}>{t("agenda.edit.cancel")}</Button>
          <Button variant="primary" busy={busy} disabled={!form} onClick={() => void save()}>
            {t("agenda.edit.save")}
          </Button>
        </>
      }
    >
      {!form && !error && <Spinner />}
      {form && (
        <form className="stack agenda-form" onSubmit={(e) => void save(e)}>
          <fieldset disabled={busy}>
            <Field label={t("agenda.contactEdit.name")}>
              {(c) => <input {...c} data-autofocus="" value={form.name} maxLength={200} onChange={(e) => set({ name: e.target.value })} />}
            </Field>
            {books.length > 1 && !detail && (
              <Field label={t("agenda.contactEdit.book")}>
                {(c) => (
                  <select {...c} value={form.addressbook_id} onChange={(e) => set({ addressbook_id: e.target.value })}>
                    {books.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.name}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
            )}
            <Field label={t("agenda.contacts.email")} hint={t("agenda.contactEdit.onePerLine")}>
              {(c) => <textarea {...c} rows={2} value={form.emails} onChange={(e) => set({ emails: e.target.value })} />}
            </Field>
            <Field label={t("agenda.contacts.phone")} hint={t("agenda.contactEdit.onePerLine")}>
              {(c) => <textarea {...c} rows={2} value={form.phones} onChange={(e) => set({ phones: e.target.value })} />}
            </Field>
            <Field label={t("agenda.contactEdit.org")}>
              {(c) => <input {...c} value={form.org} maxLength={200} onChange={(e) => set({ org: e.target.value })} />}
            </Field>
          </fieldset>
          <button type="submit" hidden />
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
