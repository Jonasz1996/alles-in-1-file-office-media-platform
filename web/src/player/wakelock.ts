// Het scherm blijft aan zolang een video speelt (Screen Wake Lock, backlog 5). Op een gsm ging
// het scherm na 30 s uit midden in een film. Het slot vervalt vanzelf als het tabblad verborgen
// wordt; bij terugkeer vragen we het opnieuw, zolang er nog gespeeld wordt. Een browser zonder
// Wake Lock (of die het weigert, bv. op batterijbesparing): niets aan de hand, gewoon zonder.

export interface Sentinel {
  release(): Promise<void>;
  addEventListener?(type: "release", fn: () => void): void;
}

export interface WakeEnv {
  /** navigator.wakeLock.request("screen"); null zonder Wake Lock */
  request: (() => Promise<Sentinel>) | null;
  visible(): boolean;
}

export class ScreenAwake {
  private sentinel: Sentinel | null = null;
  private pending = false;
  private wanted = false;

  constructor(private readonly env: WakeEnv) {}

  /** true: het scherm moet aan blijven (er speelt iets); false: mag weer uit. */
  want(on: boolean): void {
    this.wanted = on;
    if (on) void this.take();
    else this.drop();
  }

  /** Na visibilitychange: het slot is weg als de pagina verborgen was. */
  resume(): void {
    if (this.wanted && !this.sentinel) void this.take();
  }

  get held(): boolean {
    return this.sentinel !== null;
  }

  private async take(): Promise<void> {
    const request = this.env.request;
    if (!request || this.sentinel || this.pending || !this.env.visible()) return;
    this.pending = true;
    try {
      const s = await request();
      if (!this.wanted) {
        await s.release().catch(() => {});
        return;
      }
      this.sentinel = s;
      s.addEventListener?.("release", () => {
        if (this.sentinel === s) this.sentinel = null;
      });
    } catch {
      // geweigerd (batterijbesparing, geen gebruikersgebaar): zonder slot verder
    } finally {
      this.pending = false;
    }
  }

  private drop(): void {
    const s = this.sentinel;
    this.sentinel = null;
    if (s) void s.release().catch(() => {});
  }
}

export function browserWakeEnv(): WakeEnv {
  const wl = (navigator as Navigator & { wakeLock?: { request(t: "screen"): Promise<Sentinel> } }).wakeLock;
  return {
    request: wl ? () => wl.request("screen") : null,
    visible: () => document.visibilityState === "visible",
  };
}
