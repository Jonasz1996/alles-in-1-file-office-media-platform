// Tekst-hulpjes uit IT-Tools: numeronym (i18n), tekst deels verbergen en de tekens van een
// tekst bekijken (Unicode).

/** "internationalization" -> "i18n"; per woord, korte woorden blijven. */
export function numeronym(text: string): string {
  return text.replace(/\p{L}[\p{L}\p{N}]*/gu, (w) => {
    const chars = [...w];
    return chars.length < 4 ? w : `${chars[0]}${chars.length - 2}${chars[chars.length - 1]}`;
  });
}

/** Alles behalve de eerste `keep` en laatste `keepEnd` tekens vervangen; spaties optioneel. */
export function obfuscate(text: string, keep = 4, keepEnd = 0, mark = "*", keepSpaces = true): string {
  const chars = [...text];
  return chars
    .map((c, i) => (i < keep || i >= chars.length - keepEnd || (keepSpaces && /\s/.test(c)) ? c : mark))
    .join("");
}

export interface CharInfo {
  char: string;
  code: string;
  utf8: string;
  kind: string;
}

const KINDS: [RegExp, string][] = [
  [/\p{Lu}/u, "upper"],
  [/\p{Ll}/u, "lower"],
  [/\p{L}/u, "letter"],
  [/\p{N}/u, "digit"],
  [/\p{Zs}/u, "space"],
  [/\p{Cc}|\p{Cf}/u, "control"],
  [/\p{P}/u, "punct"],
  [/\p{S}/u, "symbol"],
  [/\p{M}/u, "mark"],
];

/** Per teken: U+-code, de UTF-8-bytes en de soort (ook onzichtbare tekens als U+200B). */
export function inspectChars(text: string, max = 500): CharInfo[] {
  const enc = new TextEncoder();
  return [...text].slice(0, max).map((char) => {
    const cp = char.codePointAt(0) ?? 0;
    return {
      char,
      code: `U+${cp.toString(16).toUpperCase().padStart(4, "0")}`,
      utf8: [...enc.encode(char)].map((b) => b.toString(16).toUpperCase().padStart(2, "0")).join(" "),
      kind: KINDS.find(([re]) => re.test(char))?.[1] ?? "misc",
    };
  });
}
