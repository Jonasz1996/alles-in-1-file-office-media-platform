// Technische uitleg (plugin uitleg, docs/uitleg.md): welke uitleg bij welke pagina hoort en welke
// plugins erbij horen. De teksten zelf staan in het woordenboek uitleg (nl/en).

export const TOPIC_IDS = [
  "bestanden",
  "delen",
  "zoeken",
  "fotos",
  "office",
  "media",
  "afspelen",
  "verzoeken",
  "torrents",
  "upscale",
  "whisper",
  "live",
  "muziek",
  "games",
  "boeken",
  "gaming",
  "rustdesk",
  "printers",
  "browser",
  "nas",
  "berichten",
  "inzichten",
  "agenda",
  "taken",
  "tools",
  "sport",
  "camera",
  "websites",
  "budget",
  "webscraper",
  "assistent",
  "cluster",
] as const;

export type TopicId = (typeof TOPIC_IDS)[number];

export interface Topic {
  id: TopicId;
  /** Paden waar deze uitleg bij hoort (de eerste die past wint). */
  paths: readonly RegExp[];
  /** Plugins waar dit onderwerp van afhangt: de dialoog toont of ze aan staan. */
  plugins: readonly string[];
}

export const TOPICS: readonly Topic[] = [
  { id: "verzoeken", paths: [/^\/media\/verzoeken/], plugins: ["mediabeheer"] },
  { id: "torrents", paths: [/^\/media\/torrents/], plugins: ["mediabeheer"] },
  { id: "afspelen", paths: [/^\/kijken\//, /^\/tv/], plugins: [] },
  { id: "media", paths: [/^\/media/], plugins: ["upscale", "whisper"] },
  { id: "upscale", paths: [], plugins: ["upscale"] },
  { id: "whisper", paths: [], plugins: ["whisper"] },
  { id: "live", paths: [/^\/live/], plugins: ["iptv"] },
  { id: "muziek", paths: [/^\/muziek/], plugins: ["lidarr", "youtube"] },
  { id: "games", paths: [/^\/games/], plugins: ["games", "mediabeheer"] },
  { id: "boeken", paths: [/^\/boeken/], plugins: ["boeken", "mediabeheer", "tpb"] },
  { id: "gaming", paths: [/^\/gaming/], plugins: ["gaming"] },
  { id: "rustdesk", paths: [/^\/op-afstand/], plugins: ["rustdesk"] },
  { id: "printers", paths: [/^\/printers/], plugins: ["printserver"] },
  { id: "browser", paths: [/^\/browser/], plugins: ["chromium"] },
  { id: "zoeken", paths: [/^\/zoeken/], plugins: [] },
  { id: "delen", paths: [/^\/gedeeld/], plugins: ["nas-shares"] },
  { id: "fotos", paths: [/^\/fotos/, /^\/albums?/], plugins: ["gezichten"] },
  { id: "office", paths: [/^\/bewerken\//], plugins: [] },
  { id: "berichten", paths: [/^\/mail/, /^\/pushmeldingen/], plugins: ["mail", "ntfy", "ntfy-client"] },
  { id: "inzichten", paths: [/^\/inzichten/, /^\/beheer\/inzichten/], plugins: ["inzichten"] },
  { id: "agenda", paths: [/^\/agenda/], plugins: ["agenda", "nextcloud"] },
  { id: "taken", paths: [/^\/taken/], plugins: ["taken", "agenda", "ntfy", "mail"] },
  { id: "tools", paths: [/^\/tools/, /^\/studio/], plugins: ["tools"] },
  { id: "sport", paths: [/^\/sport/], plugins: ["sport"] },
  { id: "camera", paths: [/^\/camera/], plugins: ["camera"] },
  { id: "websites", paths: [/^\/websites/], plugins: ["websites", "ntfy", "mail"] },
  { id: "budget", paths: [/^\/budget/], plugins: ["budget", "thuis-kosten"] },
  { id: "webscraper", paths: [/^\/webscraper/], plugins: ["webscraper", "ntfy", "mail"] },
  { id: "assistent", paths: [], plugins: ["assistent"] },
  { id: "cluster", paths: [/^\/beheer/], plugins: [] },
  { id: "nas", paths: [], plugins: ["nas", "nas-shares", "nas-smb", "nas-nfs", "nas-sftp", "nas-ftp", "nextcloud"] },
  { id: "bestanden", paths: [/^\/$/, /^\/map\//, /^\/prullenbak/, /^\/recent/, /^\/favorieten/, /^\/dubbel/], plugins: ["virusscan"] },
];

/** De uitleg voor dit pad, of null (dan toont de dialoog de lijst). */
export function topicFor(path: string): Topic | null {
  return TOPICS.find((tp) => tp.paths.some((re) => re.test(path))) ?? null;
}

/** De onderwerpen in leesvolgorde (zoals TOPIC_IDS). */
export function ordered(): Topic[] {
  return TOPIC_IDS.map((id) => TOPICS.find((tp) => tp.id === id) as Topic);
}

/** Een tekst met regels ("\n") als lijst, zonder lege regels. */
export function lines(text: string): string[] {
  return text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
}
