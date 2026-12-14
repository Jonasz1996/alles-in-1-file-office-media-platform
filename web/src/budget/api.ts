// Budget (plugin budget, docs/budget.md): de types en adressen van de API, bedragen (altijd in
// centen, uitgaven negatief) en maanden ("2026-12").

import { api } from "../api";
import { locale } from "../i18n";

export const B = "/api/v1/budget";

export interface Book {
  id: string;
  name: string;
  currency: string;
  owner: boolean;
  members: { id: string; email: string; name: string }[];
  source: string | null;
}

export type AccountKind = "checking" | "savings" | "credit" | "cash" | "investment" | "mortgage" | "debt" | "other";
export const KINDS: readonly AccountKind[] = ["checking", "savings", "credit", "cash", "investment", "mortgage", "debt", "other"];
/** De sleutel in budget.accounts.kinds ("other" kan geen sleutel zijn: dat is een meervoud). */
export function kindKey(k: string): "checking" | "savings" | "credit" | "cash" | "investment" | "mortgage" | "debt" | "overig" {
  return (KINDS as readonly string[]).includes(k) && k !== "other" ? (k as "checking") : "overig";
}

export interface Account {
  id: string;
  name: string;
  kind: AccountKind;
  on_budget: boolean;
  closed: boolean;
  notes: string;
  sort: number;
  balance: number;
  cleared: number;
  uncleared: number;
}

export interface Goal {
  type: "monthly" | "target";
  amount: number;
  by?: string;
}

export interface Category {
  id: string;
  name: string;
  hidden: boolean;
  rollover: boolean;
  goal: Goal | null;
  notes: string;
  sort: number;
}

export interface Group {
  id: string;
  name: string;
  is_income: boolean;
  hidden: boolean;
  sort: number;
  categories: Category[];
}

export interface MonthRow {
  id: string;
  name: string;
  hidden: boolean;
  rollover: boolean;
  goal: Goal | null;
  budgeted: number;
  activity: number;
  balance: number;
  carry: number;
  goal_need: number | null;
}

export interface MonthGroup {
  id: string;
  name: string;
  is_income: boolean;
  hidden: boolean;
  budgeted: number;
  activity: number;
  balance: number;
  categories: MonthRow[];
}

export interface Planned {
  schedule_id: string;
  name: string;
  date: string;
  amount: number;
}

export interface MonthSheet {
  month: string;
  to_budget: number;
  income: number;
  budgeted: number;
  activity: number;
  overspent_prev: number;
  hold: number;
  uncategorized: { amount: number; count: number };
  groups: MonthGroup[];
  planned?: Planned[];
}

export interface Tx {
  id: string;
  account_id: string;
  date: string;
  amount: number;
  payee: string | null;
  category_id: string | null;
  notes: string;
  cleared: boolean;
  reconciled: boolean;
  is_parent: boolean;
  parent_id: string | null;
  transfer_account_id: string | null;
  schedule_id: string | null;
  splits: Tx[];
  balance?: number;
}

export interface Payee {
  id: string;
  name: string;
  category_id: string | null;
  count: number;
}

export type CondField = "payee" | "notes" | "amount";
export type CondOp = "is" | "contains" | "starts" | "gt" | "lt";
export type ActField = "category" | "payee" | "notes";

export interface Rule {
  id: string;
  conditions: { field: CondField; op: CondOp; value: string | number }[];
  actions: { field: ActField; value: string }[];
  sort: number;
}

export type Unit = "day" | "week" | "month" | "year";

export interface Schedule {
  id: string;
  name: string;
  account_id: string;
  payee_id: string | null;
  payee?: string;
  category_id: string | null;
  amount: number;
  next_date: string;
  every: number;
  unit: Unit;
  auto: boolean;
  active: boolean;
  notes: string;
}

export interface Report {
  from: string;
  to: string;
  net_worth: { month: string; assets: number; debts: number; total: number }[];
  cash_flow: { month: string; income: number; expense: number }[];
  spending: { category_id: string; name: string; group: string; amount: number }[];
  income: { category_id: string; name: string; group: string; amount: number }[];
}

/** Het adres van een boek, met wat erachter komt. */
export function bookUrl(book: string, rest = ""): string {
  return `${B}/books/${encodeURIComponent(book)}${rest}`;
}

export function get<T>(path: string): Promise<T> {
  return api.request<T>("GET", path);
}

