// De kaarten van de rondleiding (onboarding/tour.ts); een eigen chunk, pas als hij open gaat.
import { type JSX, useState } from "react";
import { type MessageKey, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { STEPS } from "./tour";

export default function Tour({ onClose }: { onClose: () => void }): JSX.Element {
  const [i, setI] = useState(0);
  const step = STEPS[i];
  const last = i === STEPS.length - 1;
  return (
    <Dialog
      title={t(`onboarding.steps.${step}.title` as MessageKey)}
      onClose={onClose}
      size="s"
      actions={
        <>
          {!last && (
            <Button variant="ghost" onClick={onClose}>
              {t("onboarding.skip")}
            </Button>
          )}
          {i > 0 && <Button onClick={() => setI(i - 1)}>{t("onboarding.back")}</Button>}
          <Button variant="primary" data-autofocus onClick={() => (last ? onClose() : setI(i + 1))}>
            {last ? t("onboarding.done") : t("onboarding.next")}
          </Button>
        </>
      }
    >
      <p className="muted onboarding-step">{t("onboarding.step", { n: i + 1, total: STEPS.length })}</p>
      <p className="onboarding-text">{t(`onboarding.steps.${step}.text` as MessageKey)}</p>
    </Dialog>
  );
}
