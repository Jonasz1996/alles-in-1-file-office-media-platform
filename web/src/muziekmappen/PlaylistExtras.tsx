// Bij een eigen afspeellijst (plugin muziekmappen): in één keer downloaden (zip) en "Op mijn
// profiel" (anderen zien hem dan onder Muziek → Profielen).
import { type JSX, useEffect, useState } from "react";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { announce, toast } from "../ui/toast";
import { downloadZip, myPublic, setPublic } from "./api";

export default function PlaylistExtras({
  id,
  name,
  nodeIds,
}: {
  id: string;
  name: string;
  nodeIds: readonly string[];
}): JSX.Element {
  const [pub, setPub] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    myPublic().then(
      (ids) => live && setPub(ids.includes(id)),
      () => {},
    );
    return () => {
      live = false;
    };
  }, [id]);

  const toggle = async () => {
    setBusy(true);
    try {
      const ids = await setPublic(id, !pub);
      const now = ids.includes(id);
      setPub(now);
      toast(t(now ? "muziekmappen.list.publicOn" : "muziekmappen.list.publicOff"), { kind: "ok" });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <Button
        icon="download"
        disabled={!nodeIds.length}
        onClick={() =>
          downloadZip(nodeIds, name).then(
            () => announce(t("muziekmappen.zip")),
            (e: unknown) => toast(errorText(e), { kind: "error" }),
          )
        }
        data-mm-download=""
      >
        {t("muziekmappen.list.download")}
      </Button>
      {pub !== null && (
        <Button icon="user" aria-pressed={pub} busy={busy} onClick={() => void toggle()}>
          {t("muziekmappen.list.public")}
        </Button>
      )}
    </>
  );
}
