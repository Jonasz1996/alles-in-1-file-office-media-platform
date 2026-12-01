// Casten naar de tv via de Remote Playback API (backlog 17), zoals Plex en Jellyfin: Chrome op
// Android en op de pc stuurt de video naar een Chromecast of een tv met Cast. Dat kan alleen bij
// een gewoon bestand (direct afspelen): met MSE (remux, transcode) weigert de browser remote
// playback. De tv haalt het adres van de sessie zelf op, dus hij moet de server kunnen bereiken
// (LAN of het publieke domein).

export type CastState = "disconnected" | "connecting" | "connected";

export interface RemoteLike {
  readonly state: CastState;
  prompt(): Promise<void>;
  watchAvailability(cb: (available: boolean) => void): Promise<number>;
  cancelWatchAvailability(id?: number): Promise<void>;
  addEventListener(type: "connect" | "connecting" | "disconnect", fn: () => void): void;
  removeEventListener(type: "connect" | "connecting" | "disconnect", fn: () => void): void;
}

/** video.remote, of null als de browser de Remote Playback API niet kent of hij uit staat. */
export function remoteOf(v: HTMLVideoElement | null): RemoteLike | null {
  const el = v as (HTMLVideoElement & { remote?: RemoteLike; disableRemotePlayback?: boolean }) | null;
  if (!el?.remote || el.disableRemotePlayback) return null;
  return el.remote;
}

/** Tonen we de knop? Alleen bij het bestand, met een toestel in de buurt (of al verbonden). */
export function castButton(kind: string | null, remote: RemoteLike | null, available: boolean): boolean {
  if (!remote) return false;
  if (remote.state !== "disconnected") return true;
  return kind === "file" && available;
}

/** Volg of er een toestel is. Een browser die het niet kan volgen (NotSupportedError): de knop
 *  mag er dan staan, prompt() toont zelf of er iets is. Geeft een functie om te stoppen. */
export function watchCast(remote: RemoteLike, cb: (available: boolean) => void): () => void {
  let id: number | null = null;
  let stopped = false;
  remote
    .watchAvailability((a) => {
      if (!stopped) cb(a);
    })
    .then((n) => {
      id = n;
      if (stopped) void remote.cancelWatchAvailability(n).catch(() => {});
    })
    .catch(() => {
      if (!stopped) cb(true);
    });
  return () => {
    stopped = true;
    if (id !== null) void remote.cancelWatchAvailability(id).catch(() => {});
  };
}
