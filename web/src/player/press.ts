// Lang drukken op een aanraakscherm = 2× zolang je drukt (backlog 15), zoals YouTube. Na HOLD_MS
// met de vinger stil op het beeld gaat de video op 2×; bij loslaten terug naar de gekozen
// snelheid. Een lange druk telt niet als tik (geen pauze). Schuift de vinger meer dan MOVE_PX,
// dan is het geen lange druk (scrollen, de tijdbalk).

export const HOLD_MS = 500;
export const MOVE_PX = 12;
export const HOLD_RATE = 2;

export class LongPress {
  private timer: ReturnType<typeof setTimeout> | null = null;
  private start: { x: number; y: number } | null = null;
  private active = false;

  constructor(
    private readonly begin: () => void,
    private readonly end: () => void,
  ) {}

  down(x: number, y: number): void {
    this.cancel();
    this.start = { x, y };
    this.timer = setTimeout(() => {
      this.timer = null;
      this.active = true;
      this.begin();
    }, HOLD_MS);
  }

  move(x: number, y: number): void {
    if (!this.start || this.active) return;
    if (Math.hypot(x - this.start.x, y - this.start.y) > MOVE_PX) this.cancel();
  }

  /** Vinger los; true als het een lange druk was (dan is het geen tik). */
  up(): boolean {
    const was = this.active;
    this.cancel();
    return was;
  }

  cancel(): void {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.start = null;
    if (this.active) {
      this.active = false;
      this.end();
    }
  }
}
