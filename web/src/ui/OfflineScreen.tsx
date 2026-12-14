import { type JSX, useEffect } from "react";
import { t } from "../i18n";
import { Button } from "./Button";
import { EmptyState } from "./EmptyState";

/** De server is niet te bereiken of hapert (bij het opstarten). Probeert het vanzelf opnieuw
 * zodra de browser weer online is, na 10 s (een node die even een fout gaf), en met de knop. */
export function OfflineScreen({ onRetry }: { onRetry(): void }): JSX.Element {
  useEffect(() => {
    window.addEventListener("online", onRetry);
    const later = window.setTimeout(onRetry, 10_000);
    return () => {
      window.removeEventListener("online", onRetry);
      window.clearTimeout(later);
    };
  }, [onRetry]);
  return (
    <main className="center">
      <EmptyState
        icon="warning"
        title={t("shell.offline.title")}
        action={
          <Button variant="primary" onClick={onRetry}>
            {t("common.retry")}
          </Button>
        }
      >
        <p>{t("shell.offline.text")}</p>
      </EmptyState>
    </main>
  );
}
