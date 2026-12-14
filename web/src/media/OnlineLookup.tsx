// Online opzoeken van een bibliotheek (Keuze 39; Jonas 8-12): posters, omschrijving en acteurs van
// TMDB (films en series) of gegevens van MusicBrainz (muziek). Het stond standaard uit en de
// web-app zette het nooit aan, dus kwam er niets van TMDB binnen. De eigenaar zet het hier aan of
// uit (PATCH /api/v1/media/libraries/{id}); aanzetten zet op de server meteen een ronde
// opzoeken klaar. Een beheerder kan het ook op /beheer → Media, voor elke bibliotheek.

import { type JSX, useState } from "react";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";
import { updateLibrary } from "./api";
import { mediaStatus } from "./index";
import { type Library, ONLINE_KINDS } from "./types";

export function OnlineLookup({ lib }: { lib: Library }): JSX.Element | null {
  const [busy, setBusy] = useState(false);
  if (!lib.mine || !ONLINE_KINDS.includes(lib.kind)) return null;
  const music = lib.kind === "music";

  async function set(online: boolean) {
    setBusy(true);
    try {
      await updateLibrary(lib.id, { online });
      await mediaStatus.load();
      toast(t(online ? "media.online.started" : "media.online.stopped"), { kind: "ok" });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  if (!lib.online) {
    return (
      <div className="media-note media-online" data-online="off">
        <p>{t(music ? "media.online.offMusic" : "media.online.off")}</p>
        <Button variant="primary" busy={busy} onClick={() => void set(true)}>
          {t("media.online.turnOn")}
        </Button>
      </div>
    );
  }
  return (
    <div className="media-online" data-online="on">
      {lib.provider_ready === false && (
        <p className="media-note">{t(music ? "media.online.noMusicbrainz" : "media.online.noKey")}</p>
      )}
      <label className="media-online-switch">
        <input type="checkbox" checked disabled={busy} onChange={() => void set(false)} />
        <span>{t(music ? "media.online.labelMusic" : "media.online.label")}</span>
      </label>
    </div>
  );
}
