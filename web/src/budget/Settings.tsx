// Budget, tabbladen Regels en Instellingen. Regels: als begunstigde/mededeling/bedrag … dan
// categorie/begunstigde/mededeling … (bij toevoegen en overnemen; de laatste die past wint).
// Instellingen: naam en munt, wie meewerkt, begunstigden (hernoemen, samenvoegen, vaste
// categorie), exporteren als CSV en verwijderen.

import { type FormEvent, type JSX, useCallback, useEffect, useState } from "react";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import type { BookData } from "./BudgetPage";
import { NewBookDialog } from "./NewBook";
import { type ActField, bookUrl, categoryName, categoryOptions, type CondField, type CondOp, download, get, type Group, type Rule, send } from "./api";

const FIELDS: readonly CondField[] = ["payee", "notes", "amount"];
const OPS: readonly CondOp[] = ["is", "contains", "starts", "gt", "lt"];
const ACTS: readonly ActField[] = ["category", "payee", "notes"];

function CategorySelect({ groups, value, onChange, label }: { groups: readonly Group[]; value: string; onChange(v: string): void; label: string }): JSX.Element {
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{t("budget.tx.noCategory")}</option>
      {categoryOptions(groups).map((g) => (
        <optgroup key={g.group} label={g.group}>
          {g.items.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </optgroup>
      ))}
    </select>
  );
}

// --- regels ---------------------------------------------------------------------------------

