// Wat Jarvis hoort en zegt, als tekst: het wekwoord, ja/nee, stoppen, ruis van whisper, en een
// antwoord omzetten naar iets om voor te lezen (in zinnen, zodat het voorlezen kan beginnen terwijl
// het model nog schrijft). Nederlands en Engels. Puur, getest in jarvis.test.ts.

export type Lang = "nl" | "en";

/** Kleine letters, zonder accenten en leestekens, enkele spaties. */
export function normalize(text: string): string {
  return text
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9' ]+/g, " ")
    .replace(/'/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

export function distance(a: string, b: string): number {
  if (a === b) return 0;
  const row = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    let prev = row[0];
    row[0] = i;
    for (let j = 1; j <= b.length; j++) {
      const cur = row[j];
      row[j] = Math.min(row[j] + 1, row[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1));
      prev = cur;
    }
  }
  return row[b.length];
}

// Hoe whisper "Jarvis" vaak verkeerd schrijft (vooral met een Vlaamse of Nederlandse tongval)
const SOUNDS_LIKE: Record<string, readonly string[]> = {
  jarvis: ["jervis", "jarvus", "jarviss", "jarves", "jarfis", "jarwis", "javis", "charvis", "garvis", "harvis", "yarvis", "jaarvis", "jarvies", "jarviz"],
};
// Wat er vóór de naam mag staan
const GREETING = new Set(["he", "hey", "hee", "hei", "hi", "hoi", "hallo", "hello", "ok", "oke", "okay", "yo", "dag", "zeg", "ey", "hej"]);

function nameLike(word: string, name: string): boolean {
  if (word === name) return true;
  if (SOUNDS_LIKE[name]?.includes(word)) return true;
  // Eén letter fout mag bij een naam van 5+ letters, twee bij 8+
  const allowed = name.length >= 8 ? 2 : name.length >= 5 ? 1 : 0;
  return Math.abs(word.length - name.length) <= allowed && distance(word, name) <= allowed;
}

export interface Wake {
  /** De naam gehoord */
  woke: boolean;
  /** Wat er na de naam gezegd werd (de vraag, als die al in hetzelfde stuk zat) */
  rest: string;
}

/** Werd Jarvis aangesproken? De naam moet vooraan staan (na hoogstens een groet), zodat een zin
 * waarin de naam toevallig valt hem niet wekt. Een naam van twee woorden kan ook. */
export function wake(text: string, name = "Jarvis"): Wake {
  const words = normalize(text).split(" ").filter(Boolean);
  const parts = normalize(name).split(" ").filter(Boolean);
  if (!words.length || !parts.length) return { woke: false, rest: "" };
  for (let start = 0; start <= Math.min(2, words.length - parts.length); start++) {
    if (words.slice(0, start).some((w) => !GREETING.has(w))) break;
    if (parts.every((p, i) => nameLike(words[start + i], p))) {
      // De rest uit de oorspronkelijke tekst (met hoofdletters en leestekens), na de naam
      return { woke: true, rest: restAfter(text, start + parts.length) };
    }
  }
  return { woke: false, rest: "" };
}

function restAfter(text: string, words: number): string {
  const tokens = text.trim().split(/\s+/);
  let seen = 0;
  let i = 0;
  for (; i < tokens.length && seen < words; i++) if (normalize(tokens[i])) seen++;
  return tokens
    .slice(i)
    .join(" ")
    .replace(/^[\s,.!?;:-]+/, "")
    .trim();
}

const YES = [
  "ja", "jaja", "jawel", "jep", "yep", "ok", "oke", "okay", "goed", "prima", "zeker", "graag", "doe maar", "doe het",
  "ga je gang", "ga maar", "akkoord", "in orde", "correct", "klopt", "yes", "yeah", "sure", "go ahead", "do it",
  "please do", "affirmative", "alright", "all right",
];
const NO = [
  "nee", "neen", "nein", "niet", "niet doen", "nooit", "annuleer", "annuleren", "stop", "laat maar", "liever niet",
  "no", "nope", "dont", "do not", "cancel", "never mind", "nevermind", "abort",
];

function has(text: string, phrases: readonly string[]): boolean {
  const t = ` ${normalize(text)} `;
  return phrases.some((p) => t.includes(` ${p} `));
}

/** Een antwoord op "Zal ik dat doen?": ja, nee of onduidelijk (null). Nee wint bij twijfel
 * ("ja, nee, niet doen"). */
export function yesNo(text: string): "ja" | "nee" | null {
  if (has(text, NO)) return "nee";
  if (has(text, YES)) return "ja";
  return null;
}

const STOP = [
  "stop", "stoppen", "hou op", "zwijg", "stil", "laat maar", "bedankt", "dank je", "dank u", "dankjewel", "merci",
  "dat is alles", "dat was het", "tot straks", "slaap", "ga slapen", "thanks", "thank you", "that is all",
  "thats all", "never mind", "nevermind", "go to sleep", "be quiet", "shut up", "goodbye", "bye",
];

/** Wil de gebruiker het gesprek stoppen? Alleen als de hele zin (bijna) alleen dat is. */
export function isStop(text: string): boolean {
  const n = normalize(text);
  if (!n || n.split(" ").length > 4) return false;
  return has(n, STOP);
}

// Wat whisper verzint bij stilte of ruis (het werd getraind op ondertitels)
const NOISE = [
  /^(\W|_)*$/,
  /ondertitel(d|ing)/i,
  /ondertiteling/i,
  /bedankt voor het (kijken|luisteren)/i,
  /thank(s| you) for watching/i,
  /^(thank you|thanks|you|bye|uh|um|hmm|mm|eh|uhm)\W*$/i,
  /amara\.org/i,
  /tv gelderland/i,
  /^\[.*\]$|^\(.*\)$/,
];

/** Tekst die geen echte spraak is (stilte, muziek, een verzonnen ondertitelregel). */
export function isNoise(text: string): boolean {
  const t = text.trim();
  return !t || NOISE.some((r) => r.test(t));
}

/** Een antwoord van het model om voor te lezen: zonder opmaak, code, links en emoji. */
export function speakable(md: string): string {
  return (
    md
      // Codeblokken en tabellen lezen we niet voor
      .replace(/```[\s\S]*?(```|$)/g, " ")
      .replace(/^\s*\|.*\|\s*$/gm, " ")
      .replace(/`([^`]*)`/g, "$1")
      // [tekst](adres) → tekst; losse adressen weg
      .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
      .replace(/https?:\/\/\S+/g, " ")
      // Koppen, opsommingen, nadruk
      .replace(/^\s{0,3}#{1,6}\s+/gm, "")
      .replace(/^\s*(?:[-*+•]|\d+[.)])\s+/gm, "")
      .replace(/(\*\*|__|\*|_|~~)(\S(?:.*?\S)?)\1/g, "$2")
      .replace(/[*_#>~]/g, " ")
      // Emoji en andere pictogrammen
      .replace(/[\p{Extended_Pictographic}\u{FE0F}\u{200D}]/gu, "")
      // Een regel zonder leesteken op het einde: een korte pauze
      .replace(/([^.!?:;,\s])\s*\n+/g, "$1. ")
      .replace(/\s+/g, " ")
      .trim()
  );
}

/** De zinnen die klaar zijn om voor te lezen, en wat er nog geschreven wordt. Een punt in een getal
 * (3.5) of een afkorting (bv., e.g.) is geen einde van een zin. */
export function sentences(text: string): { done: string[]; rest: string } {
  const done: string[] = [];
  const re = /[.!?…]+["')\]]*(\s+|$)/g;
  let from = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    const end = m.index + m[0].length;
    if (!m[1]) break; // het einde van de tekst: misschien komt er nog iets (3.5, ...)
    const before = text.slice(from, m.index);
    if (/\b(bv|bijv|ca|nr|vb|dr|mr|mevr|e\.g|i\.e|etc|vs|st)$/i.test(before)) continue;
    const s = text.slice(from, end).trim();
    if (s) done.push(s);
    from = end;
  }
  return { done, rest: text.slice(from) };
}

/** Wat Jarvis zelf zegt (in de taal van de vraag). */
export const SAY: Record<Lang, { confirm: string; again: string; offline: string; sleep: string; problem: string }> = {
  nl: {
    confirm: "Zal ik dat doen? Zeg ja of nee.",
    again: "Ik verstond je niet. Ja of nee?",
    offline: "De AI-server is nu niet bereikbaar.",
    sleep: "Tot straks.",
    problem: "Dat lukte niet.",
  },
  en: {
    confirm: "Shall I go ahead? Say yes or no.",
    again: "I didn't catch that. Yes or no?",
    offline: "The AI server is not reachable right now.",
    sleep: "Talk to you later.",
    problem: "That didn't work.",
  },
};
