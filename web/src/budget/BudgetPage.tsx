// /budget (plugin budget, docs/budget.md): een envelopbudget zoals Actual Budget. Deze pagina
// kiest het boek (budget) en toont de tabbladen: Maand (de enveloppen), Rekeningen (met de
// transacties), Rapporten, Vaste transacties, Regels en Instellingen. Rekeningen, categorieën en
// begunstigden laadt ze hier één keer en geeft ze door; elke wijziging laadt ze opnieuw.

import { type JSX, useCallback, useEffect, useState } from "react";
import { errorText, t } from "../i18n";
import type { RouteProps } from "../router";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { toast } from "../ui/toast";
import { Accounts } from "./Accounts";
import { type Account, B, type Book, bookUrl, get, type Group, type Payee } from "./api";
import { MonthView } from "./MonthView";
import { NewBookDialog } from "./NewBook";
import { Reports } from "./Reports";
import { Rules, Settings } from "./Settings";
import { Schedules } from "./Schedules";
import "./budget.css";

const TABS = ["", "rekeningen", "rapporten", "vast", "regels", "instellingen"] as const;
type Tab = (typeof TABS)[number];
const TAB_LABEL = {
  "": "month",
  rekeningen: "accounts",
  rapporten: "reports",
  vast: "schedules",
  regels: "rules",
  instellingen: "settings",
} as const;
const KEY = "budget.book";

/** Wat elk tabblad van het boek nodig heeft. */
export interface BookData {
  book: Book;
  accounts: Account[];
  groups: Group[];
  payees: Payee[];
  /** Rekeningen, categorieën en begunstigden opnieuw laden (na een wijziging). */
  reload(): void;
}

export default function BudgetPage({ params }: RouteProps): JSX.Element {
  const raw = params.tab ?? "";
  const tab: Tab = (TABS as readonly string[]).includes(raw) ? (raw as Tab) : "";
  const [books, setBooks] = useState<Book[] | null>(null);
  const [current, setCurrent] = useState<string | null>(() => localStorage.getItem(KEY));
  const [adding, setAdding] = useState(false);

  const loadBooks = useCallback(() => {
    get<{ items: Book[] }>(`${B}/books`).then(
      (r) => setBooks(r.items),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, []);
  useEffect(loadBooks, [loadBooks]);

  const book = books?.find((b) => b.id === current) ?? books?.[0] ?? null;

  function choose(id: string) {
    localStorage.setItem(KEY, id);
    setCurrent(id);
  }

  if (!books) return <Spinner />;
  return (
    <main className="wide budget-page">
      <PageTitle
        actions={
          <span className="budget-actions">
            {books.length > 1 && book && (
              <select aria-label={t("budget.books.pick")} value={book.id} onChange={(e) => choose(e.target.value)}>
                {books.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            )}
            <Button onClick={() => setAdding(true)}>{t("budget.books.add")}</Button>
          </span>
        }
      >
        {book && books.length > 1 ? `${t("budget.title")} · ${book.name}` : t("budget.title")}
      </PageTitle>
      {!book ? (
        <EmptyState
          title={t("budget.books.emptyTitle")}
          action={<Button variant="primary" onClick={() => setAdding(true)}>{t("budget.books.add")}</Button>}
        >
          {t("budget.books.emptyText")}
        </EmptyState>
      ) : (
        <BookView
          key={book.id}
          book={book}
          tab={tab}
          id={params.id ?? null}
          onBookChanged={loadBooks}
          onBookAdded={(id) => {
            choose(id);
            loadBooks();
          }}
          onBookRemoved={() => {
            localStorage.removeItem(KEY);
            setCurrent(null);
            loadBooks();
          }}
        />
      )}
      {adding && (
        <NewBookDialog
          first={books.length === 0}
          onClose={(made) => {
            setAdding(false);
            if (made) {
              choose(made);
              loadBooks();
            }
          }}
        />
      )}
    </main>
  );
}

function BookView({
  book,
  tab,
  id,
  onBookChanged,
  onBookAdded,
  onBookRemoved,
}: {
  book: Book;
  tab: Tab;
  id: string | null;
  onBookChanged(): void;
  onBookAdded(id: string): void;
  onBookRemoved(): void;
}): JSX.Element {
  const [accounts, setAccounts] = useState<Account[] | null>(null);
  const [groups, setGroups] = useState<Group[] | null>(null);
  const [payees, setPayees] = useState<Payee[]>([]);
  const reload = useCallback(() => {
    Promise.all([
      get<{ items: Account[] }>(bookUrl(book.id, "/accounts")),
      get<{ groups: Group[] }>(bookUrl(book.id, "/categories")),
      get<{ items: Payee[] }>(bookUrl(book.id, "/payees")),
    ]).then(
      ([a, c, p]) => {
        setAccounts(a.items);
        setGroups(c.groups);
        setPayees(p.items);
      },
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, [book.id]);
  useEffect(reload, [reload]);

  if (!accounts || !groups) return <Spinner />;
  const data: BookData = { book, accounts, groups, payees, reload };
  return (
    <>
      <Tabs
        label={t("budget.title")}
        current={tab}
        tabs={TABS.map((x) => ({ id: x, label: t(`budget.tabs.${TAB_LABEL[x]}`), href: x ? `/budget/${x}` : "/budget" }))}
      />
      {tab === "" && <MonthView data={data} />}
      {tab === "rekeningen" && <Accounts data={data} current={id} />}
      {tab === "rapporten" && <Reports data={data} />}
      {tab === "vast" && <Schedules data={data} />}
      {tab === "regels" && <Rules data={data} />}
      {tab === "instellingen" && <Settings data={data} onBookChanged={onBookChanged} onBookAdded={onBookAdded} onBookRemoved={onBookRemoved} />}
    </>
  );
}
