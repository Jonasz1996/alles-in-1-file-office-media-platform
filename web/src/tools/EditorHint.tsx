// De uitleg van een editor (plugin): in de kopregel van de pagina (OneTool, #tools-editor-hint),
// naast de titel, zodat de editor eronder bijna het hele scherm krijgt. Zonder die plek (een
// editor ergens anders) gewoon een alinea.

import { type JSX, type ReactNode, useLayoutEffect, useState } from "react";
import { createPortal } from "react-dom";

export const HINT_ID = "tools-editor-hint";

export function EditorHint({ children }: { children: ReactNode }): JSX.Element {
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  useLayoutEffect(() => setSlot(document.getElementById(HINT_ID)), []);
  return slot ? createPortal(children, slot) : <p className="muted">{children}</p>;
}
