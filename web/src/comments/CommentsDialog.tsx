// Opmerkingen (BACKLOG punt 33): de dialoog onder Meer acties → Opmerkingen, in een eigen chunk
// (browser/actions.ts laadt hem pas bij de klik). Zoals media/NewLibraryDialog staat hij in een
// eigen React-root buiten de pagina; ui/Dialog zet de focus erin en Escape sluit. De oudste
// opmerking eerst, het veld onderaan; Ctrl+Enter plaatst ook. Met @ kies je iemand die het ziet
// (BACKLOG punt 49): pijltjes en Enter of Tab, of een klik; die krijgt een eigen melding.

import { type FormEvent, type JSX, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, type FileNode } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  addComment,
  type Comment,
  insertMention,
  listComments,
  MAX_TEXT,
  mentionQuery,
  type Person,
  postable,
  removeComment,
  splitMentions,
  suggestions,
} from "./api";
import "./comments.css";

function Comments({ node, onClose }: { node: FileNode; onClose(): void }): JSX.Element {
  const [items, setItems] = useState<Comment[] | null>(null);
  const [more, setMore] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const list = useRef<HTMLOListElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [me, setMe] = useState<string | null>(null);
  const [caret, setCaret] = useState(0);
  const [active, setActive] = useState(0);
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    let live = true;
    listComments(node.id)
      .then((r) => {
        if (!live) return;
        setItems(r.comments);
        setMore(r.more);
        setPeople(r.people ?? []);
      })
      .catch((e) => live && setError(errorText(e)));
    api
      .me()
      .then((u) => live && setMe(u.id))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [node.id]);

  useEffect(() => {
    const el = list.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [items]);

  async function submit(e?: FormEvent) {
    e?.preventDefault();
    const clean = postable(text);
    if (busy || !clean) return;
    setBusy(true);
    setError(null);
    try {
      const added = await addComment(node.id, clean);
      setItems((cur) => [...(cur ?? []), added]);
      setText("");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const query = hidden ? null : mentionQuery(text, caret);
  const options = query === null ? [] : suggestions(people, query, me);
  const names = people.map((p) => p.name);

  function pick(p: Person) {
    const next = insertMention(text, caret, p.name);
    setText(next.text);
    setCaret(next.caret);
    setActive(0);
    requestAnimationFrame(() => {
      const el = field.current;
      if (!el) return;
      el.focus();
      el.setSelectionRange(next.caret, next.caret);
    });
  }

  async function remove(c: Comment) {
    try {
      await removeComment(c.id);
      setItems((cur) => (cur ?? []).filter((x) => x.id !== c.id));
      toast(t("comments.removed"));
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    }
  }

  return (
    <Dialog title={t("comments.title", { name: node.name })} size="m" onClose={onClose}>
      <p className="muted">{t("comments.intro")}</p>
      {!items && !error && <Spinner />}
      {items && items.length === 0 && <p className="muted comments-empty">{t("comments.empty")}</p>}
      {more && <p className="muted">{t("comments.tooMany")}</p>}
      {items && items.length > 0 && (
        <ol className="comments-list" ref={list}>
          {items.map((c) => (
            <li key={c.id} className={c.mine ? "comment mine" : "comment"}>
              <div className="comment-head">
                <strong>{c.author_name ?? t("comments.someone")}</strong>
                <span className="muted">{fmt.dateTime(c.at)}</span>
                {c.can_delete && (
                  <button type="button" className="link" onClick={() => void remove(c)}>
                    {t("comments.remove")}
                  </button>
                )}
              </div>
              <p className="comment-text">
                {splitMentions(c.text, names).map((part, i) =>
                  part.mention ? (
                    <strong key={i} className="comment-mention">
                      {part.text}
                    </strong>
                  ) : (
                    part.text
                  ),
                )}
              </p>
            </li>
          ))}
        </ol>
      )}
      <form onSubmit={(e) => void submit(e)} className="comments-form">
        <label className="field">
          <span>{t("comments.label")}</span>
          <textarea
            ref={field}
            value={text}
            maxLength={MAX_TEXT}
            rows={3}
            data-autofocus=""
            aria-autocomplete="list"
            aria-controls={options.length ? "comment-people" : undefined}
            aria-activedescendant={options.length ? `comment-person-${options[active % options.length].id}` : undefined}
            onChange={(e) => {
              setText(e.target.value);
              setCaret(e.target.selectionStart);
              setHidden(false);
              setActive(0);
            }}
            onSelect={(e) => setCaret(e.currentTarget.selectionStart)}
            onKeyDown={(e) => {
              if (options.length) {
                if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                  e.preventDefault();
                  setActive((a) => (a + (e.key === "ArrowDown" ? 1 : options.length - 1)) % options.length);
                  return;
                }
                if ((e.key === "Enter" && !e.ctrlKey && !e.metaKey) || e.key === "Tab") {
                  e.preventDefault();
                  pick(options[active % options.length]);
                  return;
                }
                if (e.key === "Escape") {
                  e.preventDefault();
                  e.stopPropagation();
                  setHidden(true);
                  return;
                }
              }
              if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) void submit();
            }}
          />
        </label>
        {options.length > 0 && (
          <ul id="comment-people" role="listbox" className="comment-people" aria-label={t("comments.mention")}>
            {options.map((p, i) => (
              <li
                key={p.id}
                id={`comment-person-${p.id}`}
                role="option"
                aria-selected={i === active % options.length}
                onMouseDown={(e) => {
                  e.preventDefault();
                  pick(p);
                }}
              >
                @{p.name}
              </li>
            ))}
          </ul>
        )}
        {people.length > 1 && <p className="muted comment-hint">{t("comments.mentionHint")}</p>}
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <Button onClick={onClose}>{t("common.close")}</Button>
          <Button type="submit" variant="primary" busy={busy} disabled={!postable(text)}>
            {t("comments.send")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Opent de opmerkingen van deze map of dit bestand. */
export function openCommentsDialog(node: FileNode): void {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    queueMicrotask(() => {
      root.unmount();
      host.remove();
    });
  };
  root.render(<Comments node={node} onClose={close} />);
}
