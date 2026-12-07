// Knop "AI-upscaling" op de pagina van een film of aflevering (fase 11, stap 5c). Alleen voor
// beheerders: zet de video in de rij van de upscaler op de RTX 3060 Ti. De rij en het venster
// staan op /beheer → Media (admin/UpscaleBlock.tsx).
import { type JSX, useState } from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { errorText, t } from "../i18n";
import { usePlugins } from "../plugins";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";

export function UpscaleButton({ nodeId, kind }: { nodeId: string; kind: string }): JSX.Element | null {
  const me = useCurrentUser();
  const [busy, setBusy] = useState(false);
  // AI-upscaling is een plugin (docs/plugins.md): de knop alleen als hij aan staat
  const plugins = usePlugins();
  if (me?.role !== "admin" || !plugins?.has("upscale") || !["movie", "episode", "video"].includes(kind)) return null;
  return (
    <Button
      busy={busy}
      data-upscale=""
      onClick={() => {
        setBusy(true);
        api
          .request<unknown>("POST", "/api/v1/arr/upscale", { node_id: nodeId })
          .then(() => toast(t("media.upscale.queued"), { kind: "ok" }))
          .catch((e) => toast(errorText(e), { kind: "error" }))
          .finally(() => setBusy(false));
      }}
    >
      {t("media.upscale.button")}
    </Button>
  );
}
