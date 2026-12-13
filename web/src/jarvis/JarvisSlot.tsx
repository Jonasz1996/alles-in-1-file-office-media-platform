// De knop van Jarvis in de balk bovenaan, links van de assistent (plugin jarvis): aan = Jarvis
// luistert in dit tabblad naar zijn naam (handsfree), op elke pagina. De ring toont wat hij doet.
// Een eigen chunk die alleen laadt als de plugin aan staat (App.tsx).

import type { JSX } from "react";
import { t } from "../i18n";
import { Icon } from "../ui/Icon";
import { jarvis } from "./engine";
import { useJarvis } from "./useJarvis";
import "./jarvis.css";

export default function JarvisSlot(): JSX.Element | null {
  const s = useJarvis();
  if (!s.ready) return null;
  const on = s.handsfree && s.state !== "uit" && s.state !== "fout";
  const label = on ? t("jarvis.buttonOn") : t("jarvis.buttonOff");
  return (
    <button
      type="button"
      className={`icon-button jarvis-button jarvis-${s.state}${on ? " jarvis-on" : ""}`}
      aria-label={label}
      title={label}
      aria-pressed={on}
      onClick={() => void jarvis().setHandsfree(!s.handsfree)}
    >
      <Icon name="mic" size={20} />
      {on && <span className="jarvis-ring" aria-hidden="true" />}
    </button>
  );
}
