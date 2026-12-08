// /gesprekken (plugin gesprekken, docs/gesprekken.md): chatten en bellen zoals met WhatsApp,
// Messenger of Nextcloud Talk. Links de gesprekken (nieuwste bovenaan, met het aantal
// ongelezen), rechts het open gesprek: berichten met vinkjes (verzonden, ontvangen, gelezen),
// een bestand uit Bestanden of van dit toestel delen, bellen met of zonder video. Op een gsm
// alleen de lijst of het gesprek. Live via de stroom (chat.*); na een nieuwe verbinding haalt
// de pagina op wat ze miste.

import {
  type FormEvent,
  type JSX,
  type KeyboardEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import {
  api,
  type FileNode,
  type Person as DirPerson,
  type Preview,
} from "../api";
import { useCurrentUser } from "../currentUser";
import { useServerEvents } from "../events";
import { FolderPicker } from "../FolderPicker";
import { errorText, fmt, fold, t } from "../i18n";
import { nodeHref } from "../links";
import { navigate, type RouteProps } from "../router";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm, prompt } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { chat, type Message, type Room, uploadToChatFolder } from "./api";
import * as calls from "./callStore";
import { duration } from "./callStore";
import { CallIcon } from "./icons";
import "./gesprekken.css";

const TYPING_MS = 6000;

function fail(e: unknown): void {
  toast(errorText(e), { kind: "error" });
}

function dayOf(iso: string): string {
  return new Date(iso).toDateString();
}

function shortWhen(iso: string): string {
  const d = new Date(iso);
  return d.toDateString() === new Date().toDateString()
    ? fmt.time(d)
    : fmt.date(d, "short");
}

/** Wat de lijst onder de naam van een gesprek toont. */
function lastLine(room: Room, me: string): string {
  const m = room.last;
  if (!m) return t("gesprekken.empty");
  return (
    (m.user_id === me
      ? t("gesprekken.youPrefix")
      : room.kind === "group" && m.name
        ? `${m.name}: `
        : "") + summary(m)
  );
}

function summary(m: Message): string {
  if (m.deleted) return t("gesprekken.deleted");
  if (m.kind === "file") return `📎 ${m.file?.name ?? ""}`;
  if (m.kind === "call") return callLine(m);
  if (m.kind === "system") return systemLine(m);
  return m.body;
}

function callLine(m: Message): string {
  const video = m.meta.media === "video";
  if (m.meta.missed)
    return video ? t("gesprekken.missedVideo") : t("gesprekken.missedAudio");
  const d = duration(Number(m.meta.duration ?? 0));
  return video
    ? t("gesprekken.videoCall", { duration: d })
    : t("gesprekken.audioCall", { duration: d });
}

function systemLine(m: Message): string {
  const who = m.name;
  const list = Array.isArray(m.meta.names)
    ? (m.meta.names as string[]).join(", ")
    : "";
  switch (m.meta.event) {
    case "added":
      return t("gesprekken.sys.added", { who, names: list });
    case "removed":
      return t("gesprekken.sys.removed", { who, names: list });
    case "left":
      return t("gesprekken.sys.left", { names: list });
    case "renamed":
      return t("gesprekken.sys.renamed", {
        who,
        title: String(m.meta.title ?? ""),
      });
    default:
      return "";
  }
}

