// Iets elke zoveel seconden opnieuw ophalen, maar niet terwijl het tabblad verborgen is: dan
// zou een beheerpagina die openstaat de server de hele dag bezighouden. Komt het tabblad terug,
// dan meteen een keer.
//
// Nooit twee tegelijk (8/12, "naar Plugins en alles blijft laden"): loopt de vorige aanvraag nog,
// dan slaat een ronde over. Vroeger kwam er elke ronde (en bij elke terugkeer naar het tabblad)
// een nieuwe bij; antwoordt de server traag, dan stapelden die zich op tot de browser geen
// verbinding meer vrij had (hooguit 6 per site) en bleef de hele app laden. Weg van de pagina
// breekt de aanvraag af, met timeoutMs ook als hij te lang duurt (de load krijgt het signaal).

import { useCallback, useEffect, useRef, useState } from "react";

export interface Polled<T> {
  data: T | null;
  error: unknown;
  /** Nu opnieuw (bijv. na een wijziging): een aanvraag die nog loopt, wordt afgebroken */
  reload(): Promise<void>;
}

export interface PollOptions {
  /** Zo lang (ms) mag één aanvraag duren; daarna afgebroken, error is dan een PollTimeout. */
  timeoutMs?: number;
}

/** De aanvraag kreeg geen antwoord binnen timeoutMs. */
export class PollTimeout extends Error {
  // errorText vertaalt op code (web/src/i18n/errors/common.ts); de message is het Nederlands
  readonly code = "poll_timeout";
  readonly params: { seconds: number };

  constructor(readonly ms: number) {
    super(`Geen antwoord binnen ${Math.round(ms / 1000)} s`);
    this.name = "PollTimeout";
    this.params = { seconds: Math.round(ms / 1000) };
  }
}

export function usePolling<T>(
  load: (signal: AbortSignal) => Promise<T>,
  intervalMs: number,
  options: PollOptions = {},
): Polled<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const latest = useRef(load);
  const running = useRef<AbortController | null>(null);
  const timeoutMs = options.timeoutMs ?? 0;
  useEffect(() => {
    latest.current = load;
  });

  const run = useCallback(
    async (force: boolean) => {
      const busy = running.current;
      if (busy && !force) return; // de vorige loopt nog: deze ronde over
      busy?.abort();
      const controller = new AbortController();
      running.current = controller;
      let timedOut = false;
      const timer =
        timeoutMs > 0
          ? setTimeout(() => {
              timedOut = true;
              controller.abort();
              // Ook als de load het signaal niet gebruikt: de melding meteen
              if (running.current === controller) setError(new PollTimeout(timeoutMs));
            }, timeoutMs)
          : undefined;
      try {
        const value = await latest.current(controller.signal);
        if (running.current !== controller) return; // afgebroken of vervangen
        setData(value);
        setError(null);
      } catch (e) {
        if (running.current === controller) setError(timedOut ? new PollTimeout(timeoutMs) : e);
      } finally {
        clearTimeout(timer);
        if (running.current === controller) running.current = null;
      }
    },
    [timeoutMs],
  );

  const reload = useCallback(() => run(true), [run]);

  // Weg van de pagina: wat nog loopt afbreken (de verbinding komt vrij)
  useEffect(
    () => () => {
      const busy = running.current;
      running.current = null;
      busy?.abort();
    },
    [],
  );

  useEffect(() => {
    let timer: ReturnType<typeof setInterval> | null = null;
    const tick = () => void run(false);
    const start = () => {
      if (timer === null && intervalMs > 0) timer = setInterval(tick, intervalMs);
    };
    const stop = () => {
      if (timer !== null) clearInterval(timer);
      timer = null;
    };
    const onVisibility = () => {
      if (document.hidden) stop();
      else {
        tick();
        start();
      }
    };
    tick();
    if (!document.hidden) start();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      stop();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [intervalMs, run]);

  return { data, error, reload };
}