export function send<T>(method: "POST" | "PUT" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<T> {
  return api.request<T>(method, path, body);
}

// --- bedragen -------------------------------------------------------------------------------

const formats = new Map<string, Intl.NumberFormat>();

/** 123456 (centen) → "€ 1.234,56" (nl) of "€1,234.56" (en). */
export function money(cents: number, currency = "EUR", signDisplay: "auto" | "exceptZero" = "auto"): string {
  const key = `${locale()}|${currency}|${signDisplay}`;
  let f = formats.get(key);
  if (!f) {
    try {
      f = new Intl.NumberFormat(locale() === "nl" ? "nl-BE" : "en-GB", { style: "currency", currency, signDisplay });
    } catch {
      f = new Intl.NumberFormat(locale() === "nl" ? "nl-BE" : "en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay });
    }
    formats.set(key, f);
  }
  return f.format(cents / 100);
}

/** Een bedrag zoals het in een invoerveld staat: 123456 → "1234,56" (nl), "1234.56" (en). */
export function amountInput(cents: number): string {
  const text = (Math.abs(cents) / 100).toFixed(2);
  return `${cents < 0 ? "-" : ""}${locale() === "nl" ? text.replace(".", ",") : text}`;
}

function oneAmount(raw: string): number | null {
  let s = raw.replace(/[\s€$£]|EUR/gi, "");
  if (!s) return null;
  const neg = s.startsWith("-") || (s.startsWith("(") && s.endsWith(")"));
  s = s.replace(/^[-+(]+|\)$/g, "");
  const comma = s.lastIndexOf(",");
  const dot = s.lastIndexOf(".");
  if (comma >= 0 && dot >= 0) {
    // Het laatste teken is de komma van de decimalen, het andere scheidt duizendtallen
    s = comma > dot ? s.replace(/\./g, "").replace(",", ".") : s.replace(/,/g, "");
  } else if (comma >= 0) {
    s = s.split(",").length > 2 ? s.replace(/,/g, "") : s.replace(",", ".");
  } else if (dot >= 0 && (s.split(".").length > 2 || /^\d{1,3}\.\d{3}$/.test(s))) {
    // "1.234" en "1.234.567": duizendtallen (zoals je in België schrijft)
    s = s.replace(/\./g, "");
  }
  if (!/^\d*\.?\d*$/.test(s) || s === "" || s === ".") return null;
  const v = Math.round(Number(s) * 100);
  return Number.isFinite(v) ? (neg ? -v : v) : null;
}

/** "12,50" → 1250; "-1.234,56" → -123456; ook optellen en aftrekken: "100+25,5" → 12550. */
export function parseAmount(text: string): number | null {
  const s = text.trim();
  if (!s) return 0;
  const parts = s.match(/[+-]?[^+-]+/g);
  if (!parts) return null;
  let total = 0;
  for (const p of parts) {
    const v = oneAmount(p);
    if (v === null) return null;
    total += v;
  }
  return total;
}

// --- maanden en datums ----------------------------------------------------------------------

export function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function thisMonth(): string {
  return today().slice(0, 7);
}

export function addMonths(month: string, n: number): string {
  const [y, m] = month.split("-").map(Number);
  const i = y * 12 + (m - 1) + n;
  return `${Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, "0")}`;
}

const monthFormats = new Map<string, Intl.DateTimeFormat>();

/** "2026-12" → "december 2026" (long) of "dec. 2026" (short). */
export function monthLabel(month: string, style: "long" | "short" = "long"): string {
  const key = `${locale()}|${style}`;
  let f = monthFormats.get(key);
  if (!f) {
    f = new Intl.DateTimeFormat(locale() === "nl" ? "nl-BE" : "en-GB", { month: style, year: "numeric", timeZone: "UTC" });
    monthFormats.set(key, f);
  }
  const [y, m] = month.split("-").map(Number);
  return f.format(new Date(Date.UTC(y, m - 1, 1)));
}

/** Een datum "2026-12-07" als korte tekst, zonder tijdzone-verschuiving. */
export function dayLabel(day: string): string {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString(locale() === "nl" ? "nl-BE" : "en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

/** Alle categorieën (niet de inkomsten als `spendOnly`), per groep, voor een keuzelijst. */
export function categoryOptions(groups: readonly Group[], spendOnly = false): { group: string; items: Category[] }[] {
  return groups
    .filter((g) => !(spendOnly && g.is_income))
    .map((g) => ({ group: g.name, items: g.categories.filter((c) => !c.hidden) }))
    .filter((g) => g.items.length > 0);
}

export function categoryName(groups: readonly Group[], id: string | null): string {
  if (!id) return "";
  for (const g of groups) for (const c of g.categories) if (c.id === id) return c.name;
  return "";
}

/** Een bestand dat de API met het token geeft (een gewone link heeft dat niet), als download. */
export async function download(path: string, name: string): Promise<void> {
  const res = await api.rawRequest(path);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
