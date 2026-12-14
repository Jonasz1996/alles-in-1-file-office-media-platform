// De dialoog "Als bibliotheek gebruiken" (fase 5, M2): het soort kiezen (films, series, muziek,
// video's), eventueel een naam, en POST /api/v1/media/libraries. De haak in het menu van een map
// (browser/actions.ts, M0) laadt dit bestand en het gebied "media", en roept
// openNewLibraryDialog aan. De dialoog staat in een eigen React-root buiten de pagina (de actie
// heeft geen plek in de boom van de pagina); ui/Dialog zet de focus erin, Escape sluit, en na het
// sluiten staat de focus weer waar hij was. Een fout van de server (media_library_nested,
// media_library_limit, …) staat in de dialoog, die dan open blijft.
//
// LibraryPicker is de knop Nieuwe bibliotheek op /media: eerst de mappenkiezer van Bestanden
// (FolderPicker, met de woorden van het gebied "browser"), dan dezelfde dialoog voor die map. Hij
// staat in de boom van de pagina (de kiezer leest wie er ingelogd is uit de context).

import { type FormEvent, type JSX, useState } from "react";
import { createRoot } from "react-dom/client";
import type { FileNode } from "../api";
import { FolderPicker } from "../FolderPicker";
import { errorText, t } from "../i18n";
import { navigate } from "../router";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";
import { createLibrary } from "./api";
import { pluginOn } from "../plugins";
import { libraryHref, mediaStatus } from "./index";
import { defaultName, guessKind, NAME_MAX, nameToSend, pickProblem } from "./library";
import { LIBRARY_KINDS, type LibraryKind, ONLINE_KINDS } from "./types";
import "./media.css";

function NewLibrary({ folder, onClose }: { folder: FileNode; onClose(): void }): JSX.Element {
  const [kind, setKind] = useState<LibraryKind>(() => guessKind(folder.name));
  const [name, setName] = useState(() => defaultName(folder.name));
  // Online opzoeken (8-12): standaard aan voor films en series (TMDB), uit voor muziek
  const [online, setOnline] = useState<boolean | null>(null);
  const looksUp = ONLINE_KINDS.includes(kind);
  const onlineOn = online ?? (kind === "movies" || kind === "shows");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const lib = await createLibrary({
        root_id: folder.id,
        kind,
        name: nameToSend(name),
        ...(looksUp ? { online: onlineOn } : {}),
      });
      onClose();
      void mediaStatus.load();
      toast(t("media.newLibrary.created", { name: lib.name }), {
        kind: "ok",
        action: { label: t("media.newLibrary.open"), run: () => navigate(libraryHref(lib)) },
      });
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("media.newLibrary.title")} size="s" onClose={onClose}>
      <form onSubmit={(e) => void submit(e)} className="media-new-library">
        <p className="muted">{t("media.newLibrary.folder", { name: folder.name })}</p>
        <fieldset className="media-kinds">
          <legend>{t("media.newLibrary.kind")}</legend>
          {[
            ...LIBRARY_KINDS,
            ...(pluginOn("games") ? (["games"] as const) : []),
            ...(pluginOn("boeken") ? (["books"] as const) : []),
          ].map((k) => (
            <label key={k} className="media-kind">
              <input
                type="radio"
                name="media-kind"
                value={k}
                checked={kind === k}
                onChange={() => setKind(k)}
                data-autofocus={kind === k ? "" : undefined}
              />
              <span>
                <span className="media-kind-name">{t(`media.kinds.${k}`)}</span>
                <small className="muted">{t(`media.kindHints.${k}`)}</small>
              </span>
            </label>
          ))}
        </fieldset>
        <Field label={t("media.newLibrary.name")} hint={t("media.newLibrary.nameHint")}>
          {(c) => (
            <input {...c} value={name} maxLength={NAME_MAX} autoComplete="off" onChange={(e) => setName(e.target.value)} />
          )}
        </Field>
        {looksUp && (
          <label className="media-kind">
            <input type="checkbox" checked={onlineOn} onChange={(e) => setOnline(e.target.checked)} />
            <span>
              <span className="media-kind-name">{t("media.online.label")}</span>
              <small className="muted">{t(kind === "music" ? "media.online.hintMusic" : "media.online.hint")}</small>
            </span>
          </label>
        )}
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button type="submit" variant="primary" busy={busy}>
            {t("media.newLibrary.create")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Nieuwe bibliotheek op /media: eerst een map kiezen (je eigen mappen; een map met al een
 * bibliotheek of van een ander kan niet), dan de dialoog. onClose na maken of annuleren. */
export function LibraryPicker({ onClose }: { onClose(): void }): JSX.Element {
  const [folder, setFolder] = useState<FileNode | null>(null);
  if (folder) return <NewLibrary folder={folder} onClose={onClose} />;
  return (
    <FolderPicker
      title={t("media.newLibrary.pickTitle")}
      action={t("media.newLibrary.pick")}
      startId={null}
      check={(f) => {
        const problem = pickProblem(f, mediaStatus.get()?.libraries ?? []);
        if (!problem) return null;
        return problem.reason === "already"
          ? t("media.newLibrary.already", { name: problem.name })
          : t("media.newLibrary.notOwner");
      }}
      onPick={(_id, f) => setFolder(f)}
      onClose={onClose}
    />
  );
}

/** Opent de dialoog voor deze map (een map van jezelf, zonder bibliotheek). */
export function openNewLibraryDialog(folder: FileNode): void {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    // Niet midden in een render of een handler van deze root weghalen
    queueMicrotask(() => {
      root.unmount();
      host.remove();
    });
  };
  root.render(<NewLibrary folder={folder} onClose={close} />);
}
