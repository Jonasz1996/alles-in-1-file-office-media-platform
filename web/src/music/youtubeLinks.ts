// Muziek → YouTube (Jonas 8-12): wat een geplakte tekst is. Een link naar een afspeellijst
// (…list=…) of zijn id opent die lijst om hem in één keer te downloaden; een kanaal (…/channel/UC…,
// …/@naam of @naam) opent de kanaalpagina. De server herkent dezelfde vormen
// (api/app/routers/youtube.py: _LIST_IN_URL, _LIST_ALONE, _CHANNEL en _HANDLE).

const LIST_IN_URL = /(?:^|[?&#])list=([A-Za-z0-9_-]{10,64})(?:$|[&#])/;
const LIST_ALONE = /^(?:PL|OLAK5uy_|UU|FL|LL|OL)[A-Za-z0-9_-]{8,62}$/;
const CHANNEL = /(?:^|\/channel\/)UC[A-Za-z0-9_-]{22}(?:$|[/?#])/;
const HANDLE = /(?:^|\/)@[A-Za-z0-9._-]{3,100}(?:$|[/?#])/;

/** "list" voor een afspeellijst, "channel" voor een kanaal, anders null (gewoon zoeken). Een Mix
 * (list=RD…) naast een video (v=…) is die video: zo kopieert YouTube een link tijdens een Mix. */
export function linkKind(text: string): "list" | "channel" | null {
  const q = text.trim();
  const list = LIST_IN_URL.exec(q);
  if (list && !(list[1].startsWith("RD") && /[?&]v=/.test(q))) return "list";
  if (LIST_ALONE.test(q)) return "list";
  if (CHANNEL.test(q) || HANDLE.test(q)) return "channel";
  return null;
}
