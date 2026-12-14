// Dubbeltik op een aanraakscherm (backlog 9), zoals YouTube: dubbeltik links = 10 s terug,
// rechts = 10 s vooruit; elke volgende tik op dezelfde kant kort daarna telt er weer 10 bij.
// Dubbeltik in het midden = volledig scherm (zoals dubbelklik met de muis). Eén tik doet wat hij
// altijd deed (spelen/pauze), maar pas na DOUBLE_MS: zo weet de speler dat er geen tweede komt.
// Alleen voor aanraken; de muis houdt click en dblclick.

export const DOUBLE_MS = 300;
/** Hoe lang na een sprong een tik op dezelfde kant nog een sprong is */
export const STREAK_MS = 700;
export const STEP_S = 10;

export type Zone = "left" | "middle" | "right";

export type TapAction = { kind: "single" } | { kind: "seek"; by: number; zone: Zone } | { kind: "full" };

export function zoneOf(x: number, width: number): Zone {
  if (!(width > 0)) return "middle";
  if (x < width / 3) return "left";
  if (x > (width * 2) / 3) return "right";
  return "middle";
}

export class Taps {
  private last: { zone: Zone; at: number } | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private streak: { zone: Zone; at: number } | null = null;

  constructor(private readonly act: (a: TapAction) => void) {}

  tap(x: number, width: number, now: number): void {
    const zone = zoneOf(x, width);
    // In een reeks sprongen: elke tik op dezelfde kant is meteen weer 10 s
    if (this.streak && zone !== "middle" && zone === this.streak.zone && now - this.streak.at <= STREAK_MS) {
      this.streak = { zone, at: now };
      this.act({ kind: "seek", by: zone === "left" ? -STEP_S : STEP_S, zone });
      return;
    }
    this.streak = null;
    if (this.last && this.timer && now - this.last.at <= DOUBLE_MS && zone === this.last.zone) {
      this.cancel();
      this.last = null;
      if (zone === "middle") {
        this.act({ kind: "full" });
      } else {
        this.streak = { zone, at: now };
        this.act({ kind: "seek", by: zone === "left" ? -STEP_S : STEP_S, zone });
      }
      return;
    }
    this.cancel();
    this.last = { zone, at: now };
    this.timer = setTimeout(() => {
      this.timer = null;
      this.last = null;
      this.act({ kind: "single" });
    }, DOUBLE_MS);
  }

  cancel(): void {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
  }
}
