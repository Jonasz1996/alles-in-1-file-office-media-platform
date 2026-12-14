// De snelkoppelingen bovenaan /tools: naar diensten die (nog) niet in het platform zitten, zoals
// een container met IT-Tools of Stirling PDF. Iedereen ziet ze; een beheerder past ze hier aan.

import { type JSX, useEffect, useState } from "react";
import { errorText, t } from "../i18n";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { Icon } from "../ui/Icon";
import { toast } from "../ui/toast";
import { type Shortcut, type Shortcuts, saveShortcuts, shortcuts } from "./api";

function http(url: string): boolean {
  return /^https?:\/\/[^\s/]+/i.test(url.trim());
}

function Editor({ start, onClose, onSaved }: { start: Shortcut[]; onClose(): void; onSaved(s: Shortcuts): void }): JSX.Element {
  const [items, setItems] = useState<Shortcut[]>(start.length ? start : [{ name: "", url: "", description: "" }]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (i: number, p: Partial<Shortcut>) => setItems(items.map((x, j) => (j === i ? { ...x, ...p } : x)));
  const move = (i: number, by: number) => {
    const next = [...items];
    const [x] = next.splice(i, 1);
    next.splice(i + by, 0, x);
    setItems(next);
  };
  const filled = items.filter((x) => x.name.trim() || x.url.trim());
  const invalid = filled.some((x) => !x.name.trim() || !http(x.url));

  async function save(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      const s = await saveShortcuts(filled.map((x) => ({ ...x, name: x.name.trim(), url: x.url.trim() })));
      toast(t("tools.shortcuts.saved"));
      onSaved(s);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      title={t("tools.shortcuts.edit")}
      onClose={onClose}
      size="l"
      actions={
        <>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant="primary" busy={busy} disabled={invalid} onClick={() => void save()}>
            {t("tools.shortcuts.save")}
          </Button>
        </>
      }
    >
      <ol className="tools-sc-edit">
        {items.map((x, i) => (
          <li key={i}>
            <Field label={t("tools.shortcuts.name")}>
              {(c) => <input {...c} value={x.name} maxLength={80} onChange={(e) => set(i, { name: e.target.value })} />}
            </Field>
            <Field
              label={t("tools.shortcuts.url")}
              hint={t("tools.shortcuts.urlHint")}
              error={x.url.trim() && !http(x.url) ? t("tools.shortcuts.urlHint") : null}
            >
              {(c) => <input {...c} type="url" value={x.url} maxLength={2000} onChange={(e) => set(i, { url: e.target.value })} />}
            </Field>
            <Field label={t("tools.shortcuts.description")}>
              {(c) => <input {...c} value={x.description} maxLength={300} onChange={(e) => set(i, { description: e.target.value })} />}
            </Field>
            <span className="tools-sc-buttons">
              <IconButton icon="chevron-up" label={t("tools.shortcuts.up")} disabled={i === 0} onClick={() => move(i, -1)} />
              <IconButton icon="chevron-down" label={t("tools.shortcuts.down")} disabled={i === items.length - 1} onClick={() => move(i, 1)} />
              <IconButton icon="trash" label={t("tools.shortcuts.remove")} onClick={() => setItems(items.filter((_, j) => j !== i))} />
            </span>
          </li>
        ))}
      </ol>
      <Button icon="link" disabled={items.length >= 50} onClick={() => setItems([...items, { name: "", url: "", description: "" }])}>
        {t("tools.shortcuts.add")}
      </Button>
      {error && <p role="alert">{error}</p>}
    </Dialog>
  );
}

export function ShortcutsSection(): JSX.Element | null {
  const [data, setData] = useState<Shortcuts | null>(null);
  const [editing, setEditing] = useState(false);
  useEffect(() => {
    let live = true;
    shortcuts().then(
      (s) => live && setData(s),
      () => live && setData({ items: [], can_edit: false }),
    );
    return () => {
      live = false;
    };
  }, []);
  if (!data || (!data.items.length && !data.can_edit)) return null;
  return (
    <section className="tools-section" aria-labelledby="tools-cat-shortcuts">
      <div className="tools-section-head">
        <h2 id="tools-cat-shortcuts">{t("tools.cats.shortcuts")}</h2>
        {data.can_edit && (
          <Button variant="ghost" icon="settings" onClick={() => setEditing(true)}>
            {t("tools.shortcuts.edit")}
          </Button>
        )}
      </div>
      {data.items.length ? (
        <ul className="tools-grid">
          {/* De server laat alleen http(s) door; hier nog eens, zodat een link nooit script wordt */}
          {data.items
            .filter((s) => http(s.url))
            .map((s, i) => (
            <li key={i}>
              <a className="tools-card" href={s.url} target="_blank" rel="noopener noreferrer" title={t("tools.shortcuts.newTab")}>
                <Icon name="link" size={20} />
                <span className="tools-card-text">
                  <span className="tools-card-name">{s.name}</span>
                  <span className="tools-card-desc muted">{s.description || s.url}</span>
                </span>
              </a>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">{t("tools.shortcuts.emptyAdmin")}</p>
      )}
      {editing && (
        <Editor
          start={data.items}
          onClose={() => setEditing(false)}
          onSaved={(s) => {
            setData(s);
            setEditing(false);
          }}
        />
      )}
    </section>
  );
}
