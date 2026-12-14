// Budget, tabblad Vaste transacties: huur, loon, abonnementen. Elke vaste transactie komt in de
// maand als "gepland"; met "vanzelf" boekt de server haar op de dag zelf (taak elke 15 minuten),
// anders met Nu boeken. Overslaan schuift één keer op. De vaste kosten uit Thuis (plugin
// thuis-kosten) kun je in één keer overnemen.

import { type FormEvent, type JSX, useCallback, useEffect, useState } from "react";
import { errorText, t } from "../i18n";
import { usePlugins } from "../plugins";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import type { BookData } from "./BudgetPage";
import { amountInput, bookUrl, categoryName, categoryOptions, dayLabel, get, money, type Planned, parseAmount, type Schedule, send, today, type Unit } from "./api";

const UNITS: readonly Unit[] = ["day", "week", "month", "year"];

export function Schedules({ data }: { data: BookData }): JSX.Element {
  const { book, accounts, groups } = data;
  const cur = book.currency;
  const plugins = usePlugins();
  const [items, setItems] = useState<Schedule[] | null>(null);
  const [upcoming, setUpcoming] = useState<Planned[]>([]);
  const [editing, setEditing] = useState<Schedule | "new" | null>(null);
  const [fromThuis, setFromThuis] = useState(false);

  const load = useCallback(() => {
    get<{ items: Schedule[]; upcoming: Planned[] }>(bookUrl(book.id, "/schedules")).then(
      (r) => {
        setItems(r.items);
        setUpcoming(r.upcoming);
      },
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, [book.id]);
  useEffect(load, [load]);

  async function act(s: Schedule, what: "post" | "skip") {
    try {
      const r = await send<Schedule>("POST", bookUrl(book.id, `/schedules/${s.id}/${what}`));
      toast(what === "post" ? t("budget.schedules.posted") : t("budget.schedules.skipped", { date: dayLabel(r.next_date) }));
      load();
      if (what === "post") data.reload();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function remove(s: Schedule) {
    const ok = await confirm({ title: t("budget.schedules.remove"), message: t("budget.schedules.removeText", { name: s.name }), confirm: t("budget.schedules.remove"), danger: true });
    if (ok) await send("DELETE", bookUrl(book.id, `/schedules/${s.id}`)).then(load, (e) => toast(errorText(e), { kind: "error" }));
  }

  if (!items) return <Spinner />;
  const names = new Map(accounts.map((a) => [a.id, a.name]));
  return (
    <section className="budget-schedules">
      <div className="budget-toolbar">
        <Button variant="primary" onClick={() => setEditing("new")} disabled={accounts.length === 0}>
          {t("budget.schedules.add")}
        </Button>
        {plugins?.has("thuis-kosten") && (
          <Button onClick={() => setFromThuis(true)} disabled={accounts.length === 0}>
            {t("budget.schedules.fromThuis")}
          </Button>
        )}
      </div>
      {upcoming.length > 0 && (
        <>
          <h3>{t("budget.schedules.upcoming")}</h3>
          <ul className="budget-list">
            {upcoming.map((p) => (
              <li key={`${p.schedule_id}-${p.date}`}>
                <span>{dayLabel(p.date)}</span>
                <span className="budget-grow">{p.name}</span>
                <span className="num">{money(p.amount, cur)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {items.length === 0 ? (
        <p className="muted">{t("budget.schedules.none")}</p>
      ) : (
        <div className="budget-table-wrap">
          <table className="budget-table">
            <thead>
              <tr>
                <th scope="col">{t("budget.schedules.name")}</th>
                <th scope="col">{t("budget.schedules.next")}</th>
                <th scope="col">{t("budget.schedules.every")}</th>
                <th scope="col">{t("budget.schedules.account")}</th>
                <th scope="col">{t("budget.schedules.category")}</th>
                <th scope="col" className="num">
                  {t("budget.schedules.amount")}
                </th>
                <th scope="col" />
              </tr>
            </thead>
            <tbody>
              {items.map((s) => (
                <tr key={s.id} className={s.active ? undefined : "hidden-row"}>
                  <th scope="row">
                    <button type="button" className="budget-link" onClick={() => setEditing(s)}>
                      {s.name}
                    </button>
                    {s.payee && <small className="muted"> · {s.payee}</small>}
                    {s.auto && <span className="budget-badge">{t("budget.schedules.autoBadge")}</span>}
                    {!s.active && <span className="budget-badge">{t("budget.schedules.paused")}</span>}
                  </th>
                  <td>{dayLabel(s.next_date)}</td>
                  <td>{t(`budget.schedules.everyText.${s.unit}`, { n: s.every })}</td>
                  <td>{names.get(s.account_id) ?? ""}</td>
                  <td>{categoryName(groups, s.category_id)}</td>
                  <td className="num">{money(s.amount, cur)}</td>
                  <td className="budget-actions">
                    <Button variant="ghost" onClick={() => void act(s, "post")}>
                      {t("budget.schedules.post")}
                    </Button>
                    <Button variant="ghost" onClick={() => void act(s, "skip")}>
                      {t("budget.schedules.skip")}
                    </Button>
                    <Button variant="ghost" onClick={() => void remove(s)}>
                      {t("budget.schedules.remove")}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && (
        <ScheduleDialog
          data={data}
          schedule={editing === "new" ? null : editing}
          onClose={(done) => {
            setEditing(null);
            if (done) load();
          }}
        />
      )}
      {fromThuis && (
        <FromThuisDialog
          data={data}
          onClose={(done) => {
            setFromThuis(false);
            if (done) load();
          }}
        />
      )}
    </section>
  );
}

function ScheduleDialog({ data, schedule, onClose }: { data: BookData; schedule: Schedule | null; onClose(done: boolean): void }): JSX.Element {
  const { book, accounts, groups, payees } = data;
  const s = schedule;
  const [name, setName] = useState(s?.name ?? "");
  const [account, setAccount] = useState(s?.account_id ?? accounts.find((a) => !a.closed)?.id ?? "");
  const [payee, setPayee] = useState(s?.payee ?? "");
  const [category, setCategory] = useState(s?.category_id ?? "");
  const [dir, setDir] = useState<"out" | "in">(s && s.amount > 0 ? "in" : "out");
  const [amount, setAmount] = useState(s ? amountInput(Math.abs(s.amount)) : "");
  const [next, setNext] = useState(s?.next_date ?? today());
  const [every, setEvery] = useState(String(s?.every ?? 1));
  const [unit, setUnit] = useState<Unit>(s?.unit ?? "month");
  const [auto, setAuto] = useState(s?.auto ?? false);
  const [active, setActive] = useState(s?.active ?? true);
  const [notes, setNotes] = useState(s?.notes ?? "");
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const v = parseAmount(amount);
    if (v === null || v === 0) {
      setError(t("budget.month.invalidAmount"));
      return;
    }
    const body = {
      name: name.trim(),
      account_id: account,
      payee,
      category_id: category || null,
      amount: (dir === "out" ? -1 : 1) * Math.abs(v),
      next_date: next,
      every: Math.max(1, Math.min(365, Number(every) || 1)),
      unit,
      auto,
      active,
      notes,
    };
    try {
      if (s) await send("PATCH", bookUrl(book.id, `/schedules/${s.id}`), body);
      else await send("POST", bookUrl(book.id, "/schedules"), body);
      onClose(true);
    } catch (err) {
      setError(errorText(err));
    }
  }

  return (
    <Dialog title={s ? t("budget.schedules.edit") : t("budget.schedules.add")} onClose={() => onClose(false)}>
      <form className="budget-form" onSubmit={(e) => void submit(e)}>
        <Field label={t("budget.schedules.name")}>{(p) => <input {...p} value={name} onChange={(e) => setName(e.target.value)} required maxLength={200} data-autofocus />}</Field>
        <div className="budget-grid">
          <Field label={t("budget.schedules.account")}>
            {(p) => (
              <select {...p} value={account} onChange={(e) => setAccount(e.target.value)} required>
                {accounts
                  .filter((a) => !a.closed || a.id === s?.account_id)
                  .map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
              </select>
            )}
          </Field>
          <Field label={t("budget.schedules.payee")}>
            {(p) => (
              <>
                <input {...p} list="budget-schedule-payees" value={payee} onChange={(e) => setPayee(e.target.value)} maxLength={300} />
                <datalist id="budget-schedule-payees">
                  {payees.map((x) => (
                    <option key={x.id} value={x.name} />
                  ))}
                </datalist>
              </>
            )}
          </Field>
          <Field label={t("budget.schedules.category")}>
            {(p) => (
              <select {...p} value={category} onChange={(e) => setCategory(e.target.value)}>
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
            )}
          </Field>
          <fieldset className="budget-dir">
            <legend>{t("budget.schedules.amount")}</legend>
            <label className="budget-check">
              <input type="radio" name="sdir" checked={dir === "out"} onChange={() => setDir("out")} />
              {t("budget.tx.outflow")}
            </label>
            <label className="budget-check">
              <input type="radio" name="sdir" checked={dir === "in"} onChange={() => setDir("in")} />
              {t("budget.tx.inflow")}
            </label>
            <input aria-label={t("budget.schedules.amount")} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} required />
          </fieldset>
          <Field label={t("budget.schedules.next")}>{(p) => <input {...p} type="date" value={next} onChange={(e) => setNext(e.target.value)} required />}</Field>
          <div className="budget-row">
            <Field label={t("budget.schedules.every")}>
              {(p) => <input {...p} type="number" min={1} max={365} value={every} onChange={(e) => setEvery(e.target.value)} className="budget-narrow" />}
            </Field>
            <select aria-label={t("budget.schedules.every")} value={unit} onChange={(e) => setUnit(e.target.value as Unit)}>
              {UNITS.map((u) => (
                <option key={u} value={u}>
                  {t(`budget.schedules.units.${u}`)}
                </option>
              ))}
            </select>
          </div>
        </div>
        <label className="budget-check">
          <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />
          {t("budget.schedules.auto")}
        </label>
        <label className="budget-check">
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
          {t("budget.schedules.active")}
        </label>
        <Field label={t("budget.schedules.notes")}>{(p) => <input {...p} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={2000} />}</Field>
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

function FromThuisDialog({ data, onClose }: { data: BookData; onClose(done: boolean): void }): JSX.Element {
  const open = data.accounts.filter((a) => !a.closed);
  const [account, setAccount] = useState(open.find((a) => a.on_budget)?.id ?? open[0]?.id ?? "");

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const r = await send<{ added: number; skipped: number }>("POST", bookUrl(data.book.id, "/schedules/from-thuis"), { account_id: account });
      toast(t("budget.schedules.fromThuisDone", { added: r.added, skipped: r.skipped }));
      onClose(true);
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    }
  }

  return (
    <Dialog title={t("budget.schedules.fromThuis")} onClose={() => onClose(false)} size="s">
      <form className="budget-form" onSubmit={(e) => void submit(e)}>
        <Field label={t("budget.schedules.fromThuisAccount")}>
          {(p) => (
            <select {...p} value={account} onChange={(e) => setAccount(e.target.value)} data-autofocus>
              {open.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <div className="budget-row">
          <Button type="submit" variant="primary">
            {t("budget.schedules.fromThuis")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
