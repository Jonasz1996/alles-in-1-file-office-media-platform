// Muziek → Mappen (plugin muziekmappen, docs/muziekmappen.md): de submappen van een
// muziekbibliotheek met een afbeelding per map, en de nummers in de map. ?map= is de open map
// (leeg = de wortel). Per map een eigen naam, afbeelding en volgorde (Instellen, wie de
// bibliotheek mag bewerken); de hele map in één keer downloaden als zip.

import { type FormEvent, type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import type { Library } from "../media/types";
import { enqueueWithToast, TrackList, type TrackRow, usePlayingNode } from "../music/parts";
import { player } from "../music/player";
import { toQueue } from "../music/tracks";
import { useQueryParam } from "../router";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { Icon } from "../ui/Icon";
import { Skeleton } from "../ui/Spinner";
import { announce, toast } from "../ui/toast";
import { downloadZip, folder as loadFolder, type FolderSettings, type FolderSort, type FolderView, saveFolder } from "./api";
import "./muziekmappen.css";

const SORTS: readonly FolderSort[] = ["name", "track", "added"];

/** De previews (thumb-adressen) van deze afbeeldingen; wat geen preview heeft, ontbreekt. */
function useThumbs(ids: readonly string[]): Record<string, string> {
  const [thumbs, setThumbs] = useState<Record<string, string>>({});
  const key = ids.join(",");
  useEffect(() => {
    if (!key) return;
    let live = true;
    api.previews(key.split(",")).then(
      (out) => {
        if (!live) return;
        const next: Record<string, string> = {};
        for (const [id, p] of Object.entries(out)) if (p.thumb) next[id] = p.thumb;
        setThumbs(next);
      },
      () => {},
    );
    return () => {
      live = false;
    };
  }, [key]);
  return thumbs;
}

function SettingsDialog({
  view,
  onClose,
  onSaved,
}: {
  view: FolderView;
  onClose(): void;
  onSaved(): void;
}): JSX.Element {
  const [title, setTitle] = useState(view.settings.title ?? "");
  const [image, setImage] = useState(view.settings.image_id ?? "");
  const [sort, setSort] = useState<FolderSort>(view.settings.sort);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body: FolderSettings = { title: title.trim() || null, image_id: image || null, sort };
    try {
      await saveFolder(view.library_id, view.folder.id, body);
      toast(t("muziekmappen.settings.saved"), { kind: "ok" });
      onSaved();
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("muziekmappen.settings.title", { name: view.folder.title })} size="s" onClose={onClose}>
      <form className="stack" onSubmit={(e) => void save(e)}>
        <Field label={t("muziekmappen.settings.name")} hint={t("muziekmappen.settings.nameHint")}>
          {(c) => (
            <input
              {...c}
              value={title}
              maxLength={200}
              placeholder={view.folder.name}
              autoComplete="off"
              onChange={(e) => setTitle(e.target.value)}
              data-autofocus=""
            />
          )}
        </Field>
        <Field label={t("muziekmappen.settings.image")}>
          {(c) => (
            <select {...c} value={image} onChange={(e) => setImage(e.target.value)}>
              <option value="">{t("muziekmappen.settings.auto")}</option>
              {view.images.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("muziekmappen.settings.sort")}>
          {(c) => (
            <select {...c} value={sort} onChange={(e) => setSort(e.target.value as FolderSort)}>
              {SORTS.map((s) => (
                <option key={s} value={s}>
                  {t(`muziekmappen.settings.sorts.${s}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button type="submit" variant="primary" busy={busy}>
            {t("muziekmappen.settings.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export default function FoldersPanel({ lib }: { lib: Library }): JSX.Element {
  const [mapParam, setMap] = useQueryParam("map");
  const [view, setView] = useState<FolderView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const playing = usePlayingNode();

  const load = useCallback(() => {
    let live = true;
    setError(null);
    loadFolder(lib.id, mapParam).then(
      (v) => live && setView(v),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [lib.id, mapParam]);
  useEffect(load, [load]);

  const images = view
    ? [view.folder.image_id, ...view.folders.map((f) => f.image_id)].filter((x): x is string => !!x)
    : [];
  const thumbs = useThumbs(images);

  if (error) {
    return (
      <div role="alert" className="music-error">
        <p>{error}</p>
        <Button onClick={load}>{t("common.retry")}</Button>
      </div>
    );
  }
  if (!view) return <Skeleton lines={4} />;

  const open = (id: string | null) => setMap(id === null || id === view.path[0]?.id ? null : id);
  const rows: TrackRow[] = view.tracks.map((tr, i) => ({ key: tr.node_id, track: tr, number: String(i + 1) }));
  const queue = () => view.tracks.map((tr) => toQueue(tr));
  const download = () =>
    downloadZip([view.folder.id], view.folder.title).then(
      () => announce(t("muziekmappen.zip")),
      (e: unknown) => toast(errorText(e), { kind: "error" }),
    );
  const cover = view.folder.image_id ? thumbs[view.folder.image_id] : undefined;

  return (
    <div className="mm-folder">
      {view.path.length > 0 && (
        <nav className="mm-path" aria-label={t("muziekmappen.folders.path")}>
          {view.path.map((p, i) => (
            <span key={p.id}>
              <button type="button" className="link" onClick={() => open(i === 0 ? null : p.id)}>
                {p.title}
              </button>
              <Icon name="chevron-right" size={16} />
            </span>
          ))}
          <span aria-current="page">{view.folder.title}</span>
        </nav>
      )}
      <div className="mm-head">
        {cover ? <img className="mm-cover" src={cover} alt="" /> : <span className="mm-cover mm-none"><Icon name="folder" size={32} /></span>}
        <div className="music-toolbar">
          <Button variant="primary" icon="play" disabled={!rows.length} onClick={() => player.playItems(queue(), 0)}>
            {t("muziekmappen.folders.play")}
          </Button>
          <Button icon="download" onClick={() => void download()} data-mm-download="">
            {t("muziekmappen.folders.download")}
          </Button>
          {view.can_edit && (
            <Button icon="settings" onClick={() => setEditing(true)}>
              {t("muziekmappen.folders.settings")}
            </Button>
          )}
        </div>
      </div>
      {view.folders.length > 0 && (
        <ul className="mm-grid" aria-label={t("muziekmappen.folders.label", { name: view.folder.title })}>
          {view.folders.map((f) => {
            const src = f.image_id ? thumbs[f.image_id] : undefined;
            return (
              <li key={f.id}>
                <button
                  type="button"
                  className="mm-card"
                  onClick={() => open(f.id)}
                  aria-label={t("muziekmappen.folders.open", { name: f.title })}
                >
                  {src ? <img src={src} alt="" loading="lazy" /> : <span className="mm-none"><Icon name="folder" size={32} /></span>}
                  <span className="mm-card-title">{f.title}</span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {rows.length > 0 && (
        <TrackList
          rows={rows}
          label={t("muziekmappen.folders.tracks", { name: view.folder.title })}
          playing={playing}
          onPlay={(i) => player.playItems(queue(), i)}
          menu={(i) => [
            {
              id: "queue",
              label: t("music.actions.queue"),
              icon: "list",
              onSelect: () => enqueueWithToast([toQueue(view.tracks[i])]),
            },
          ]}
        />
      )}
      {!rows.length && !view.folders.length && (
        <EmptyState icon="folder" title={t("muziekmappen.folders.empty")} />
      )}
      {editing && <SettingsDialog view={view} onClose={() => setEditing(false)} onSaved={load} />}
    </div>
  );
}
