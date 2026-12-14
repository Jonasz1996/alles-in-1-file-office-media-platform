// Knop "Ondertitels maken" op de pagina van een film of aflevering. Alleen voor beheerders: zet
// de video in de rij van de ondertitelaar (Whisper op de RTX 3060 Ti). De rij en het venster
// staan op /beheer → Media (admin/WhisperBlock.tsx); het ontwerp in docs/whisper.md.
import { type JSX, useState } from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { errorText, t } from "../i18n";
import { usePlugins } from "../plugins";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";

export function WhisperButton({
  nodeId,
  kind,
}: {
  nodeId: string;
  kind: string;
}): JSX.Element | null {
  const me = useCurrentUser();
  const [busy, setBusy] = useState(false);
  // Ondertitels met Whisper is een plugin (docs/plugins.md): de knop alleen als hij aan staat
  const plugins = usePlugins();
  if (me?.role !== "admin" || !plugins?.has("whisper") || !["movie", "episode", "video"].includes(kind))
    return null;
  return (
    <Button
      busy={busy}
      data-whisper=""
      onClick={() => {
        setBusy(true);
        api
          .request<unknown>("POST", "/api/v1/arr/whisper", { node_id: nodeId })
          .then(() => toast(t("media.whisper.queued"), { kind: "ok" }))
          .catch((e) => toast(errorText(e), { kind: "error" }))
          .finally(() => setBusy(false));
      }}
    >
      {t("media.whisper.button")}
    </Button>
  );
}
