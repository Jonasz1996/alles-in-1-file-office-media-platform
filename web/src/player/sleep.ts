// Slaaptimer (backlog 16), zoals Plex: stop na deze aflevering, of na 15, 30, 45 of 60 minuten
// kijken. "Na deze aflevering": de volgende start niet vanzelf (ook niet na het aftellen). Na de
// minuten pauzeert de speler. De timer geldt voor deze speler en wordt niet onthouden.

export type SleepChoice = "off" | "episode" | 15 | 30 | 45 | 60;

export const SLEEP_CHOICES: readonly SleepChoice[] = ["off", "episode", 15, 30, 45, 60];

/** Het moment (ms, Date.now) waarop de speler pauzeert, of null. */
export function sleepDeadline(choice: SleepChoice, now: number): number | null {
  return typeof choice === "number" ? now + choice * 60_000 : null;
}

/** Hele minuten tot de deadline (naar boven afgerond, minstens 0). */
export function minutesLeft(deadline: number, now: number): number {
  return Math.max(0, Math.ceil((deadline - now) / 60_000));
}

/** Mag de volgende aflevering vanzelf starten? */
export function autoNextAllowed(autoNext: boolean, choice: SleepChoice): boolean {
  return autoNext && choice !== "episode";
}