export function Rules({ data }: { data: BookData }): JSX.Element {
  const { book, groups } = data;
  const [items, setItems] = useState<Rule[] | null>(null);
  const [editing, setEditing] = useState<Rule | "new" | null>(null);

  const load = useCallback(() => {
    get<{ items: Rule[] }>(bookUrl(book.id, "/rules")).then(
      (r) => setItems(r.items),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, [book.id]);
  useEffect(load, [load]);

  async function apply() {
    await send<{ changed: number }>("POST", bookUrl(book.id, "/rules/apply")).then(
      (r) => {
        toast(t("budget.rules.applied", { n: r.changed }));
        data.reload();
      },
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }

  async function remove(r: Rule) {
    const ok = await confirm({ title: t("budget.rules.remove"), message: describe(r, groups), confirm: t("budget.rules.remove"), danger: true });
    if (ok) await send("DELETE", bookUrl(book.id, `/rules/${r.id}`)).then(load, (e) => toast(errorText(e), { kind: "error" }));
  }

  if (!items) return <Spinner />;
  return (
    <section className="budget-rules">
      <div className="budget-toolbar">
        <Button variant="primary" onClick={() => setEditing("new")}>
          {t("budget.rules.add")}
        </Button>
        <Button onClick={() => void apply()} disabled={items.length === 0}>
          {t("budget.rules.apply")}
        </Button>
      </div>
      <p className="muted">{t("budget.rules.help")}</p>
      {items.length === 0 ? (
        <p className="muted">{t("budget.rules.none")}</p>
      ) : (
        <ul className="budget-list">
          {items.map((r) => (
            <li key={r.id}>
              <button type="button" className="budget-link budget-grow" onClick={() => setEditing(r)}>
                {describe(r, groups)}
              </button>
              <Button variant="ghost" onClick={() => void remove(r)}>
                {t("budget.rules.remove")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {editing && (
        <RuleDialog
          data={data}
          rule={editing === "new" ? null : editing}
          onClose={(done) => {
            setEditing(null);
            if (done) load();
          }}
        />
      )}
    </section>
  );
}

/** "Als begunstigde bevat "delhaize" dan categorie wordt Boodschappen". */
function describe(r: Rule, groups: readonly Group[]): string {
  const when = r.conditions.map((c) => `${t(`budget.rules.field.${c.field}`)} ${t(`budget.rules.op.${c.op}`)} "${c.value}"`).join(` ${t("budget.rules.and")} `);
  const then = r.actions
    .map((a) => `${t(`budget.rules.set.${a.field}`)} ${a.field === "category" ? categoryName(groups, a.value) || "?" : `"${a.value}"`}`)
    .join(", ");
  return `${t("budget.rules.when")} ${when} → ${then}`;
}

interface CondLine {
  field: CondField;
  op: CondOp;
  value: string;
}

interface ActLine {
  field: ActField;
  value: string;
}

function RuleDialog({ data, rule, onClose }: { data: BookData; rule: Rule | null; onClose(done: boolean): void }): JSX.Element {
  const [conds, setConds] = useState<CondLine[]>(rule ? rule.conditions.map((c) => ({ field: c.field, op: c.op, value: String(c.value) })) : [{ field: "payee", op: "contains", value: "" }]);
  const [acts, setActs] = useState<ActLine[]>(rule ? rule.actions.map((a) => ({ ...a })) : [{ field: "category", value: "" }]);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const body = {
      conditions: conds.map((c) => ({ field: c.field, op: c.op, value: c.field === "amount" ? Number(c.value) : c.value.trim() })),
      actions: acts.filter((a) => a.value).map((a) => ({ field: a.field, value: a.value })),
    };
    try {
      if (rule) await send("PATCH", bookUrl(data.book.id, `/rules/${rule.id}`), body);
      else await send("POST", bookUrl(data.book.id, "/rules"), body);
      onClose(true);
    } catch (err) {
      setError(errorText(err));
    }
  }

  return (
    <Dialog title={rule ? t("budget.rules.edit") : t("budget.rules.add")} onClose={() => onClose(false)} size="l">
      <form className="budget-form" onSubmit={(e) => void submit(e)}>
        <h3>{t("budget.rules.when")}</h3>
        {conds.map((c, i) => (
          <div key={i} className="budget-row">
            <select
              aria-label={t("budget.rules.when")}
              value={c.field}
              onChange={(e) => setConds((l) => l.map((x, j) => (j === i ? { ...x, field: e.target.value as CondField, op: e.target.value === "amount" ? "is" : x.op } : x)))}
            >
              {FIELDS.map((f) => (
                <option key={f} value={f}>
                  {t(`budget.rules.field.${f}`)}
                </option>
              ))}
            </select>
            <select aria-label={t("budget.rules.value")} value={c.op} onChange={(e) => setConds((l) => l.map((x, j) => (j === i ? { ...x, op: e.target.value as CondOp } : x)))}>
              {OPS.filter((o) => (c.field === "amount" ? ["is", "gt", "lt"].includes(o) : ["is", "contains", "starts"].includes(o))).map((o) => (
                <option key={o} value={o}>
                  {t(`budget.rules.op.${o}`)}
                </option>
              ))}
            </select>
            <input
              aria-label={t("budget.rules.value")}
              value={c.value}
              inputMode={c.field === "amount" ? "numeric" : undefined}
              onChange={(e) => setConds((l) => l.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))}
              required
            />
            {conds.length > 1 && (
              <Button variant="ghost" onClick={() => setConds((l) => l.filter((_, j) => j !== i))}>
                ✕
              </Button>
            )}
          </div>
        ))}
        <div className="budget-row">
          <Button onClick={() => setConds((l) => [...l, { field: "payee", op: "contains", value: "" }])}>{t("budget.rules.addCondition")}</Button>
        </div>
        <h3>{t("budget.rules.then")}</h3>
        {acts.map((a, i) => (
          <div key={i} className="budget-row">
            <select aria-label={t("budget.rules.then")} value={a.field} onChange={(e) => setActs((l) => l.map((x, j) => (j === i ? { field: e.target.value as ActField, value: "" } : x)))}>
              {ACTS.map((f) => (
                <option key={f} value={f}>
                  {t(`budget.rules.set.${f}`)}
                </option>
              ))}
            </select>
            {a.field === "category" ? (
              <CategorySelect groups={data.groups} label={t("budget.rules.value")} value={a.value} onChange={(v) => setActs((l) => l.map((x, j) => (j === i ? { ...x, value: v } : x)))} />
            ) : (
              <input aria-label={t("budget.rules.value")} value={a.value} onChange={(e) => setActs((l) => l.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))} />
            )}
            {acts.length > 1 && (
              <Button variant="ghost" onClick={() => setActs((l) => l.filter((_, j) => j !== i))}>
                ✕
              </Button>
            )}
          </div>
        ))}
        <div className="budget-row">
          <Button onClick={() => setActs((l) => [...l, { field: "notes", value: "" }])}>{t("budget.rules.addAction")}</Button>
        </div>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="budget-row">
          <Button type="submit" variant="primary">
            {t("budget.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

// --- instellingen ---------------------------------------------------------------------------

export function Settings({
  data,
  onBookChanged,
  onBookAdded,
  onBookRemoved,
}: {
  data: BookData;
  onBookChanged(): void;
  onBookAdded(id: string): void;
  onBookRemoved(): void;
}): JSX.Element {
  const { book, groups, payees } = data;
  const [name, setName] = useState(book.name);
  const [currency, setCurrency] = useState(book.currency);
  const [emails, setEmails] = useState(book.members.map((m) => m.email).join("\n"));
  const [actual, setActual] = useState(false);

  async function save(e: FormEvent) {
    e.preventDefault();
    await send("PATCH", bookUrl(book.id), { name: name.trim(), currency }).then(
      () => {
        toast(t("budget.settings.saved"));
        onBookChanged();
      },
      (err) => toast(errorText(err), { kind: "error" }),
    );
  }

  async function saveMembers(e: FormEvent) {
    e.preventDefault();
    const list = emails
      .split(/[\s,;]+/)
      .map((x) => x.trim())
      .filter(Boolean);
    await send("PUT", bookUrl(book.id, "/members"), { emails: list }).then(
      () => {
        toast(t("budget.settings.saved"));
        onBookChanged();
      },
      (err) => toast(errorText(err), { kind: "error" }),
    );
  }

  async function remove() {
    const ok = await confirm({
      title: t("budget.settings.remove"),
      message: t("budget.settings.removeText", { name: book.name }),
      confirm: t("budget.settings.remove"),
      danger: true,
      typeToConfirm: book.name,
    });
    if (ok) await send("DELETE", bookUrl(book.id)).then(onBookRemoved, (err) => toast(errorText(err), { kind: "error" }));
  }

  async function payeeChange(id: string, body: Record<string, unknown>) {
    await send("PATCH", bookUrl(book.id, `/payees/${id}`), body).then(data.reload, (err) => toast(errorText(err), { kind: "error" }));
  }

  async function merge(id: string, into: string) {
    const from = payees.find((p) => p.id === id);
    const to = payees.find((p) => p.id === into);
    if (!from || !to) return;
    const ok = await confirm({
      title: t("budget.settings.payeeMerge"),
      message: t("budget.settings.payeeMergeConfirm", { name: from.name, into: to.name }),
      confirm: t("budget.settings.payeeMerge"),
    });
    if (ok) await payeeChange(id, { merge_into: into });
  }

  return (
    <section className="budget-settings">
      <form className="budget-form budget-card" onSubmit={(e) => void save(e)}>
        <h3>{t("budget.settings.book")}</h3>
        <div className="budget-row">
          <Field label={t("budget.books.name")}>{(p) => <input {...p} value={name} onChange={(e) => setName(e.target.value)} required maxLength={200} />}</Field>
          <Field label={t("budget.books.currency")}>
            {(p) => <input {...p} value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase().slice(0, 3))} pattern="[A-Z]{3}" required className="budget-narrow" />}
          </Field>
        </div>
        <div className="budget-row">
          <Button type="submit" variant="primary">
            {t("budget.settings.save")}
          </Button>
        </div>
      </form>

      <form className="budget-form budget-card" onSubmit={(e) => void saveMembers(e)}>
        <h3>{t("budget.settings.members")}</h3>
        {book.owner ? (
          <>
            <Field label={t("budget.settings.members")} hint={t("budget.settings.membersHelp")}>
              {(p) => <textarea {...p} rows={3} value={emails} onChange={(e) => setEmails(e.target.value)} />}
            </Field>
            <div className="budget-row">
              <Button type="submit">{t("budget.settings.save")}</Button>
            </div>
          </>
        ) : (
          <p className="muted">
            {t("budget.settings.ownerOnly")} {book.members.map((m) => m.name || m.email).join(", ")}
          </p>
        )}
      </form>

      <div className="budget-card">
        <h3>{t("budget.settings.payees")}</h3>
        {payees.length === 0 ? (
          <p className="muted">{t("budget.settings.payeesNone")}</p>
        ) : (
          <div className="budget-table-wrap">
            <table className="budget-table">
              <thead>
                <tr>
                  <th scope="col">{t("budget.settings.payeeRename")}</th>
                  <th scope="col">{t("budget.settings.payeeCategory")}</th>
                  <th scope="col" className="num">
                    #
                  </th>
                  <th scope="col">{t("budget.settings.payeeMerge")}</th>
                </tr>
              </thead>
              <tbody>
                {payees.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <input
                        aria-label={t("budget.settings.payeeRename")}
                        defaultValue={p.name}
                        maxLength={300}
                        onBlur={(e) => {
                          const v = e.target.value.trim();
                          if (v && v !== p.name) void payeeChange(p.id, { name: v });
                        }}
                      />
                    </td>
                    <td>
                      <CategorySelect
                        groups={groups}
                        label={t("budget.settings.payeeCategory")}
                        value={p.category_id ?? ""}
                        onChange={(v) => void payeeChange(p.id, { category_id: v || null })}
                      />
                    </td>
                    <td className="num">{p.count}</td>
                    <td>
                      <select aria-label={t("budget.settings.payeeMerge")} value="" onChange={(e) => e.target.value && void merge(p.id, e.target.value)}>
                        <option value="">…</option>
                        {payees
                          .filter((x) => x.id !== p.id)
                          .map((x) => (
                            <option key={x.id} value={x.id}>
                              {x.name}
                            </option>
                          ))}
                      </select>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="budget-card">
        <h3>{t("budget.settings.export")}</h3>
        <div className="budget-row">
          <Button icon="download" onClick={() => void download(bookUrl(book.id, "/export.csv"), `${book.name || "budget"}.csv`).catch((e) => toast(errorText(e), { kind: "error" }))}>
            {t("budget.settings.exportCsv")}
          </Button>
          <Button icon="upload" onClick={() => setActual(true)}>
            {t("budget.settings.fromActual")}
          </Button>
        </div>
      </div>

      {book.owner && (
        <div className="budget-card budget-danger">
          <Button variant="danger" onClick={() => void remove()}>
            {t("budget.settings.remove")}
          </Button>
        </div>
      )}
      {actual && (
        <NewBookDialog
          first={false}
          onClose={(made) => {
            setActual(false);
            if (made) onBookAdded(made);
          }}
        />
      )}
    </section>
  );
}
