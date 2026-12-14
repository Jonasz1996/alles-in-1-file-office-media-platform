// Budget, tabblad Maand: de enveloppen van één maand. Per categorie wat je budgetteert, wat
// eruit ging en het saldo; bovenaan wat er nog te budgetteren is. Invullen (zoals vorige maand,
// gemiddelde, doelen), geld verplaatsen, opzijzetten voor volgende maand, en de categorieën en
// groepen zelf (naam, verbergen, tekort meenemen, doel, notities).

import { type FormEvent, type JSX, useCallback, useEffect, useState } from "react";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import { useQueryParam } from "../router";
import { Button, IconButton } from "../ui/Button";
import { confirm, prompt } from "../ui/dialogs";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import type { BookData } from "./BudgetPage";
import {
  addMonths,
  amountInput,
  bookUrl,
  type Category,
  categoryOptions,
  dayLabel,
  get,
  type Goal,
  type Group,
  type MonthRow,
  type MonthSheet,
  money,
  monthLabel,
  parseAmount,
  send,
  thisMonth,
} from "./api";

const FILL = ["vorige", "uitgaven", "gemiddeld3", "doelen", "leeg"] as const;

export function MonthView({ data }: { data: BookData }): JSX.Element {
  const { book, groups } = data;
  const [param, setParam] = useQueryParam("maand");
  const month = param && /^\d{4}-\d{2}$/.test(param) ? param : thisMonth();
  const [sheet, setSheet] = useState<MonthSheet | null>(null);
  const [showHidden, setShowHidden] = useState(false);
  const [moving, setMoving] = useState(false);
  const [editing, setEditing] = useState<Category | null>(null);
  const [editingGroup, setEditingGroup] = useState<Group | null>(null);
  const cur = book.currency;
  const url = bookUrl(book.id, `/months/${month}`);

  const load = useCallback(() => {
    get<MonthSheet>(url).then(setSheet, (e) => toast(errorText(e), { kind: "error" }));
  }, [url]);
  useEffect(load, [load]);

  function fail(e: unknown) {
    toast(errorText(e), { kind: "error" });
  }

  /** Het antwoord van een wijziging is de nieuwe maand (zonder de geplande; die blijven). */
  function update(s: MonthSheet) {
    setSheet((old) => ({ ...s, planned: s.planned ?? old?.planned }));
  }

  async function setBudget(row: MonthRow, amount: number) {
    if (amount === row.budgeted) return;
    await send<MonthSheet>("PUT", `${url}/categories/${row.id}`, { amount }).then(update, fail);
  }

  async function fill(how: (typeof FILL)[number]) {
    const ok = await confirm({
      title: t(`budget.month.fillHow.${how}`),
      message: t("budget.month.fillConfirm", { month: monthLabel(month) }),
      confirm: t("budget.month.fill"),
    });
    if (ok) await send<MonthSheet>("POST", `${url}/fill`, { how }).then(update, fail);
  }

  async function hold() {
    if (sheet && sheet.hold > 0) {
      await send<MonthSheet>("PUT", `${url}/hold`, { amount: 0 }).then(update, fail);
      return;
    }
    const v = await prompt({
      title: t("budget.month.hold"),
      label: t("budget.month.holdAmount"),
      initial: sheet && sheet.to_budget > 0 ? amountInput(sheet.to_budget) : "",
      confirm: t("budget.month.hold"),
      validate: (s) => ((parseAmount(s) ?? -1) > 0 ? null : t("budget.month.invalidAmount")),
    });
    if (v !== null) await send<MonthSheet>("PUT", `${url}/hold`, { amount: parseAmount(v) }).then(update, fail);
  }

  async function addGroup() {
    const name = await prompt({ title: t("budget.month.addGroup"), label: t("budget.month.groupName"), confirm: t("budget.month.addGroup") });
    if (!name?.trim()) return;
    await send("POST", bookUrl(book.id, "/groups"), { name: name.trim() }).then(() => {
      data.reload();
      load();
    }, fail);
  }

  async function addCategory(g: { id: string }) {
    const name = await prompt({ title: t("budget.month.addCategory"), label: t("budget.month.categoryName"), confirm: t("budget.month.addCategory") });
    if (!name?.trim()) return;
    await send("POST", bookUrl(book.id, "/categories"), { group_id: g.id, name: name.trim() }).then(() => {
      data.reload();
      load();
    }, fail);
  }

  function changed() {
    data.reload();
    load();
  }

  if (!sheet) return <Spinner />;
  const over = sheet.to_budget < 0;
  // Te budgetteren = over van vorige maand + inkomsten + tekort van vorige maand (negatief)
  // - gebudgetteerd - opzij (calc.run)
  const fromPrev = sheet.to_budget - sheet.income - sheet.overspent_prev + sheet.budgeted + sheet.hold;
  return (
    <section className="budget-month">
      <div className="budget-month-head">
        <div className="budget-nav">
          <IconButton icon="chevron-left" label={t("budget.month.prev")} onClick={() => setParam(addMonths(month, -1))} />
          <h2>{monthLabel(month)}</h2>
          <IconButton icon="chevron-right" label={t("budget.month.next")} onClick={() => setParam(addMonths(month, 1))} />
          {month !== thisMonth() && (
            <Button variant="ghost" onClick={() => setParam(null)}>
              {t("budget.month.today")}
            </Button>
          )}
        </div>
        <div className={`budget-tobudget ${over ? "bad" : sheet.to_budget > 0 ? "ok" : ""}`} role="status">
          <span>{over ? t("budget.month.overBudget") : t("budget.month.toBudget")}</span>
          <strong>{money(Math.abs(sheet.to_budget), cur)}</strong>
          <dl>
            <dt>{t("budget.month.fromPrev")}</dt>
            <dd>{money(fromPrev, cur)}</dd>
            <dt>{t("budget.month.income")}</dt>
            <dd>{money(sheet.income, cur)}</dd>
            {sheet.overspent_prev < 0 && (
              <>
                <dt>{t("budget.month.overspentPrev")}</dt>
                <dd>{money(sheet.overspent_prev, cur)}</dd>
              </>
            )}
            <dt>{t("budget.month.budgetedTotal")}</dt>
            <dd>{money(-sheet.budgeted, cur)}</dd>
            {sheet.hold > 0 && (
              <>
                <dt>{t("budget.month.held")}</dt>
                <dd>{money(-sheet.hold, cur)}</dd>
              </>
            )}
          </dl>
        </div>
      </div>
      <div className="budget-toolbar">
        <select
          aria-label={t("budget.month.fill")}
          value=""
          onChange={(e) => {
            const how = e.target.value as (typeof FILL)[number];
            e.target.value = "";
            if (how) void fill(how);
          }}
        >
          <option value="">{t("budget.month.fill")}…</option>
          {FILL.map((h) => (
            <option key={h} value={h}>
              {t(`budget.month.fillHow.${h}`)}
            </option>
          ))}
        </select>
        <Button onClick={() => setMoving(true)}>{t("budget.month.move")}</Button>
        <Button onClick={() => void hold()}>{sheet.hold > 0 ? t("budget.month.unhold") : t("budget.month.hold")}</Button>
        <Button onClick={() => void addGroup()}>{t("budget.month.addGroup")}</Button>
        <label className="budget-check">
          <input type="checkbox" checked={showHidden} onChange={(e) => setShowHidden(e.target.checked)} />
          {t("budget.month.showHidden")}
        </label>
      </div>
      {sheet.uncategorized.count > 0 && (
        <p className="budget-banner">
          {t("budget.month.uncategorized", { count: sheet.uncategorized.count, amount: money(sheet.uncategorized.amount, cur) })}{" "}
          <Link to="/budget/rekeningen?zonder=1">{t("budget.month.uncategorizedShow")}</Link>
        </p>
      )}
      <div className="budget-table-wrap">
        <table className="budget-table budget-envelopes">
          <thead>
            <tr>
              <th scope="col">{t("budget.month.category")}</th>
              <th scope="col" className="num">
                {t("budget.month.budgeted")}
              </th>
              <th scope="col" className="num">
                {t("budget.month.activity")}
              </th>
              <th scope="col" className="num">
                {t("budget.month.balance")}
              </th>
            </tr>
          </thead>
          {sheet.groups
            .filter((g) => showHidden || !g.hidden)
            .map((g) => {
              const group = groups.find((x) => x.id === g.id);
              return (
                <tbody key={g.id} className={g.hidden ? "hidden-row" : undefined}>
                  <tr className="budget-group">
                    <th scope="rowgroup">
                      <button type="button" className="budget-link" onClick={() => group && setEditingGroup(group)}>
                        {g.name}
                      </button>{" "}
                      <Button variant="ghost" className="budget-small" onClick={() => void addCategory(g)}>
                        + {t("budget.month.addCategory")}
                      </Button>
                    </th>
                    {g.is_income ? (
                      <>
                        <td />
                        <td className="num">{money(g.activity, cur)}</td>
                        <td />
                      </>
                    ) : (
                      <>
                        <td className="num">{money(g.budgeted, cur)}</td>
                        <td className="num">{money(g.activity, cur)}</td>
                        <td className="num">{money(g.balance, cur)}</td>
                      </>
                    )}
                  </tr>
                  {g.categories
                    .filter((c) => showHidden || !c.hidden)
                    .map((c) => {
                      const cat = group?.categories.find((x) => x.id === c.id);
                      return (
                        <tr key={c.id} className={c.hidden ? "hidden-row" : undefined}>
                          <th scope="row">
                            <button type="button" className="budget-link" onClick={() => cat && setEditing(cat)}>
                              {c.name}
                            </button>
                            {c.rollover && (
                              <span className="budget-badge" title={t("budget.month.rollover")} aria-label={t("budget.month.rollover")}>
                                ↻
                              </span>
                            )}
                            {c.goal_need !== null && c.goal && (
                              <small className={c.goal_need > 0 ? "budget-goal" : "budget-goal ok"}>
                                {c.goal_need > 0 ? t("budget.month.goalNeed", { amount: money(c.goal_need, cur) }) : t("budget.month.goalOk")}
                              </small>
                            )}
                          </th>
                          {g.is_income ? (
                            <>
                              <td />
                              <td className="num">
                                <Link to={`/budget/rekeningen?categorie=${c.id}&maand=${month}`}>{money(c.activity, cur)}</Link>
                              </td>
                              <td />
                            </>
                          ) : (
                            <>
                              <td className="num">
                                <BudgetCell value={c.budgeted} label={c.name} onSave={(v) => void setBudget(c, v)} />
                              </td>
                              <td className="num">
                                <Link to={`/budget/rekeningen?categorie=${c.id}&maand=${month}`}>{money(c.activity, cur)}</Link>
                              </td>
                              <td className="num">
                                <span className={`budget-pill ${c.balance < 0 ? "bad" : c.balance > 0 ? "ok" : ""}`}>{money(c.balance, cur)}</span>
                              </td>
                            </>
                          )}
                        </tr>
                      );
                    })}
                </tbody>
              );
            })}
        </table>
      </div>
      {sheet.planned && sheet.planned.length > 0 && (
        <>
          <h3>{t("budget.month.planned")}</h3>
          <ul className="budget-list">
            {sheet.planned.map((p) => (
              <li key={`${p.schedule_id}-${p.date}`}>
                <span>{dayLabel(p.date)}</span>
                <span className="budget-grow">{p.name}</span>
                <span className="num">{money(p.amount, cur)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {moving && <MoveDialog data={data} month={month} sheet={sheet} onClose={() => setMoving(false)} onDone={update} />}
      {editing && (
        <CategoryDialog
          data={data}
          category={editing}
          onClose={(done) => {
            setEditing(null);
            if (done) changed();
          }}
        />
      )}
      {editingGroup && (
        <GroupDialog
          data={data}
          group={editingGroup}
          onClose={(done) => {
            setEditingGroup(null);
            if (done) changed();
          }}
        />
      )}
    </section>
  );
}

/** Het gebudgetteerde bedrag: een invoerveld dat bewaart bij Enter of als je het verlaat. Je mag
 * rekenen: "100+25". */
function BudgetCell({ value, label, onSave }: { value: number; label: string; onSave(v: number): void }): JSX.Element {
  const [text, setText] = useState<string | null>(null);
  function save() {
    if (text === null) return;
    const v = parseAmount(text);
    setText(null);
    if (v === null) toast(t("budget.month.invalidAmount"), { kind: "error" });
    else onSave(v);
  }
  return (
    <input
      className="budget-cell"
      inputMode="decimal"
      aria-label={`${t("budget.month.budgeted")}: ${label}`}
      value={text ?? (value ? amountInput(value) : "")}
      placeholder="0"
      onFocus={(e) => {
        setText(value ? amountInput(value) : "");
        e.target.select();
      }}
      onChange={(e) => setText(e.target.value)}
      onBlur={save}
      onKeyDown={(e) => {
        if (e.key === "Enter") e.currentTarget.blur();
        if (e.key === "Escape") {
          setText(null);
          e.currentTarget.blur();
        }
      }}
    />
  );
}

function MoveDialog({
  data,
  month,
  sheet,
  onClose,
  onDone,
}: {
  data: BookData;
  month: string;
  sheet: MonthSheet;
  onClose(): void;
  onDone(s: MonthSheet): void;
}): JSX.Element {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [amount, setAmount] = useState("");
  const [error, setError] = useState<string | null>(null);
  const balances = new Map(sheet.groups.flatMap((g) => g.categories.map((c) => [c.id, c.balance] as const)));
  const opts = categoryOptions(data.groups, true);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const v = parseAmount(amount);
    if (!v || v <= 0) {
      setError(t("budget.month.invalidAmount"));
      return;
    }
    await send<MonthSheet>("POST", bookUrl(data.book.id, `/months/${month}/move`), { from_id: from || null, to_id: to || null, amount: v }).then(
      (s) => {
        onDone(s);
        onClose();
      },
      (err) => setError(errorText(err)),
    );
  }

  function select(value: string, set: (v: string) => void, label: string) {
    return (
      <Field label={label}>
        {(p) => (
          <select {...p} value={value} onChange={(e) => set(e.target.value)}>
            <option value="">
              {t("budget.month.moveToBudget")} ({money(sheet.to_budget, data.book.currency)})
            </option>
            {opts.map((g) => (
              <optgroup key={g.group} label={g.group}>
                {g.items.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name} ({money(balances.get(c.id) ?? 0, data.book.currency)})
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        )}
      </Field>
    );
  }

  return (
    <Dialog title={t("budget.month.move")} onClose={onClose} size="s">
      <form className="budget-form" onSubmit={(e) => void submit(e)}>
        {select(from, setFrom, t("budget.month.moveFrom"))}
        {select(to, setTo, t("budget.month.moveTo"))}
        <Field label={t("budget.month.moveAmount")} error={error}>
          {(p) => <input {...p} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} data-autofocus required />}
        </Field>
        <div className="budget-row">
          <Button type="submit" variant="primary" disabled={from === to}>
            {t("budget.month.move")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function CategoryDialog({ data, category, onClose }: { data: BookData; category: Category; onClose(done: boolean): void }): JSX.Element {
  const group = data.groups.find((g) => g.categories.some((c) => c.id === category.id));
  const [name, setName] = useState(category.name);
  const [groupId, setGroupId] = useState(group?.id ?? "");
  const [hidden, setHidden] = useState(category.hidden);
  const [rollover, setRollover] = useState(category.rollover);
  const [goalType, setGoalType] = useState<"" | Goal["type"]>(category.goal?.type ?? "");
  const [goalAmount, setGoalAmount] = useState(category.goal ? amountInput(category.goal.amount) : "");
  const [goalBy, setGoalBy] = useState(category.goal?.by ?? "");
  const [notes, setNotes] = useState(category.notes);
  const [moveTo, setMoveTo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const url = bookUrl(data.book.id, `/categories/${category.id}`);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const body: Record<string, unknown> = { name: name.trim(), group_id: groupId || undefined, hidden, rollover, notes };
    if (!goalType) body.clear_goal = true;
    else {
      const amount = parseAmount(goalAmount);
      if (amount === null || amount <= 0) {
        setError(t("budget.month.invalidAmount"));
        return;
      }
      body.goal = goalType === "target" ? { type: "target", amount, by: goalBy } : { type: "monthly", amount };
    }
    await send("PATCH", url, body).then(
      () => onClose(true),
      (err) => setError(errorText(err)),
    );
  }

  async function remove() {
    const ok = await confirm({
      title: t("budget.category.remove"),
      message: t("budget.category.removeText", { name: category.name }),
      confirm: t("budget.category.remove"),
      danger: true,
    });
    if (!ok) return;
    await send("DELETE", `${url}${moveTo ? `?to=${encodeURIComponent(moveTo)}` : ""}`).then(
      () => onClose(true),
      (err) => setError(errorText(err)),
    );
  }

  return (
    <Dialog title={t("budget.category.edit")} onClose={() => onClose(false)}>
      <form className="budget-form" onSubmit={(e) => void submit(e)}>
        <Field label={t("budget.category.name")}>{(p) => <input {...p} value={name} onChange={(e) => setName(e.target.value)} required maxLength={200} />}</Field>
        <Field label={t("budget.category.group")}>
          {(p) => (
            <select {...p} value={groupId} onChange={(e) => setGroupId(e.target.value)}>
              {data.groups.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <label className="budget-check">
          <input type="checkbox" checked={hidden} onChange={(e) => setHidden(e.target.checked)} />
          {t("budget.category.hidden")}
        </label>
        {!group?.is_income && (
          <>
            <label className="budget-check">
              <input type="checkbox" checked={rollover} onChange={(e) => setRollover(e.target.checked)} />
              {t("budget.category.rollover")}
            </label>
            <Field label={t("budget.category.goal")}>
              {(p) => (
                <select {...p} value={goalType} onChange={(e) => setGoalType(e.target.value as "" | Goal["type"])}>
                  <option value="">{t("budget.category.goalNone")}</option>
                  <option value="monthly">{t("budget.category.goalMonthly")}</option>
                  <option value="target">{t("budget.category.goalTarget")}</option>
                </select>
              )}
            </Field>
            {goalType && (
              <div className="budget-row">
                <Field label={t("budget.category.goalAmount")}>
                  {(p) => <input {...p} inputMode="decimal" value={goalAmount} onChange={(e) => setGoalAmount(e.target.value)} required />}
                </Field>
                {goalType === "target" && (
                  <Field label={t("budget.category.goalBy")}>{(p) => <input {...p} type="month" value={goalBy} onChange={(e) => setGoalBy(e.target.value)} required />}</Field>
                )}
              </div>
            )}
          </>
        )}
        <Field label={t("budget.category.notes")}>{(p) => <textarea {...p} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={5000} />}</Field>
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
        <div className="budget-row budget-danger">
          <Field label={t("budget.category.removeTo")}>
            {(p) => (
              <select {...p} value={moveTo} onChange={(e) => setMoveTo(e.target.value)}>
                <option value="">{t("budget.category.removeNone")}</option>
                {data.groups.map((g) => (
                  <optgroup key={g.id} label={g.name}>
                    {g.categories
                      .filter((c) => c.id !== category.id)
                      .map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name}
                        </option>
                      ))}
                  </optgroup>
                ))}
              </select>
            )}
          </Field>
          <Button variant="danger" onClick={() => void remove()}>
            {t("budget.category.remove")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function GroupDialog({ data, group, onClose }: { data: BookData; group: Group; onClose(done: boolean): void }): JSX.Element {
  const [name, setName] = useState(group.name);
  const [hidden, setHidden] = useState(group.hidden);
  const url = bookUrl(data.book.id, `/groups/${group.id}`);

  async function submit(e: FormEvent) {
    e.preventDefault();
    await send("PATCH", url, { name: name.trim(), hidden }).then(
      () => onClose(true),
      (err) => toast(errorText(err), { kind: "error" }),
    );
  }

  async function remove() {
    const ok = await confirm({
      title: t("budget.category.groupRemove"),
      message: t("budget.category.groupRemoveText", { name: group.name }),
      confirm: t("budget.category.groupRemove"),
      danger: true,
    });
    if (ok)
      await send("DELETE", url).then(
        () => onClose(true),
        (err) => toast(errorText(err), { kind: "error" }),
      );
  }

  return (
    <Dialog title={t("budget.category.groupEdit")} onClose={() => onClose(false)} size="s">
      <form className="budget-form" onSubmit={(e) => void submit(e)}>
        <Field label={t("budget.category.name")}>{(p) => <input {...p} value={name} onChange={(e) => setName(e.target.value)} required maxLength={200} />}</Field>
        <label className="budget-check">
          <input type="checkbox" checked={hidden} onChange={(e) => setHidden(e.target.checked)} />
          {t("budget.category.hidden")}
        </label>
        <div className="budget-row">
          <Button type="submit" variant="primary">
            {t("budget.save")}
          </Button>
          <Button variant="danger" onClick={() => void remove()}>
            {t("budget.category.groupRemove")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
