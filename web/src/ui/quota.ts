// BACKLOG punt 9: wanneer Bestanden waarschuwt dat je opslag bijna vol is.

/** Is de opslag bijna vol (90 % of meer van een limiet)? Zonder limiet (0) nooit. */
export function quotaFull(used: number, quota: number): boolean {
  return quota > 0 && used / quota >= 0.9;
}
