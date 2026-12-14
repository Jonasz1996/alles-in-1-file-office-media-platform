// Zoeken op /tools met een tikfout: een woord van 4 letters of meer mag één fout hebben (een
// letter anders, te veel, te weinig of twee omgewisseld: "hiec" vindt "heic"), tegen een woord
// in de tekst of het begin ervan. Exacte treffers gaan voor.

/** Afstand met omwisselen (optimal string alignment), maar stopt boven `max`. */
export function distance(a: string, b: string, max = 1): number {
  if (Math.abs(a.length - b.length) > max) return max + 1;
  const rows: number[][] = [Array.from({ length: b.length + 1 }, (_, j) => j)];
  for (let i = 1; i <= a.length; i++) {
    const row = [i];
    let best = i;
    for (let j = 1; j <= b.length; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      let v = Math.min(rows[i - 1][j] + 1, row[j - 1] + 1, rows[i - 1][j - 1] + cost);
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) v = Math.min(v, rows[i - 2][j - 2] + 1);
      row.push(v);
      best = Math.min(best, v);
    }
    if (best > max) return max + 1;
    rows.push(row);
  }
  return rows[a.length][b.length];
}

/** 2 = exact (een deel van de tekst), 1 = met één tikfout, 0 = niet. */
export function wordScore(hay: string, word: string): number {
  if (hay.includes(word)) return 2;
  if (word.length < 4) return 0;
  for (const token of hay.split(/[^a-z0-9]+/)) {
    if (token.length < 3) continue;
    if (distance(word, token) <= 1) return 1;
    if (token.length > word.length && distance(word, token.slice(0, word.length)) <= 1) return 1;
  }
  return 0;
}

/** Alle woorden moeten passen; de score is de laagste (exact gaat voor tikfout). */
export function score(hay: string, words: string[]): number {
  let low = 2;
  for (const w of words) {
    low = Math.min(low, wordScore(hay, w));
    if (!low) return 0;
  }
  return low;
}
