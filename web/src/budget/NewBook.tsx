// Budget: een nieuw budget maken, leeg (met de standaardcategorieën) of overgenomen uit de zip
// die Actual Budget exporteert (Instellingen → Exporteren).

import { type FormEvent, type JSX, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";
import { B, type Book, send } from "./api";

/** Een nieuw budget: leeg (met de standaardcategorieën) of overgenomen uit een zip van Actual. */
export function NewBookDialog({ first, onClose }: { first: boolean; onClose(made: string | null): void }): JSX.Element {
  const [name, setName] = useState(first ? t("budget.books.defaultName") : "");
  const [currency, setCurrency] = useState("EUR");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);

  async function create(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const b = await send<Book>("POST", `${B}/books`, { name: name.trim() || t("budget.books.defaultName"), currency });
      onClose(b.id);
    } catch (err) {
      toast(errorText(err), { kind: "error" });
      setBusy(false);
    }
  }

  async function fromActual() {
    if (!file) return;
    setBusy(true);
    try {
      const r = await api.putBlob<{ book: Book; stats: Record<string, number> }>(
        `${B}/import/actual?${new URLSearchParams({ name: name.trim() })}`,
        file,
      );
      toast(
        t("budget.books.actualDone", {
          accounts: r.stats.accounts ?? 0,
          transactions: r.stats.transactions ?? 0,
          categories: r.stats.categories ?? 0,
        }),
      );
      onClose(r.book.id);
    } catch (err) {
      toast(errorText(err), { kind: "error" });
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("budget.books.add")} onClose={() => onClose(null)}>
      <form className="budget-form" onSubmit={(e) => void create(e)}>
        <Field label={t("budget.books.name")}>{(p) => <input {...p} value={name} onChange={(e) => setName(e.target.value)} data-autofocus maxLength={200} />}</Field>
        <Field label={t("budget.books.currency")}>
          {(p) => <input {...p} value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase().slice(0, 3))} pattern="[A-Z]{3}" required />}
        </Field>
        <div className="budget-row">
          <Button type="submit" variant="primary" busy={busy}>
            {t("budget.books.create")}
          </Button>
        </div>
        <h3>{t("budget.books.fromActual")}</h3>
        <Field label={t("budget.books.actualFile")} hint={t("budget.books.actualHelp")}>
          {(p) => <input {...p} type="file" accept=".zip,application/zip" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}
        </Field>
        <div className="budget-row">
          <Button disabled={!file} busy={busy} onClick={() => void fromActual()}>
            {t("budget.books.fromActual")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
