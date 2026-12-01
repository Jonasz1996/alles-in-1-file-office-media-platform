// Opmerkingen (BACKLOG punt 33): de dialoog onder Meer acties → Opmerkingen, in een eigen chunk
// (browser/actions.ts laadt hem pas bij de klik). Zoals media/NewLibraryDialog staat hij in een
// eigen React-root buiten de pagina; ui/Dialog zet de focus erin en Escape sluit. De oudste
// opmerking eerst, het veld onderaan; Ctrl+Enter plaatst ook.

import { type FormEvent, type JSX, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import type { FileNode } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { addComment, type Comment, listComments, MAX_TEXT, postable, removeComment } from "./api";
import "./comments.css";

function Comments({ node, onClose }: { node: FileNode; onClose(): void }): JSX.Element {
  const [items, setItems] = useState<Comment[] | null>(null);
  const [more, setMore] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const list = useRef<HTMLOListElement>(null);

  useEffect(() => {
    let live = true;
    listComments(node.id)
      .then((r) => {
        if (!live) return;
        setItems(r.comments);
        setMore(r.more);
      })
      .catch((e) => live && setError(errorText(e)));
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
              <p className="comment-text">{c.text}</p>
            </li>
          ))}
        </ol>
      )}
      <form onSubmit={(e) => void submit(e)} className="comments-form">
        <label className="field">
          <span>{t("comments.label")}</span>
          <textarea
            value={text}
            maxLength={MAX_TEXT}
            rows={3}
            data-autofocus=""
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) void submit();
            }}
          />
        </label>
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
