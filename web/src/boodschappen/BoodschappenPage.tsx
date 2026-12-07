// /boodschappen (plugin boodschappen, docs/boodschappen.md): gedeelde boodschappenlijsten per
// afdeling van de winkel. Wat een huisgenoot erop zet of afvinkt, komt live binnen (gebeurtenis
// boodschappen.changed); daarnaast elke 30 s opnieuw (een andere node van het cluster).
import { type FormEvent, type JSX, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type Person } from "../api";
import { useServerEvents } from "../events";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import { navigate, type RouteProps } from "../router";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm, prompt } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { type Detail, groupItems, type Item, type ListSummary, type Suggestion } from "./model";
import "./boodschappen.css";

const API = "/api/v1/boodschappen";

export default function BoodschappenPage({ params }: RouteProps): JSX.Element {
  const [lists, setLists] = useState<ListSummary[] | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sharing, setSharing] = useState(false);
  const current = params.id ?? lists?.[0]?.id ?? null;

  const loadLists = useCallback(() => {
    api.request<ListSummary[]>("GET", API).then(setLists, (e) => setError(errorText(e)));
  }, []);
  const loadDetail = useCallback(() => {
    if (!current) {
      setDetail(null);
      return;
    }
    api.request<Detail>("GET", `${API}/${current}`).then(
      (d) => {
        setDetail(d);
        setError(null);
      },
      (e) => setError(errorText(e)),
    );
  }, [current]);

  useEffect(loadLists, [loadLists]);
  useEffect(loadDetail, [loadDetail]);
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") loadDetail();
    }, 30_000);
    return () => window.clearInterval(timer);
  }, [loadDetail]);
  useServerEvents((e) => {
    if (e.type !== "boodschappen.changed") return;
    const id = e.data.list_id;
    loadLists();
    if (id === current) loadDetail();
  });

  async function newList(): Promise<void> {
    const name = await prompt({ title: t("boodschappen.newList"), label: t("boodschappen.listName"), confirm: t("boodschappen.create") });
    if (!name?.trim()) return;
    try {
      const l = await api.request<ListSummary>("POST", API, { name });
      loadLists();
      navigate(`/boodschappen/${l.id}`);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  return (
    <main className="wide shop-page">
      <PageTitle
        actions={
          <Button icon="list" onClick={() => void newList()}>
            {t("boodschappen.newList")}
          </Button>
        }
      >
        {t("boodschappen.title")}
      </PageTitle>
      {error && <p role="alert">{error}</p>}
      {lists === null && !error && <Spinner />}
      {lists && lists.length === 0 && (
        <EmptyState icon="list" title={t("boodschappen.noLists")}>
          <Button variant="primary" onClick={() => void newList()}>
            {t("boodschappen.newList")}
          </Button>
        </EmptyState>
      )}
      {lists && lists.length > 1 && (
        <nav className="shop-lists" aria-label={t("boodschappen.lists")}>
          {lists.map((l) => (
            <Link key={l.id} to={`/boodschappen/${l.id}`} className={l.id === current ? "btn primary" : "btn"}>
              {l.name}
              {l.open > 0 && <span className="shop-count">{l.open}</span>}
              {l.shared && <span className="muted"> · {t("boodschappen.shared")}</span>}
            </Link>
          ))}
        </nav>
      )}
      {detail && <ListView key={detail.list.id} detail={detail} reload={loadDetail} reloadLists={loadLists} onShare={() => setSharing(true)} />}
      {sharing && detail && <ShareDialog detail={detail} onClose={() => setSharing(false)} reload={loadDetail} />}
    </main>
  );
}

function ListView({ detail, reload, reloadLists, onShare }: { detail: Detail; reload(): void; reloadLists(): void; onShare(): void }): JSX.Element {
  const id = detail.list.id;
  const [text, setText] = useState("");
  const [items, setItems] = useState<Item[]>(detail.items);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [editing, setEditing] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => setItems(detail.items), [detail.items]);

  const loadSuggestions = useCallback(
    (q: string) => {
      api.request<Suggestion[]>("GET", `${API}/${id}/suggesties?${new URLSearchParams({ q: q.trim(), limit: "12" })}`).then(setSuggestions, () => setSuggestions([]));
    },
    [id],
  );
  useEffect(() => {
    const timer = window.setTimeout(() => loadSuggestions(text.includes("\n") ? "" : text), 200);
    return () => window.clearTimeout(timer);
  }, [text, loadSuggestions, detail.items]);

  const groups = useMemo(() => groupItems(items, detail.categories), [items, detail.categories]);
  const checked = items.filter((i) => i.checked);

  async function add(e?: FormEvent, value?: string): Promise<void> {
    e?.preventDefault();
    const what = (value ?? text).trim();
    if (!what) return;
    try {
      await api.request("POST", `${API}/${id}/items`, { text: what });
      if (value === undefined) setText("");
      reload();
      input.current?.focus();
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    }
  }

  async function patch(item: Item, body: Partial<Item>): Promise<void> {
    setItems((old) => old.map((x) => (x.id === item.id ? { ...x, ...body } : x)));
    try {
      await api.request("PATCH", `${API}/${id}/items/${item.id}`, body);
    } catch (err) {
      toast(errorText(err), { kind: "error" });
      reload();
    }
  }

  async function remove(item: Item): Promise<void> {
    setItems((old) => old.filter((x) => x.id !== item.id));
    await api.request("DELETE", `${API}/${id}/items/${item.id}`).catch((err) => toast(errorText(err), { kind: "error" }));
  }

  async function clear(): Promise<void> {
    await api.request("POST", `${API}/${id}/opruimen`).catch((err) => toast(errorText(err), { kind: "error" }));
    reload();
  }

  async function rename(): Promise<void> {
    const name = await prompt({ title: t("boodschappen.rename"), label: t("boodschappen.listName"), initial: detail.list.name, confirm: t("boodschappen.save") });
    if (!name?.trim()) return;
    await api.request("PATCH", `${API}/${id}`, { name }).catch((err) => toast(errorText(err), { kind: "error" }));
    reload();
    reloadLists();
  }

  async function drop(): Promise<void> {
    const owner = detail.list.owner;
    const ok = await confirm({
      title: owner ? t("boodschappen.deleteTitle", { name: detail.list.name }) : t("boodschappen.leaveTitle", { name: detail.list.name }),
      confirm: owner ? t("boodschappen.delete") : t("boodschappen.leave"),
      danger: true,
    });
    if (!ok) return;
    await api.request("DELETE", `${API}/${id}`).catch((err) => toast(errorText(err), { kind: "error" }));
    navigate("/boodschappen");
    reloadLists();
  }

  return (
    <section className="shop-list" aria-label={detail.list.name}>
      <header className="shop-head">
        <h2>{detail.list.name}</h2>
        <span className="muted">{detail.members.length > 1 ? t("boodschappen.with", { names: detail.members.map((m) => m.name).join(", ") }) : null}</span>
        <span className="spacer" />
        {detail.list.owner && (
          <Button icon="share" onClick={onShare}>
            {t("boodschappen.share")}
          </Button>
        )}
        {detail.list.owner && <IconButton icon="rename" label={t("boodschappen.rename")} onClick={() => void rename()} />}
        <IconButton icon="trash" label={detail.list.owner ? t("boodschappen.delete") : t("boodschappen.leave")} onClick={() => void drop()} />
      </header>
      <form className="shop-add" onSubmit={(e) => void add(e)}>
        <input
          ref={input}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onPaste={(e) => {
            const pasted = e.clipboardData.getData("text");
            if (pasted.includes("\n")) {
              e.preventDefault();
              void add(undefined, pasted);
            }
          }}
          placeholder={t("boodschappen.addPlaceholder")}
          aria-label={t("boodschappen.add")}
          autoComplete="off"
        />
        <Button type="submit" variant="primary">
          {t("boodschappen.add")}
        </Button>
      </form>
      {suggestions.length > 0 && (
        <div className="shop-suggest" aria-label={t("boodschappen.suggestions")}>
          {suggestions.map((s) => (
            <button key={s.name} type="button" className="shop-chip" onClick={() => void add(undefined, s.name)}>
              + {s.name}
            </button>
          ))}
        </div>
      )}
      {items.length === 0 && <p className="muted">{t("boodschappen.empty")}</p>}
      {groups.map((g) => (
        <section key={g.category} className="shop-group">
          <h3>{t(`boodschappen.cat.${g.category}` as "boodschappen.cat.overig")}</h3>
          <ul>
            {g.items.map((i) => (
              <Row key={i.id} item={i} categories={detail.categories} editing={editing === i.id} onEdit={(on) => setEditing(on ? i.id : null)} patch={patch} remove={remove} />
            ))}
          </ul>
        </section>
      ))}
      {checked.length > 0 && (
        <details className="shop-group shop-done" open={checked.length < 8}>
          <summary>
            {t("boodschappen.inCart", { n: checked.length })}
            <Button variant="ghost" onClick={() => void clear()}>
              {t("boodschappen.clear")}
            </Button>
          </summary>
          <ul>
            {checked.map((i) => (
              <Row key={i.id} item={i} categories={detail.categories} editing={false} onEdit={() => undefined} patch={patch} remove={remove} />
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function Row({
  item,
  categories,
  editing,
  onEdit,
  patch,
  remove,
}: {
  item: Item;
  categories: readonly string[];
  editing: boolean;
  onEdit(on: boolean): void;
  patch(item: Item, body: Partial<Item>): Promise<void>;
  remove(item: Item): Promise<void>;
}): JSX.Element {
  const [name, setName] = useState(item.name);
  const [amount, setAmount] = useState(item.amount);
  const [note, setNote] = useState(item.note);
  useEffect(() => {
    setName(item.name);
    setAmount(item.amount);
    setNote(item.note);
  }, [item.name, item.amount, item.note]);

  if (editing) {
    return (
      <li className="shop-item shop-editing">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void patch(item, { name: name.trim() || item.name, amount, note });
            onEdit(false);
          }}
        >
          <input className="shop-amount" value={amount} onChange={(e) => setAmount(e.target.value)} aria-label={t("boodschappen.amount")} placeholder={t("boodschappen.amount")} />
          <input value={name} onChange={(e) => setName(e.target.value)} aria-label={t("boodschappen.name")} />
          <input value={note} onChange={(e) => setNote(e.target.value)} aria-label={t("boodschappen.note")} placeholder={t("boodschappen.note")} />
          <select value={item.category} onChange={(e) => void patch(item, { category: e.target.value })} aria-label={t("boodschappen.category")}>
            {categories.map((c) => (
              <option key={c} value={c}>
                {t(`boodschappen.cat.${c}` as "boodschappen.cat.overig")}
              </option>
            ))}
          </select>
          <Button type="submit" variant="primary">
            {t("boodschappen.save")}
          </Button>
          <IconButton icon="trash" label={t("boodschappen.remove")} onClick={() => void remove(item)} />
        </form>
      </li>
    );
  }
  return (
    <li className={item.checked ? "shop-item shop-checked" : "shop-item"}>
      <label>
        <input type="checkbox" checked={item.checked} onChange={(e) => void patch(item, { checked: e.target.checked })} />
        {item.amount && <span className="shop-amount">{item.amount}</span>}
        <span className="shop-name">{item.name}</span>
        {item.note && <span className="muted shop-note">{item.note}</span>}
        {item.recipe && <span className="muted shop-note">({item.recipe})</span>}
      </label>
      {!item.checked && <IconButton icon="rename" label={t("boodschappen.edit", { name: item.name })} onClick={() => onEdit(true)} />}
    </li>
  );
}

function ShareDialog({ detail, onClose, reload }: { detail: Detail; onClose(): void; reload(): void }): JSX.Element {
  const [q, setQ] = useState("");
  const [found, setFound] = useState<Person[]>([]);
  const id = detail.list.id;
  const memberIds = new Set(detail.members.map((m) => m.id));

  useEffect(() => {
    const text = q.trim();
    if (text.length < 1) {
      setFound([]);
      return;
    }
    const timer = window.setTimeout(() => {
      api.directory(text).then((d) => setFound(d.users), () => setFound([]));
    }, 200);
    return () => window.clearTimeout(timer);
  }, [q]);

  async function addPerson(p: Person): Promise<void> {
    try {
      await api.request("POST", `${API}/${id}/leden`, { user_ids: [p.id] });
      setQ("");
      reload();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function removePerson(userId: string): Promise<void> {
    await api.request("DELETE", `${API}/${id}/leden/${userId}`).catch((e) => toast(errorText(e), { kind: "error" }));
    reload();
  }

  return (
    <Dialog title={t("boodschappen.shareTitle", { name: detail.list.name })} onClose={onClose} actions={<Button onClick={onClose}>{t("boodschappen.close")}</Button>}>
      <p className="muted">{t("boodschappen.shareIntro")}</p>
      <ul className="shop-members">
        {detail.members.map((m) => (
          <li key={m.id}>
            {m.name} {m.owner && <span className="muted">({t("boodschappen.owner")})</span>}
            {!m.owner && <IconButton icon="close" label={t("boodschappen.removeMember", { name: m.name })} onClick={() => void removePerson(m.id)} />}
          </li>
        ))}
      </ul>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("boodschappen.findPerson")} aria-label={t("boodschappen.findPerson")} autoComplete="off" />
      <ul className="shop-found">
        {found
          .filter((p) => !memberIds.has(p.id))
          .map((p) => (
            <li key={p.id}>
              <button type="button" className="btn" onClick={() => void addPerson(p)}>
                + {p.display_name} <span className="muted">{p.email}</span>
              </button>
            </li>
          ))}
      </ul>
    </Dialog>
  );
}
