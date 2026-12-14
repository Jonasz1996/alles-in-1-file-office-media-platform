import { locale } from "../../i18n";

/** Een foutmelding van een tool in de taal van de app (tweetaligheid, webcheck 14/12 ronde 2). */
export function say(nl: string, en: string): string {
  return locale() === "en" ? en : nl;
}
