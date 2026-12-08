// Beheer → Plugins → Meldingen naar ntfy (beheer): de stand (nooit het token zelf) en de knop
// Testmelding sturen. De API staat in api/app/routers/ntfy_media.py. Een eigen chunk: laadt pas
// als je het blok openklapt.
import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";

const URL = "/api/v1/admin/ntfy-media";

export interface NtfyMediaStatus {
  on: boolean;
  url: string;
  topic: string;
  min_priority: number;
  has_token: boolean;
  source: "env" | "plugin";
  platform_url: string;
  queued: number;
}

export default function NtfyMediaPanel(): JSX.Element {
  const [st, setSt] = useState<NtfyMediaStatus | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.request<NtfyMediaStatus>("GET", URL).then(setSt, (e) => toast(errorText(e), { kind: "error" }));
  }, []);

  async function test() {
    setBusy(true);
    try {
      const r = await api.request<{ ok: boolean; detail: string }>("POST", `${URL}/test`);
      if (r.ok) toast(t("admin.plugins.ntfyMedia.testOk"), { kind: "ok" });
      else if (r.detail === "no_config") toast(t("admin.plugins.ntfyMedia.noConfig"), { kind: "error" });
      else toast(t("admin.plugins.ntfyMedia.testFailed", { detail: r.detail }), { kind: "error" });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  if (!st) return <p>{t("common.loading")}</p>;
  return (
    <div className="stack">
      <p>
        {st.on ? t("admin.plugins.ntfyMedia.on", { url: st.url, topic: st.topic }) : t("admin.plugins.ntfyMedia.noConfig")}
      </p>
      <p className="muted">
        {t(st.has_token ? "admin.plugins.ntfyMedia.tokenFrom" : "admin.plugins.ntfyMedia.noToken", {
          source: st.source === "env" ? "ClusterForge (NTFY_TOKEN)" : t("admin.plugins.options"),
        })}
        {" · "}
        {t("admin.plugins.ntfyMedia.minPriority", { n: st.min_priority })}
        {st.queued > 0 && <> · {t("admin.plugins.ntfyMedia.queued", { n: st.queued })}</>}
      </p>
      {!st.platform_url && <p className="muted">{t("admin.plugins.ntfyMedia.noLink")}</p>}
      <p>
        <Button busy={busy} disabled={!st.on} onClick={() => void test()}>
          {t("admin.plugins.ntfyMedia.test")}
        </Button>
      </p>
    </div>
  );
}
