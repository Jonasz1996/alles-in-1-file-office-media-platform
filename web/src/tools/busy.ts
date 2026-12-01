// Zware tools: hooguit één tegelijk per gebruiker. Ons eigen voorwerk (aantal pagina's,
// voorbeelden) kan die plek nog even hebben; dan geeft de server 429 en proberen we het zo opnieuw.
// api.rawRequest gooit bij elke niet-2xx een ApiError, dus de 429 komt als fout, niet als antwoord.
import { ApiError } from "../api";

export const BUSY_TRIES = 5;
export const BUSY_WAIT_MS = 700;

const sleep = (ms: number) => new Promise<void>((done) => setTimeout(done, ms));

interface Busy {
  tries: number;
  wait: number;
  alive: () => boolean;
}

/** Doe `send` opnieuw zolang het 429 geeft (hooguit `tries` keer in totaal); `alive` false stopt
 * het wachten (de component is weg). Andere fouten en de laatste 429 gaan gewoon door. */
export async function whenFree<T>(
  send: () => Promise<T>,
  { tries = BUSY_TRIES, wait = BUSY_WAIT_MS, alive = (): boolean => true }: Partial<Busy> = {},
): Promise<T> {
  for (let attempt = 1; ; attempt++) {
    try {
      return await send();
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 429) || attempt >= tries || !alive()) throw e;
    }
    await sleep(wait);
  }
}