export default function GesprekkenPage({ params }: RouteProps): JSX.Element {
  const me = useCurrentUser()?.id ?? "";
  const current = params.id ?? null;
  const [rooms, setRooms] = useState<Room[] | null>(null);
  const [filter, setFilter] = useState("");
  const [creating, setCreating] = useState(false);

  const load = useCallback(() => {
    chat.rooms().then((list) => {
      setRooms(list);
      const named: Record<string, string> = {};
      for (const r of list)
        for (const m of r.members) named[m.id] = m.display_name;
      calls.setNames(named);
    }, fail);
  }, []);
  useEffect(load, [load]);

  useServerEvents((e) => {
    if (
      e.type === "connected" ||
      e.type === "chat.room" ||
      e.type === "chat.message" ||
      e.type === "chat.changed"
    )
      load();
    else if (e.type === "chat.read") load();
    else if (
      e.type.startsWith("call.") &&
      (e.type === "call.ring" || e.type === "call.ended")
    )
      load();
  });

  const shown = useMemo(() => {
    const q = fold(filter.trim());
    return (rooms ?? []).filter((r) => !q || fold(r.title).includes(q));
  }, [rooms, filter]);
  const room = rooms?.find((r) => r.id === current) ?? null;

  return (
    <main className={`wide chat-page${current ? " has-room" : ""}`}>
      <aside className="chat-list" aria-label={t("gesprekken.list")}>
        <PageTitle
          actions={
            <Button variant="primary" onClick={() => setCreating(true)}>
              {t("gesprekken.new")}
            </Button>
          }
        >
          {t("gesprekken.title")}
        </PageTitle>
        <input
          type="search"
          className="chat-search"
          placeholder={t("gesprekken.search")}
          aria-label={t("gesprekken.search")}
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
        {rooms === null ? (
          <Spinner />
        ) : rooms.length === 0 ? (
          <EmptyState title={t("gesprekken.none")}>
            {t("gesprekken.noneText")}
          </EmptyState>
        ) : (
          <ul>
            {shown.map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  className={r.id === current ? "current" : undefined}
                  aria-current={r.id === current ? "page" : undefined}
                  onClick={() => navigate(`/gesprekken/${r.id}`)}
                >
                  <span className="chat-avatar" aria-hidden="true">
                    {r.kind === "group" ? (
                      <CallIcon name="people" size={18} />
                    ) : (
                      r.title.slice(0, 1).toUpperCase()
                    )}
                  </span>
                  <span className="chat-list-text">
                    <span className="chat-list-top">
                      <strong>{r.title}</strong>
                      {r.last && (
                        <time className="muted">{shortWhen(r.last.at)}</time>
                      )}
                    </span>
                    <span className="chat-list-bottom">
                      <span className="muted">
                        {r.call ? t("gesprekken.callBusy") : lastLine(r, me)}
                      </span>
                      {r.muted && (
                        <span
                          aria-label={t("gesprekken.muted")}
                          title={t("gesprekken.muted")}
                        >
                          🔕
                        </span>
                      )}
                      {r.unread > 0 && (
                        <span
                          className="chat-badge"
                          aria-label={t("gesprekken.unread", { n: r.unread })}
                        >
                          {r.unread}
                        </span>
                      )}
                    </span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </aside>
      <section
        className="chat-room"
        aria-label={room?.title ?? t("gesprekken.title")}
      >
        {room ? (
          <Conversation key={room.id} room={room} me={me} onChanged={load} />
        ) : current && rooms ? (
          <EmptyState title={t("gesprekken.notFound")}>{""}</EmptyState>
        ) : (
          <div className="chat-pick muted">{t("gesprekken.pick")}</div>
        )}
      </section>
      {creating && (
        <PeopleDialog
          title={t("gesprekken.new")}
          action={t("gesprekken.start")}
          withTitle
          onClose={() => setCreating(false)}
          onPick={async (ids, title) => {
            const r = await chat.create(ids, title);
            setCreating(false);
            load();
            navigate(`/gesprekken/${r.id}`);
          }}
        />
      )}
    </main>
  );
}

// --- het open gesprek ----------------------------------------------------------------------

function Conversation({
  room,
  me,
  onChanged,
}: {
  room: Room;
  me: string;
  onChanged: () => void;
}): JSX.Element {
  const [messages, setMessages] = useState<Message[] | null>(null);
  const [older, setOlder] = useState(false);
  const [typing, setTyping] = useState<
    Record<string, { name: string; until: number }>
  >({});
  const [settings, setSettings] = useState(false);
  const [editing, setEditing] = useState<Message | null>(null);
  const list = useRef<HTMLOListElement>(null);
  const stick = useRef(true);
  const call = useSyncExternalStore(calls.subscribe, calls.getState);

  const markRead = useCallback(
    (items: Message[]) => {
      const last = items[items.length - 1];
      if (!last || document.hidden) return;
      const mine = room.members.find((m) => m.id === me);
      if (mine && mine.read_id >= last.id) return;
      void chat.read(room.id, last.id).catch(() => {});
    },
    [room.id, room.members, me],
  );

  useEffect(() => {
    chat.messages(room.id).then((items) => {
      setMessages(items);
      setOlder(items.length === 50);
      markRead(items);
    }, fail);
    // markRead hangt af van room.members: niet opnieuw laden bij elk vinkje
  }, [room.id]);

  useEffect(() => {
    const onVisible = () => {
      if (!document.hidden && messages) markRead(messages);
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [messages, markRead]);

  // Naar onder scrollen bij nieuwe berichten, tenzij je zelf naar boven scrolde
  useEffect(() => {
    const el = list.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [messages]);

  useServerEvents((e) => {
    if (e.data.room_id !== room.id) return;
    if (e.type === "chat.message") {
      const m = e.data.message as unknown as Message;
      setMessages((old) => {
        if (!old || old.some((x) => x.id === m.id)) return old;
        const next = [...old, m];
        if (m.user_id !== me) {
          if (document.hidden)
            void chat.delivered(room.id, m.id).catch(() => {});
          else markRead(next);
        }
        return next;
      });
      const author = m.user_id;
      if (author)
        setTyping((old) => {
          const { [author]: _gone, ...rest } = old;
          return rest;
        });
    } else if (e.type === "chat.changed") {
      const m = e.data.message as unknown as Message;
      setMessages(
        (old) =>
          old?.map((x) =>
            x.id === m.id ? { ...x, ...m, file: m.deleted ? null : x.file } : x,
          ) ?? old,
      );
    } else if (e.type === "chat.typing") {
      const id = String(e.data.user_id);
      setTyping((old) => ({
        ...old,
        [id]: { name: String(e.data.name), until: Date.now() + TYPING_MS },
      }));
      setTimeout(() => setTyping((old) => ({ ...old })), TYPING_MS + 50);
    }
  });
  // Na een nieuwe verbinding: wat er intussen kwam
  useServerEvents((e) => {
    if (e.type !== "connected" || !messages?.length) return;
    chat
      .messages(room.id, { na: messages[messages.length - 1].id, limit: 200 })
      .then(
        (items) => {
          if (items.length)
            setMessages((old) => [
              ...(old ?? []),
              ...items.filter((m) => !old?.some((x) => x.id === m.id)),
            ]);
        },
        () => {},
      );
  });

  function loadOlder() {
    if (!messages?.length) return;
    stick.current = false;
    chat.messages(room.id, { voor: messages[0].id }).then((items) => {
      setMessages((old) => [...items, ...(old ?? [])]);
      setOlder(items.length === 50);
    }, fail);
  }

  const others = room.members.filter((m) => m.id !== me);
  const typers = Object.entries(typing)
    .filter(([, v]) => v.until > Date.now())
    .map(([, v]) => v.name);
  const inThisCall = call.roomId === room.id && call.phase !== "idle";

  function status(m: Message): "sent" | "delivered" | "read" {
    if (others.length && others.every((o) => o.read_id >= m.id)) return "read";
    if (others.length && others.every((o) => o.delivered_id >= m.id))
      return "delivered";
    return "sent";
  }

  function readers(m: Message): string {
    return others
      .filter((o) => o.read_id >= m.id)
      .map((o) => o.display_name)
      .join(", ");
  }

  async function startCall(kind: "audio" | "video") {
    // Loopt er al een oproep in dit gesprek, dan doet start() mee in plaats van opnieuw te bellen
    calls.setNames(
      Object.fromEntries(room.members.map((m) => [m.id, m.display_name])),
    );
    await calls.start(room.id, kind, room.title);
  }

  return (
    <>
      <header className="chat-head">
        <button
          type="button"
          className="chat-back"
          onClick={() => navigate("/gesprekken")}
          aria-label={t("gesprekken.back")}
        >
          ‹
        </button>
        <div className="chat-head-title">
          <h2>{room.title}</h2>
          <span className="muted">
            {typers.length
              ? t("gesprekken.typing", { names: typers.join(", ") })
              : room.kind === "group"
                ? room.members
                    .map((m) =>
                      m.id === me ? t("gesprekken.you") : m.display_name,
                    )
                    .join(", ")
                : ""}
          </span>
        </div>
        <div className="chat-head-actions">
          {room.call && !inThisCall ? (
            <Button
              variant="primary"
              onClick={() => void startCall(room.call!.media)}
            >
              {t("gesprekken.joinCall")}
            </Button>
          ) : (
            <>
              <button
                type="button"
                className="chat-icon-btn"
                disabled={call.phase !== "idle"}
                onClick={() => void startCall("audio")}
                aria-label={t("gesprekken.callAudio")}
                title={t("gesprekken.callAudio")}
              >
                <CallIcon name="phone" />
              </button>
              <button
                type="button"
                className="chat-icon-btn"
                disabled={call.phase !== "idle"}
                onClick={() => void startCall("video")}
                aria-label={t("gesprekken.callVideo")}
                title={t("gesprekken.callVideo")}
              >
                <CallIcon name="video" />
              </button>
            </>
          )}
          <button
            type="button"
            className="chat-icon-btn"
            onClick={() => setSettings(true)}
            aria-label={t("gesprekken.settings")}
            title={t("gesprekken.settings")}
          >
            ⋮
          </button>
        </div>
      </header>
      <ol
        className="chat-messages"
        ref={list}
        aria-live="polite"
        onScroll={(e) => {
          const el = e.currentTarget;
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
        }}
      >
        {older && (
          <li className="chat-older">
            <Button variant="link" onClick={loadOlder}>
              {t("gesprekken.older")}
            </Button>
          </li>
        )}
        {messages === null && <Spinner />}
        {messages?.map((m, i) => {
          const prev = messages[i - 1];
          const newDay = !prev || dayOf(prev.at) !== dayOf(m.at);
          const mine = m.user_id === me;
          const sameAuthor =
            prev &&
            prev.user_id === m.user_id &&
            !newDay &&
            prev.kind !== "system";
          return (
            <MessageItem
              key={m.id}
              m={m}
              mine={mine}
              newDay={newDay}
              showName={room.kind === "group" && !mine && !sameAuthor}
              status={mine ? status(m) : null}
              readers={room.kind === "group" && mine ? readers(m) : ""}
              onEdit={() => setEditing(m)}
              onDelete={async () => {
                if (
                  await confirm({
                    title: t("gesprekken.deleteTitle"),
                    message: t("gesprekken.deleteText"),
                    confirm: t("gesprekken.delete"),
                    danger: true,
                  })
                )
                  await chat.remove(room.id, m.id).catch(fail);
              }}
            />
          );
        })}
      </ol>
      <Composer
        room={room}
        editing={editing}
        onDoneEditing={() => setEditing(null)}
        onSent={(m) => {
          stick.current = true;
          setMessages((old) =>
            old && !old.some((x) => x.id === m.id) ? [...old, m] : old,
          );
        }}
      />
      {settings && (
        <RoomSettings
          room={room}
          me={me}
          onClose={() => setSettings(false)}
          onChanged={onChanged}
        />
      )}
    </>
  );
}

function MessageItem({
  m,
  mine,
  newDay,
  showName,
  status,
  readers,
  onEdit,
  onDelete,
}: {
  m: Message;
  mine: boolean;
  newDay: boolean;
  showName: boolean;
  status: "sent" | "delivered" | "read" | null;
  readers: string;
  onEdit: () => void;
  onDelete: () => void;
}): JSX.Element {
  const day = newDay ? (
    <div className="chat-day">
      <span>{fmt.date(m.at, "long")}</span>
    </div>
  ) : null;
  if (m.kind === "system" || m.kind === "call") {
    return (
      <li
        className={`chat-line ${m.kind}${m.kind === "call" && m.meta.missed ? " missed" : ""}`}
      >
        {day}
        <span>
          {m.kind === "call" ? (
            <CallIcon
              name={m.meta.media === "video" ? "video" : "phone"}
              size={14}
            />
          ) : null}{" "}
          {m.kind === "call" ? callLine(m) : systemLine(m)} ·{" "}
          <time>{fmt.time(m.at)}</time>
        </span>
      </li>
    );
  }
  const ticks = status === "sent" ? "✓" : status ? "✓✓" : "";
  const tickLabel =
    status === "read"
      ? t("gesprekken.read")
      : status === "delivered"
        ? t("gesprekken.delivered")
        : t("gesprekken.sent");
  return (
    <li className={`chat-msg${mine ? " mine" : ""}`}>
      {day}
      <div className="chat-bubble">
        {showName && <strong className="chat-author">{m.name}</strong>}
        {m.deleted ? (
          <em className="muted">{t("gesprekken.deleted")}</em>
        ) : (
          <>
            {m.file && <FileCard file={m.file} />}
            {m.body && <p className="chat-text">{m.body}</p>}
          </>
        )}
        <span className="chat-meta">
          {m.edited_at && !m.deleted && (
            <span>{t("gesprekken.edited")} · </span>
          )}
          <time dateTime={m.at} title={fmt.dateTime(m.at)}>
            {fmt.time(m.at)}
          </time>
          {status && !m.deleted && (
            <span
              className={`chat-ticks ${status}`}
              aria-label={tickLabel}
              title={
                readers ? t("gesprekken.readBy", { names: readers }) : tickLabel
              }
            >
              {" "}
              {ticks}
            </span>
          )}
        </span>
        {mine && !m.deleted && (
          <span className="chat-actions">
            {m.kind === "text" && (
              <button type="button" className="link" onClick={onEdit}>
                {t("gesprekken.edit")}
              </button>
            )}
            <button type="button" className="link" onClick={onDelete}>
              {t("gesprekken.delete")}
            </button>
          </span>
        )}
      </div>
    </li>
  );
}

function FileCard({
  file,
}: {
  file: NonNullable<Message["file"]>;
}): JSX.Element {
  const [preview, setPreview] = useState<Preview | null>(null);
  const visual =
    file.available && file.node_id && /^(image|video)\//.test(file.mime ?? "");
  useEffect(() => {
    if (!visual || !file.node_id) return;
    api.previews([file.node_id]).then(
      (p) => setPreview(p[file.node_id!] ?? null),
      () => {},
    );
  }, [visual, file.node_id]);

  async function open() {
    if (!file.node_id) return;
    try {
      const node = await api.request<FileNode>(
        "GET",
        `/api/v1/files/${file.node_id}`,
      );
      navigate(nodeHref(node));
    } catch (e) {
      fail(e);
    }
  }
  async function download() {
    if (!file.node_id) return;
    try {
      window.location.href = await api.downloadUrl(file.node_id);
    } catch (e) {
      fail(e);
    }
  }

  return (
    <div className={`chat-file${file.available ? "" : " gone"}`}>
      {preview?.thumb && (
        <button
          type="button"
          className="chat-thumb"
          onClick={() => void open()}
          aria-label={t("gesprekken.open", { name: file.name })}
        >
          <img src={preview.thumb} alt="" loading="lazy" />
        </button>
      )}
      <div className="chat-file-row">
        <span aria-hidden="true">{file.kind === "dir" ? "📁" : "📄"}</span>
        <span className="chat-file-name">
          <strong>{file.name}</strong>
          <span className="muted">
            {file.available
              ? file.size != null && file.kind !== "dir"
                ? fmt.bytes(file.size)
                : ""
              : t("gesprekken.fileGone")}
          </span>
        </span>
        {file.available && (
          <span className="chat-file-buttons">
            <Button variant="link" onClick={() => void open()}>
              {t("gesprekken.openFile")}
            </Button>
            {file.kind !== "dir" && (
              <Button variant="link" onClick={() => void download()}>
                {t("gesprekken.download")}
              </Button>
            )}
          </span>
        )}
      </div>
    </div>
  );
}

function Composer({
  room,
  editing,
  onDoneEditing,
  onSent,
}: {
  room: Room;
  editing: Message | null;
  onDoneEditing: () => void;
  onSent: (m: Message) => void;
}): JSX.Element {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [picking, setPicking] = useState(false);
  const [menu, setMenu] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  const lastTyping = useRef(0);

  useEffect(() => {
    if (editing) {
      setText(editing.body);
      area.current?.focus();
    }
  }, [editing]);

  async function submit(e?: FormEvent) {
    e?.preventDefault();
    const body = text.trim();
    if (!body || busy) return;
    setBusy(true);
    try {
      if (editing) {
        await chat.edit(room.id, editing.id, body);
        onDoneEditing();
      } else {
        onSent(await chat.send(room.id, { body }));
      }
      setText("");
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
      area.current?.focus();
    }
  }

  async function share(nodeId: string) {
    setBusy(true);
    try {
      onSent(await chat.send(room.id, { node_id: nodeId, body: text.trim() }));
      setText("");
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function fromDevice(files: FileList | null) {
    if (!files?.length) return;
    setBusy(true);
    try {
      for (const file of Array.from(files)) {
        const id = await uploadToChatFolder(file);
        onSent(await chat.send(room.id, { node_id: id }));
      }
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void submit();
    } else if (e.key === "Escape" && editing) {
      onDoneEditing();
      setText("");
    }
  }

  return (
    <form className="chat-composer" onSubmit={(e) => void submit(e)}>
      {editing && (
        <div className="chat-editing">
          {t("gesprekken.editing")}{" "}
          <button
            type="button"
            className="link"
            onClick={() => {
              onDoneEditing();
              setText("");
            }}
          >
            {t("gesprekken.cancel")}
          </button>
        </div>
      )}
      <div className="chat-attach">
        <button
          type="button"
          className="chat-icon-btn"
          aria-haspopup="menu"
          aria-expanded={menu}
          onClick={() => setMenu(!menu)}
          aria-label={t("gesprekken.attach")}
          title={t("gesprekken.attach")}
          disabled={busy || !!editing}
        >
          <CallIcon name="attach" />
        </button>
        {menu && (
          <div className="chat-attach-menu" role="menu">
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setMenu(false);
                setPicking(true);
              }}
            >
              {t("gesprekken.fromFiles")}
            </button>
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setMenu(false);
                fileInput.current?.click();
              }}
            >
              {t("gesprekken.fromDevice")}
            </button>
          </div>
        )}
        <input
          ref={fileInput}
          type="file"
          multiple
          hidden
          onChange={(e) => void fromDevice(e.target.files)}
        />
      </div>
      <textarea
        ref={area}
        rows={1}
        value={text}
        placeholder={t("gesprekken.placeholder")}
        aria-label={t("gesprekken.placeholder")}
        onKeyDown={onKey}
        onChange={(e) => {
          setText(e.target.value);
          if (!editing && Date.now() - lastTyping.current > 3000) {
            lastTyping.current = Date.now();
            void chat.typing(room.id).catch(() => {});
          }
        }}
      />
      <button
        type="submit"
        className="chat-icon-btn send"
        disabled={busy || !text.trim()}
        aria-label={editing ? t("gesprekken.save") : t("gesprekken.send")}
        title={editing ? t("gesprekken.save") : t("gesprekken.send")}
      >
        {busy ? <Spinner inline /> : <CallIcon name="send" />}
      </button>
      {picking && (
        <FolderPicker
          title={t("gesprekken.pickTitle")}
          action={t("gesprekken.shareFolder")}
          startId={null}
          onPick={(id) => {
            setPicking(false);
            void share(id);
          }}
          onPickFile={(f) => {
            setPicking(false);
            void share(f.id);
          }}
          onClose={() => setPicking(false)}
        />
      )}
    </form>
  );
}

// --- mensen kiezen, instellingen ------------------------------------------------------------

function PeopleDialog({
  title,
  action,
  withTitle,
  exclude = [],
  onPick,
  onClose,
}: {
  title: string;
  action: string;
  withTitle?: boolean;
  exclude?: string[];
  onPick: (ids: string[], title: string) => Promise<void>;
  onClose: () => void;
}): JSX.Element {
  const [q, setQ] = useState("");
  const [found, setFound] = useState<DirPerson[]>([]);
  const [chosen, setChosen] = useState<DirPerson[]>([]);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const needle = q.trim();
    if (!needle) {
      setFound([]);
      return;
    }
    const timer = setTimeout(() => {
      api.directory(needle).then(
        (d) => setFound(d.users.filter((u) => !exclude.includes(u.id))),
        () => setFound([]),
      );
    }, 200);
    return () => clearTimeout(timer);
    // exclude is per dialoog vast
  }, [q]);

  async function go() {
    setBusy(true);
    try {
      await onPick(
        chosen.map((p) => p.id),
        name.trim(),
      );
    } catch (e) {
      fail(e);
      setBusy(false);
    }
  }

  return (
    <Dialog
      title={title}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("gesprekken.cancel")}</Button>
          <Button
            variant="primary"
            busy={busy}
            disabled={!chosen.length}
            onClick={() => void go()}
          >
            {action}
          </Button>
        </>
      }
    >
      <div className="stack">
        {chosen.length > 0 && (
          <ul className="chat-chips" aria-label={t("gesprekken.chosen")}>
            {chosen.map((p) => (
              <li key={p.id}>
                {p.display_name}{" "}
                <button
                  type="button"
                  className="link"
                  aria-label={t("gesprekken.removeChosen", {
                    name: p.display_name,
                  })}
                  onClick={() => setChosen(chosen.filter((x) => x.id !== p.id))}
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
        <label>
          {t("gesprekken.findPeople")}
          <input
            data-autofocus
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
        <ul className="chat-found">
          {found
            .filter((p) => !chosen.some((c) => c.id === p.id))
            .map((p) => (
              <li key={p.id}>
                <button
                  type="button"
                  onClick={() => {
                    setChosen([...chosen, p]);
                    setQ("");
                  }}
                >
                  <strong>{p.display_name}</strong>{" "}
                  <span className="muted">{p.email}</span>
                </button>
              </li>
            ))}
        </ul>
        {withTitle && chosen.length > 1 && (
          <label>
            {t("gesprekken.groupName")}
            <input
              value={name}
              maxLength={120}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
        )}
        {withTitle && <p className="muted">{t("gesprekken.newHint")}</p>}
      </div>
    </Dialog>
  );
}

function RoomSettings({
  room,
  me,
  onClose,
  onChanged,
}: {
  room: Room;
  me: string;
  onClose: () => void;
  onChanged: () => void;
}): JSX.Element {
  const [adding, setAdding] = useState(false);
  const admin = room.kind === "group" && room.role === "admin";

  async function act(work: () => Promise<unknown>) {
    try {
      await work();
      onChanged();
    } catch (e) {
      fail(e);
    }
  }

  return (
    <Dialog
      title={room.title}
      onClose={onClose}
      actions={<Button onClick={onClose}>{t("gesprekken.close")}</Button>}
    >
      <div className="stack">
        <label className="check">
          <input
            type="checkbox"
            checked={room.muted}
            onChange={(e) =>
              void act(() => chat.change(room.id, { muted: e.target.checked }))
            }
          />
          {t("gesprekken.mute")}
        </label>
        <p className="muted">{t("gesprekken.muteHint")}</p>
        {room.kind === "group" && (
          <>
            {admin && (
              <Button
                onClick={async () => {
                  const title = await prompt({
                    title: t("gesprekken.rename"),
                    label: t("gesprekken.groupName"),
                    initial: room.title,
                    confirm: t("gesprekken.save"),
                  });
                  if (title?.trim())
                    await act(() => chat.change(room.id, { title }));
                }}
              >
                {t("gesprekken.rename")}
              </Button>
            )}
            <h3>{t("gesprekken.members", { n: room.members.length })}</h3>
            <ul className="chat-members">
              {room.members.map((m) => (
                <li key={m.id}>
                  {m.id === me ? t("gesprekken.you") : m.display_name}
                  {m.role === "admin" && (
                    <span className="muted"> · {t("gesprekken.admin")}</span>
                  )}
                  {admin && m.id !== me && (
                    <Button
                      variant="link"
                      onClick={() =>
                        void act(() => chat.removeMember(room.id, m.id))
                      }
                    >
                      {t("gesprekken.removeMember")}
                    </Button>
                  )}
                </li>
              ))}
            </ul>
            {admin && (
              <Button onClick={() => setAdding(true)}>
                {t("gesprekken.addPeople")}
              </Button>
            )}
            <Button
              variant="danger"
              onClick={async () => {
                if (
                  !(await confirm({
                    title: t("gesprekken.leave"),
                    message: t("gesprekken.leaveText"),
                    confirm: t("gesprekken.leave"),
                    danger: true,
                  }))
                )
                  return;
                await act(() => chat.removeMember(room.id, me));
                onClose();
                navigate("/gesprekken");
              }}
            >
              {t("gesprekken.leave")}
            </Button>
          </>
        )}
      </div>
      {adding && (
        <PeopleDialog
          title={t("gesprekken.addPeople")}
          action={t("gesprekken.add")}
          exclude={room.members.map((m) => m.id)}
          onClose={() => setAdding(false)}
          onPick={async (ids) => {
            await chat.addMembers(room.id, ids);
            setAdding(false);
            onChanged();
          }}
        />
      )}
    </Dialog>
  );
}
