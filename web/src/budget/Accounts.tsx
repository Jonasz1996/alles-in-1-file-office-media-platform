// Budget, tabblad Rekeningen: links de rekeningen met hun saldo (voor en buiten het budget,
// gesloten), rechts de transacties van één rekening of van alle. Toevoegen en wijzigen (ook
// splitsen over categorieën en overschrijvingen), afpunten, afstemmen met de bank, een
// bankbestand overnemen (CSV, OFX/QFX, QIF, CAMT.053) en meerdere tegelijk een categorie geven.

import { type FormEvent, type JSX, useCallback, useEffect, useMemo, useState } from "react";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import { navigate, useQueryParam } from "../router";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import type { BookData } from "./BudgetPage";
import {
  type Account,
  amountInput,
  bookUrl,
  categoryName,
  categoryOptions,
  dayLabel,
  get,
  type Group,
  KINDS,
  kindKey,
  money,
  parseAmount,
  send,
  today,
  type Tx,
} from "./api";

const PAGE = 200;

export function Accounts({ data, current }: { data: BookData; current: string | null }): JSX.Element {
  const { book, accounts } = data;
  const [adding, setAdding] = useState(false);
  const account = accounts.find((a) => a.id === current) ?? null;
  const open = accounts.filter((a) => !a.closed);
  const parts: [string, Account[]][] = [
    [t("budget.accounts.onBudget"), open.filter((a) => a.on_budget)],
    [t("budget.accounts.offBudget"), open.filter((a) => !a.on_budget)],
    [t("budget.accounts.closed"), accounts.filter((a) => a.closed)],
  ];
  const total = open.reduce((s, a) => s + a.balance, 0);
  return (
    <div className="budget-split">
      <nav className="budget-side" aria-label={t("budget.tabs.accounts")}>
        <Link to="/budget/rekeningen" className={!current ? "current" : undefined}>
          <span className="budget-grow">{t("budget.accounts.all")}</span>
          <span className="num">{money(total, book.currency)}</span>
        </Link>
        {parts.map(([label, list]) =>
          list.length === 0 ? null : (
            <div key={label}>
              <h3>{label}</h3>
              <ul>
                {list.map((a) => (
                  <li key={a.id}>
                    <Link to={`/budget/rekeningen/${a.id}`} className={a.id === current ? "current" : undefined}>
                      <span className="budget-grow">{a.name}</span>
                      <span className={`num ${a.balance < 0 ? "budget-neg" : ""}`}>{money(a.balance, book.currency)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ),
        )}
        <Button onClick={() => setAdding(true)}>{t("budget.accounts.add")}</Button>
      </nav>
      <div className="budget-main">
        {accounts.length === 0 ? (
          <p className="muted">{t("budget.accounts.none")}</p>
        ) : (
          <Register key={current ?? "all"} data={data} account={account} />
        )}
      </div>
      {adding && (
        <AccountDialog
          data={data}
          account={null}
          onClose={(id) => {
            setAdding(false);
            if (id) {
              data.reload();
              navigate(`/budget/rekeningen/${id}`);
            }
          }}
        />
      )}
    </div>
  );
}

function monthRange(m: string): [string, string] {
  const [y, mo] = m.split("-").map(Number);
  const last = new Date(Date.UTC(y, mo, 0)).getUTCDate();
  return [`${m}-01`, `${m}-${String(last).padStart(2, "0")}`];
}

function Register({ data, account }: { data: BookData; account: Account | null }): JSX.Element {
  const { book, accounts, groups } = data;
  const cur = book.currency;
  const [zonder, setZonder] = useQueryParam("zonder");
  const [categorie, setCategorie] = useQueryParam("categorie");
  const [maand] = useQueryParam("maand");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<Tx[] | null>(null);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [editing, setEditing] = useState<Tx | "new" | null>(null);
  const [dialog, setDialog] = useState<"import" | "reconcile" | "account" | null>(null);

  useEffect(() => {
    const id = setTimeout(() => setQuery(q.trim()), 300);
    return () => clearTimeout(id);
  }, [q]);

  const params = useMemo(() => {
    const p = new URLSearchParams();
    if (account) p.set("account", account.id);
    if (query) p.set("q", query);
    if (zonder) p.set("uncategorized", "true");
    if (categorie) p.set("category", categorie);
    if (categorie && maand && /^\d{4}-\d{2}$/.test(maand)) {
      const [from, to] = monthRange(maand);
      p.set("from", from);
      p.set("to", to);
    }
    return p;
  }, [account, query, zonder, categorie, maand]);

  /** De eerste bladzijde (offset 0), of de volgende erachter ("Meer tonen"). */
  const load = useCallback(
    (offset = 0) => {
      const p = new URLSearchParams(params);
      p.set("limit", String(PAGE));
      p.set("offset", String(offset));
      get<{ items: Tx[]; total: number }>(bookUrl(book.id, `/transactions?${p}`)).then(
        (r) => {
          setItems((old) => (offset && old ? [...old, ...r.items] : r.items));
          setTotal(r.total);
          if (!offset) setSelected(new Set());
        },
        (e) => toast(errorText(e), { kind: "error" }),
      );
    },
    [book.id, params],
  );
  useEffect(() => load(), [load]);

  function changed() {
    data.reload();
    load();
  }

  async function toggleCleared(tx: Tx) {
    if (tx.reconciled) return;
    await send("PATCH", bookUrl(book.id, `/transactions/${tx.id}`), { cleared: !tx.cleared }).then(changed, (e) =>
      toast(errorText(e), { kind: "error" }),
    );
  }

  async function bulk(body: Record<string, unknown>) {
    if (body.delete) {
      const ok = await confirm({
        title: t("budget.tx.removeSelected"),
        message: t("budget.tx.removeSelectedText", { n: selected.size }),
        confirm: t("budget.tx.removeSelected"),
        danger: true,
      });
      if (!ok) return;
    }
    await send("POST", bookUrl(book.id, "/transactions/bulk"), { ids: [...selected], ...body }).then(changed, (e) =>
      toast(errorText(e), { kind: "error" }),
    );
  }

  const names = new Map(accounts.map((a) => [a.id, a.name]));
  const showBalance = !!account && !query && !zonder && !categorie;
  const filterName = categorie ? categoryName(groups, categorie) : "";
  return (
    <section className="budget-register">
      <div className="budget-head">
        <div>
          <h2>{account ? account.name : t("budget.accounts.all")}</h2>
          {account && (
            <p className="muted budget-sub">
              {t("budget.accounts.cleared")} {money(account.cleared, cur)} · {t("budget.accounts.uncleared")} {money(account.uncleared, cur)} ·{" "}
              <strong>{money(account.balance, cur)}</strong>
              {!account.on_budget && ` · ${t("budget.accounts.offBudget")}`}
            </p>
          )}
        </div>
        <div className="budget-actions">
          <Button variant="primary" onClick={() => setEditing("new")}>
            {t("budget.tx.add")}
          </Button>
          {account && (
            <>
              <Button icon="upload" onClick={() => setDialog("import")}>
                {t("budget.import.button")}
              </Button>
              <Button onClick={() => setDialog("reconcile")}>{t("budget.reconcile.button")}</Button>
              <Button icon="settings" onClick={() => setDialog("account")}>
                {t("budget.accounts.edit")}
              </Button>
            </>
          )}
        </div>
      </div>
      <div className="budget-toolbar">
        <input type="search" aria-label={t("budget.tx.search")} placeholder={t("budget.tx.search")} value={q} onChange={(e) => setQ(e.target.value)} />
        <label className="budget-check">
          <input type="checkbox" checked={!!zonder} onChange={(e) => setZonder(e.target.checked ? "1" : null)} />
          {t("budget.tx.uncategorized")}
        </label>
        {categorie && (
          <Button variant="ghost" onClick={() => setCategorie(null)}>
            {t("budget.tx.filterCategory", { name: filterName })} ✕
          </Button>
        )}
        <span className="muted">{t("budget.tx.count", { n: total })}</span>
      </div>
      {selected.size > 0 && (
        <div className="budget-bulk" role="region" aria-label={t("budget.tx.selected", { n: selected.size })}>
          <strong>{t("budget.tx.selected", { n: selected.size })}</strong>
          <select
            aria-label={t("budget.tx.setCategory")}
            value=""
            onChange={(e) => {
              const v = e.target.value;
              if (v) void bulk({ set_category: true, category_id: v === "-" ? null : v });
            }}
          >
            <option value="">{t("budget.tx.setCategory")}…</option>
            <option value="-">{t("budget.tx.noCategory")}</option>
            <CategoryOptions groups={groups} />
          </select>
          <Button onClick={() => void bulk({ cleared: true })}>{t("budget.tx.markCleared")}</Button>
          <Button onClick={() => void bulk({ cleared: false })}>{t("budget.tx.markUncleared")}</Button>
          <Button variant="danger" onClick={() => void bulk({ delete: true })}>
            {t("budget.tx.removeSelected")}
          </Button>
        </div>
      )}
      {!items ? (
        <Spinner />
      ) : items.length === 0 ? (
        <p className="muted">{t("budget.tx.empty")}</p>
      ) : (
        <div className="budget-table-wrap">
          <table className="budget-table budget-tx">
            <thead>
              <tr>
                <th scope="col" className="budget-pick">
                  <input
                    type="checkbox"
                    aria-label={t("budget.tx.selected", { n: items.length })}
                    checked={items.length > 0 && items.every((x) => selected.has(x.id))}
                    onChange={(e) => setSelected(e.target.checked ? new Set(items.map((x) => x.id)) : new Set())}
                  />
                </th>
                <th scope="col">{t("budget.tx.date")}</th>
                {!account && <th scope="col">{t("budget.tx.account")}</th>}
                <th scope="col">{t("budget.tx.payee")}</th>
                <th scope="col">{t("budget.tx.category")}</th>
                <th scope="col">{t("budget.tx.notes")}</th>
                <th scope="col" className="num">
                  {t("budget.tx.out")}
                </th>
                <th scope="col" className="num">
                  {t("budget.tx.in")}
                </th>
                {showBalance && (
                  <th scope="col" className="num">
                    {t("budget.accounts.balance")}
                  </th>
                )}
                <th scope="col">
                  <span className="sr-only">{t("budget.tx.cleared")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((tx) => (
                <TxRows
                  key={tx.id}
                  tx={tx}
                  data={data}
                  names={names}
                  showAccount={!account}
                  showBalance={showBalance}
                  checked={selected.has(tx.id)}
                  onCheck={(on) =>
                    setSelected((s) => {
                      const n = new Set(s);
                      if (on) n.add(tx.id);
                      else n.delete(tx.id);
                      return n;
                    })
                  }
                  onEdit={() => setEditing(tx)}
                  onCleared={() => void toggleCleared(tx)}
                />
              ))}
            </tbody>
          </table>
          {items.length < total && (
            <Button variant="ghost" onClick={() => load(items.length)}>
              {t("budget.tx.more")}
            </Button>
          )}
        </div>
      )}
      {editing && (
        <TxDialog
          data={data}
          tx={editing === "new" ? null : editing}
          accountId={account?.id ?? null}
          onClose={(done) => {
            setEditing(null);
            if (done) changed();
          }}
        />
      )}
      {dialog === "import" && account && (
        <ImportDialog
          data={data}
          account={account}
          onClose={(done) => {
            setDialog(null);
            if (done) changed();
          }}
        />
      )}
      {dialog === "reconcile" && account && (
        <ReconcileDialog
          data={data}
          account={account}
          onClose={(done) => {
            setDialog(null);
            if (done) changed();
          }}
        />
      )}
      {dialog === "account" && account && (
        <AccountDialog
          data={data}
          account={account}
          onClose={(id) => {
            setDialog(null);
            if (id === "") navigate("/budget/rekeningen");
            if (id !== null) data.reload();
          }}
        />
      )}
    </section>
  );
}

function TxRows({
  tx,
  data,
  names,
  showAccount,
  showBalance,
  checked,
  onCheck,
  onEdit,
  onCleared,
}: {
  tx: Tx;
  data: BookData;
  names: Map<string, string>;
  showAccount: boolean;
  showBalance: boolean;
  checked: boolean;
  onCheck(on: boolean): void;
  onEdit(): void;
  onCleared(): void;
}): JSX.Element {
  const cur = data.book.currency;
  const payee = tx.transfer_account_id ? `↔ ${names.get(tx.transfer_account_id) ?? "?"}` : (tx.payee ?? "");
  const category = tx.is_parent ? t("budget.tx.split") : tx.transfer_account_id && !tx.category_id ? t("budget.tx.transfer") : categoryName(data.groups, tx.category_id);
  return (
    <>
      <tr className={tx.is_parent ? "budget-parent" : undefined}>
        <td className="budget-pick">
          <input type="checkbox" aria-label={`${dayLabel(tx.date)} ${payee}`} checked={checked} onChange={(e) => onCheck(e.target.checked)} />
        </td>
        <td>{dayLabel(tx.date)}</td>
        {showAccount && <td>{names.get(tx.account_id) ?? ""}</td>}
        <td>
          <button type="button" className="budget-link" onClick={onEdit}>
            {payee || "—"}
          </button>
          {tx.schedule_id && (
            <span className="budget-badge" title={t("budget.tx.schedule")} aria-label={t("budget.tx.schedule")}>
              ⟳
            </span>
          )}
        </td>
        <td className={!tx.category_id && !tx.is_parent && !tx.transfer_account_id ? "budget-missing" : undefined}>{category || t("budget.tx.noCategory")}</td>
        <td className="budget-notes">{tx.notes}</td>
        <td className="num">{tx.amount < 0 ? money(-tx.amount, cur) : ""}</td>
        <td className="num">{tx.amount > 0 ? money(tx.amount, cur) : ""}</td>
        {showBalance && <td className="num">{tx.balance !== undefined ? money(tx.balance, cur) : ""}</td>}
        <td>
          <button
            type="button"
            className={`budget-clear ${tx.cleared ? "on" : ""}`}
            aria-pressed={tx.cleared}
            disabled={tx.reconciled}
            title={tx.reconciled ? t("budget.tx.reconciled") : t("budget.tx.cleared")}
            aria-label={tx.reconciled ? t("budget.tx.reconciled") : t("budget.tx.cleared")}
            onClick={onCleared}
          >
            {tx.reconciled ? "🔒" : tx.cleared ? "✓" : "○"}
          </button>
        </td>
      </tr>
      {tx.splits.map((s) => (
        <tr key={s.id} className="budget-child">
          <td />
          <td />
          {showAccount && <td />}
          <td />
          <td className={!s.category_id ? "budget-missing" : undefined}>{categoryName(data.groups, s.category_id) || t("budget.tx.noCategory")}</td>
          <td className="budget-notes">{s.notes}</td>
          <td className="num">{s.amount < 0 ? money(-s.amount, cur) : ""}</td>
          <td className="num">{s.amount > 0 ? money(s.amount, cur) : ""}</td>
          {showBalance && <td />}
          <td />
        </tr>
      ))}
    </>
  );
}

function CategoryOptions({ groups, spendOnly = false }: { groups: readonly Group[]; spendOnly?: boolean }): JSX.Element {
  return (
    <>
      {categoryOptions(groups, spendOnly).map((g) => (
        <optgroup key={g.group} label={g.group}>
          {g.items.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </optgroup>
      ))}
    </>
  );
}

interface Line {
  amount: string;
  category: string;
  notes: string;
}

function TxDialog({ data, tx, accountId, onClose }: { data: BookData; tx: Tx | null; accountId: string | null; onClose(done: boolean): void }): JSX.Element {
  const { book, accounts, groups, payees } = data;
  const cur = book.currency;
  const openAccounts = accounts.filter((a) => !a.closed || a.id === tx?.account_id);
  const [account, setAccount] = useState(tx?.account_id ?? accountId ?? openAccounts[0]?.id ?? "");
  const [date, setDate] = useState(tx?.date ?? today());
  const [dir, setDir] = useState<"out" | "in">(tx && tx.amount > 0 ? "in" : "out");
  const [amount, setAmount] = useState(tx ? amountInput(Math.abs(tx.amount)) : "");
  const [payee, setPayee] = useState(tx?.payee ?? "");
  const [transfer, setTransfer] = useState(tx?.transfer_account_id ?? "");
  const [category, setCategory] = useState(tx?.category_id ?? "");
  const [notes, setNotes] = useState(tx?.notes ?? "");
  const [cleared, setCleared] = useState(tx?.cleared ?? false);
  const [split, setSplit] = useState(tx?.is_parent ?? false);
  const [lines, setLines] = useState<Line[]>(
    tx?.is_parent ? tx.splits.map((s) => ({ amount: amountInput(Math.abs(s.amount)), category: s.category_id ?? "", notes: s.notes })) : [],
  );
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const acc = accounts.find((a) => a.id === account);
  const other = accounts.find((a) => a.id === transfer);
  const isTransfer = !!transfer;
  // Zoals Actual: tussen twee rekeningen van het budget geen categorie; buiten het budget nooit
  const needsCategory = !!acc?.on_budget && !(isTransfer && other?.on_budget);
  const sign = dir === "out" ? -1 : 1;
  const totalCents = parseAmount(amount);
  const splitCents = lines.reduce((s, l) => s + (parseAmount(l.amount) ?? 0), 0);
  const left = (totalCents ?? 0) - splitCents;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (totalCents === null) {
      setError(t("budget.month.invalidAmount"));
      return;
    }
    if (split && left !== 0) {
      setError(t("budget.tx.splitLeft", { amount: money(left, cur) }));
      return;
    }
    const splits = split ? lines.map((l) => ({ amount: sign * (parseAmount(l.amount) ?? 0), category_id: l.category || null, notes: l.notes })) : null;
    const body: Record<string, unknown> = { date, amount: sign * totalCents, notes, cleared };
    if (!isTransfer) body.payee = payee;
    if (needsCategory && !split) body.category_id = category || null;
    setBusy(true);
    try {
      if (!tx) {
        await send("POST", bookUrl(book.id, "/transactions"), {
          ...body,
          account_id: account,
          ...(isTransfer ? { transfer_account_id: transfer } : {}),
          ...(splits && needsCategory ? { splits } : {}),
        });
      } else {
        if (!isTransfer && !tx.is_parent) body.account_id = account;
        if (!isTransfer && needsCategory && (split || tx.is_parent)) body.splits = splits ?? [];
        await send("PATCH", bookUrl(book.id, `/transactions/${tx.id}`), body);
      }
      onClose(true);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  async function remove() {
    if (!tx) return;
    const ok = await confirm({ title: t("budget.tx.remove"), message: t("budget.tx.removeText"), confirm: t("budget.tx.remove"), danger: true });
    if (!ok) return;
    await send("DELETE", bookUrl(book.id, `/transactions/${tx.id}`)).then(
      () => onClose(true),
      (err) => setError(errorText(err)),
    );
  }

  return (
    <Dialog title={tx ? t("budget.tx.edit") : t("budget.tx.add")} onClose={() => onClose(false)} size="l">
      <form className="budget-form" onSubmit={(e) => void submit(e)}>
        <div className="budget-grid">
          <Field label={t("budget.tx.account")}>
            {(p) => (
              <select {...p} value={account} onChange={(e) => setAccount(e.target.value)} disabled={!!tx && (isTransfer || tx.is_parent)}>
                {openAccounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label={t("budget.tx.date")}>{(p) => <input {...p} type="date" value={date} onChange={(e) => setDate(e.target.value)} required />}</Field>
          <fieldset className="budget-dir">
            <legend>{t("budget.tx.amount")}</legend>
            <label className="budget-check">
              <input type="radio" name="dir" checked={dir === "out"} onChange={() => setDir("out")} />
              {t("budget.tx.outflow")}
            </label>
            <label className="budget-check">
              <input type="radio" name="dir" checked={dir === "in"} onChange={() => setDir("in")} />
              {t("budget.tx.inflow")}
            </label>
            <input
              aria-label={t("budget.tx.amount")}
              inputMode="decimal"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              data-autofocus
              required
              disabled={!!tx?.reconciled}
            />
          </fieldset>
          {tx ? (
            isTransfer && <p className="budget-transfer">{t("budget.tx.transferWith", { name: other?.name ?? "?" })}</p>
          ) : (
            <Field label={t("budget.tx.transferTo")}>
              {(p) => (
                <select {...p} value={transfer} onChange={(e) => setTransfer(e.target.value)}>
                  <option value="">{t("budget.tx.noTransfer")}</option>
                  {openAccounts
                    .filter((a) => a.id !== account)
                    .map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name}
                      </option>
                    ))}
                </select>
              )}
            </Field>
          )}
          {!isTransfer && (
            <Field label={t("budget.tx.payee")}>
              {(p) => (
                <>
                  <input {...p} list="budget-payees" value={payee} onChange={(e) => setPayee(e.target.value)} maxLength={300} />
                  <datalist id="budget-payees">
                    {payees.map((x) => (
                      <option key={x.id} value={x.name} />
                    ))}
                  </datalist>
                </>
              )}
            </Field>
          )}
          {needsCategory && !split && (
            <Field label={t("budget.tx.category")}>
              {(p) => (
                <select {...p} value={category} onChange={(e) => setCategory(e.target.value)}>
                  <option value="">{t("budget.tx.noCategory")}</option>
                  <CategoryOptions groups={groups} />
                </select>
              )}
            </Field>
          )}
        </div>
        {needsCategory && !isTransfer && (
          <label className="budget-check">
            <input
              type="checkbox"
              checked={split}
              onChange={(e) => {
                setSplit(e.target.checked);
                if (e.target.checked && lines.length === 0) setLines([{ amount, category, notes: "" }, { amount: "", category: "", notes: "" }]);
              }}
            />
            {t("budget.tx.splitIt")}
          </label>
        )}
        {split && (
          <div className="budget-splits">
            {lines.map((l, i) => (
              <div key={i} className="budget-row">
                <input
                  aria-label={t("budget.tx.amount")}
                  inputMode="decimal"
                  value={l.amount}
                  onChange={(e) => setLines((ls) => ls.map((x, j) => (j === i ? { ...x, amount: e.target.value } : x)))}
                />
                <select
                  aria-label={t("budget.tx.category")}
                  value={l.category}
                  onChange={(e) => setLines((ls) => ls.map((x, j) => (j === i ? { ...x, category: e.target.value } : x)))}
                >
                  <option value="">{t("budget.tx.noCategory")}</option>
                  <CategoryOptions groups={groups} />
                </select>
                <input
                  aria-label={t("budget.tx.notes")}
                  placeholder={t("budget.tx.notes")}
                  value={l.notes}
                  onChange={(e) => setLines((ls) => ls.map((x, j) => (j === i ? { ...x, notes: e.target.value } : x)))}
                />
                <Button variant="ghost" onClick={() => setLines((ls) => ls.filter((_, j) => j !== i))}>
                  ✕
                </Button>
              </div>
            ))}
            <div className="budget-row">
              <Button onClick={() => setLines((ls) => [...ls, { amount: left > 0 ? amountInput(left) : "", category: "", notes: "" }])}>{t("budget.tx.splitAdd")}</Button>
              <span className={left === 0 ? "muted" : "budget-neg"}>{t("budget.tx.splitLeft", { amount: money(left, cur) })}</span>
            </div>
          </div>
        )}
        <Field label={t("budget.tx.notes")}>{(p) => <input {...p} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={5000} />}</Field>
        <label className="budget-check">
          <input type="checkbox" checked={cleared} onChange={(e) => setCleared(e.target.checked)} disabled={!!tx?.reconciled} />
          {tx?.reconciled ? t("budget.tx.reconciled") : t("budget.tx.cleared")}
        </label>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="budget-row">
          <Button type="submit" variant="primary" busy={busy}>
            {t("budget.save")}
          </Button>
          {tx && (
            <Button variant="danger" onClick={() => void remove()}>
              {t("budget.tx.remove")}
            </Button>
          )}
        </div>
      </form>
    </Dialog>
  );
}

interface Preview {
  headers: string[];
  rows: string[][];
  count: number;
  guess: Record<string, number>;
  order: "dmy" | "mdy" | "";
}

const COLS = ["date", "amount", "inflow", "outflow", "sign", "payee", "notes", "category"] as const;

function ImportDialog({ data, account, onClose }: { data: BookData; account: Account; onClose(done: boolean): void }): JSX.Element {
  const [text, setText] = useState<string | null>(null);
  const [csv, setCsv] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [order, setOrder] = useState("");
  const [cleared, setCleared] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function pick(file: File | undefined) {
    setError(null);
    setPreview(null);
    if (!file) return;
    const body = await file.text();
    setText(body);
    const head = body.trimStart().slice(0, 200).toUpperCase();
    const isCsv = !/\.(ofx|qfx|qif|xml)$/i.test(file.name) && !head.startsWith("OFXHEADER") && !head.startsWith("<?XML") && !head.startsWith("<OFX") && !head.startsWith("!TYPE");
    setCsv(isCsv);
    if (!isCsv) return;
    try {
      const p = await send<Preview>("POST", bookUrl(data.book.id, "/import/preview"), { text: body });
      setPreview(p);
      setOrder(p.order);
      setMapping(Object.fromEntries(Object.entries(p.guess).map(([k, v]) => [k, String(v)])));
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function run() {
    if (!text) return;
    setBusy(true);
    setError(null);
    try {
      const r = await send<{ added: number; skipped: number }>("POST", bookUrl(data.book.id, `/accounts/${account.id}/import`), {
        text,
        format: csv ? "csv" : "auto",
        mapping: csv ? Object.fromEntries(COLS.map((c) => [c, mapping[c] ? Number(mapping[c]) : null])) : null,
        order: csv ? order : "",
        cleared,
      });
      toast(t("budget.import.done", { added: r.added, skipped: r.skipped }));
      onClose(true);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <Dialog title={`${t("budget.import.title")} · ${account.name}`} onClose={() => onClose(false)} size="l">
      <div className="budget-form">
        <Field label={t("budget.import.file")} hint={t("budget.import.help")}>
          {(p) => <input {...p} type="file" accept=".csv,.txt,.ofx,.qfx,.qif,.xml" onChange={(e) => void pick(e.target.files?.[0])} data-autofocus />}
        </Field>
        {preview && (
          <>
            <h3>{t("budget.import.columns")}</h3>
            <div className="budget-grid">
              {COLS.map((c) => (
                <Field key={c} label={t(`budget.import.col.${c}`)}>
                  {(p) => (
                    <select {...p} value={mapping[c] ?? ""} onChange={(e) => setMapping((m) => ({ ...m, [c]: e.target.value }))}>
                      <option value="">{t("budget.import.none")}</option>
                      {preview.headers.map((h, i) => (
                        <option key={i} value={String(i)}>
                          {h || `#${i + 1}`}
                        </option>
                      ))}
                    </select>
                  )}
                </Field>
              ))}
              <Field label={t("budget.import.order")}>
                {(p) => (
                  <select {...p} value={order} onChange={(e) => setOrder(e.target.value)}>
                    <option value="dmy">{t("budget.import.orderDmy")}</option>
                    <option value="mdy">{t("budget.import.orderMdy")}</option>
                  </select>
                )}
              </Field>
            </div>
            <p className="muted">{t("budget.import.rows", { n: preview.count })}</p>
            <div className="budget-table-wrap">
              <table className="budget-table budget-preview">
                <thead>
                  <tr>
                    {preview.headers.map((h, i) => (
                      <th key={i} scope="col">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {preview.rows.map((r, i) => (
                    <tr key={i}>
                      {preview.headers.map((_, j) => (
                        <td key={j}>{r[j] ?? ""}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
        <label className="budget-check">
          <input type="checkbox" checked={cleared} onChange={(e) => setCleared(e.target.checked)} />
          {t("budget.import.cleared")}
        </label>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="budget-row">
          <Button variant="primary" disabled={!text} busy={busy} onClick={() => void run()}>
            {t("budget.import.run")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

function ReconcileDialog({ data, account, onClose }: { data: BookData; account: Account; onClose(done: boolean): void }): JSX.Element {
  const [balance, setBalance] = useState(amountInput(account.cleared));
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const v = parseAmount(balance);
    if (v === null) {
      setError(t("budget.month.invalidAmount"));
      return;
    }
    try {
      const r = await send<{ adjustment: number; reconciled: number }>("POST", bookUrl(data.book.id, `/accounts/${account.id}/reconcile`), { balance: v });
      toast(
        r.adjustment
          ? t("budget.reconcile.adjusted", { amount: money(r.adjustment, data.book.currency), n: r.reconciled })
          : t("budget.reconcile.ok", { n: r.reconciled }),
      );
      onClose(true);
    } catch (err) {
      setError(errorText(err));
    }
  }

  return (
    <Dialog title={`${t("budget.reconcile.title")} · ${account.name}`} onClose={() => onClose(false)} size="s">
      <form className="budget-form" onSubmit={(e) => void submit(e)}>
        <Field label={t("budget.reconcile.balance")} hint={t("budget.reconcile.help")} error={error}>
          {(p) => <input {...p} inputMode="decimal" value={balance} onChange={(e) => setBalance(e.target.value)} data-autofocus required />}
        </Field>
        <div className="budget-row">
          <Button type="submit" variant="primary">
            {t("budget.reconcile.run")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Een rekening toevoegen (account null) of wijzigen. onClose: de id, "" na verwijderen, null. */
function AccountDialog({ data, account, onClose }: { data: BookData; account: Account | null; onClose(id: string | null): void }): JSX.Element {
  const [name, setName] = useState(account?.name ?? "");
  const [kind, setKind] = useState<string>(account?.kind ?? "checking");
  const [onBudget, setOnBudget] = useState(account?.on_budget ?? true);
  const [closed, setClosed] = useState(account?.closed ?? false);
  const [notes, setNotes] = useState(account?.notes ?? "");
  const [start, setStart] = useState("");
  const [startDate, setStartDate] = useState(today());
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      if (!account) {
        const balance = parseAmount(start);
        if (balance === null) {
          setError(t("budget.month.invalidAmount"));
          return;
        }
        const a = await send<Account>("POST", bookUrl(data.book.id, "/accounts"), { name: name.trim(), kind, on_budget: onBudget, balance, date: startDate });
        onClose(a.id);
      } else {
        await send("PATCH", bookUrl(data.book.id, `/accounts/${account.id}`), { name: name.trim(), kind, on_budget: onBudget, closed, notes });
        onClose(account.id);
      }
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function remove() {
    if (!account) return;
    const ok = await confirm({
      title: t("budget.accounts.remove"),
      message: t("budget.accounts.removeText", { name: account.name }),
      confirm: t("budget.accounts.remove"),
      danger: true,
      typeToConfirm: account.name,
    });
    if (!ok) return;
    await send("DELETE", bookUrl(data.book.id, `/accounts/${account.id}`)).then(
      () => onClose(""),
      (err) => setError(errorText(err)),
    );
  }

  return (
    <Dialog title={account ? t("budget.accounts.edit") : t("budget.accounts.add")} onClose={() => onClose(null)}>
      <form className="budget-form" onSubmit={(e) => void submit(e)}>
        <Field label={t("budget.accounts.name")}>{(p) => <input {...p} value={name} onChange={(e) => setName(e.target.value)} required maxLength={200} data-autofocus />}</Field>
        <Field label={t("budget.accounts.kind")}>
          {(p) => (
            <select {...p} value={kind} onChange={(e) => setKind(e.target.value)}>
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(`budget.accounts.kinds.${kindKey(k)}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <label className="budget-check">
          <input type="checkbox" checked={onBudget} onChange={(e) => setOnBudget(e.target.checked)} />
          {t("budget.accounts.onBudgetLabel")}
        </label>
        <small className="muted">{t("budget.accounts.budgetHelp")}</small>
        {!account ? (
          <div className="budget-row">
            <Field label={t("budget.accounts.start")}>{(p) => <input {...p} inputMode="decimal" value={start} onChange={(e) => setStart(e.target.value)} placeholder="0" />}</Field>
            <Field label={t("budget.accounts.startDate")}>{(p) => <input {...p} type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} required />}</Field>
          </div>
        ) : (
          <>
            <label className="budget-check">
              <input type="checkbox" checked={closed} onChange={(e) => setClosed(e.target.checked)} />
              {t("budget.accounts.closeAccount")}
            </label>
            <Field label={t("budget.accounts.notes")}>{(p) => <textarea {...p} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={5000} />}</Field>
          </>
        )}
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="budget-row">
          <Button type="submit" variant="primary">
            {t("budget.save")}
          </Button>
          {account && (
            <Button variant="danger" onClick={() => void remove()}>
              {t("budget.accounts.remove")}
            </Button>
          )}
        </div>
      </form>
    </Dialog>
  );
}
