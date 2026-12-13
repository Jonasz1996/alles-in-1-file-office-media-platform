// React-haak op Jarvis (engine.ts): één motor per tabblad, gedeeld door de balk en het tabblad.
import { useEffect, useSyncExternalStore } from "react";
import { jarvis, type Snapshot } from "./engine";

export function useJarvis(): Snapshot {
  const e = jarvis();
  useEffect(() => e.attach(), [e]);
  return useSyncExternalStore(e.subscribe, e.get, e.get);
}
