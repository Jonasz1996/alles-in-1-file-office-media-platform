// Gaming (plugin gaming)
const nl = {
  title: "Gaming",
  intro: "Speel de spellen van je eigen pc (Sunshine) in de browser, met Moonlight Web.",
  check: "Opnieuw kijken",
  reload: "Opnieuw laden",
  play: "Spelen",
  own: "In eigen venster",
  fullscreen: "Volledig scherm",
  fullscreenFailed: "Volledig scherm lukt niet in deze browser.",
  frame: "Moonlight Web",
  hint: "Klik in het beeld van een spel: het scherm gaat vol en de muis zit vast. Esc (ingedrukt houden) laat los.",
  noHelper:
    "Spellen openen in een nieuw tabblad: de aanvulling van media ontbreekt nog in Moonlight Web. Werk de container bij (infra/gaming).",
  blocked: "De browser hield Moonlight Web tegen. Herlaad de pagina (Ctrl+Shift+R) of open het in een eigen venster.",
  mixed:
    "Media draait via https en Moonlight Web via http: zo toont de browser het niet in de pagina. Zet Moonlight Web met https achter je proxy (zie infra/gaming) of speel in een eigen venster.",
  site: "Moonlight Web staat op een ander domein dan media en kan dan in de pagina niet inloggen. Open media en Moonlight Web via hetzelfde domein (bv. media.<domein> en moonlight.<domein>) of speel in een eigen venster.",
  state: {
    ok: "Moonlight Web staat klaar.",
    down: "Moonlight Web antwoordt niet. Staat de container aan?",
    unset: "Moonlight Web is nog niet ingesteld.",
  },
  setUp: "Instellen bij Beheer → Plugins → Gaming (Moonlight)",
  askAdmin: "Vraag de beheerder om Moonlight Web in te stellen.",
  howTitle: "Zo werkt het",
  how1: "Op je gaming-pc draait Sunshine; Moonlight Web is een losse container in het netwerk.",
  how2: "Moonlight Web staat hierboven in de pagina. Log in en kies je pc.",
  how2Own: "Spelen opent Moonlight Web in een eigen venster. Log in en kies je pc.",
  how3: "De eerste keer: klik op het pc-icoon en vul de code in op de PIN-pagina van Sunshine.",
  how4: "Kies een spel en klik in het beeld: volledig scherm, de muis vast. Een controller werkt meteen (via https).",
  outside:
    "Streamen gaat via WebRTC over UDP 40000-40100. Buiten huis heb je daar een TURN-server of open poorten voor nodig.",
};

export default nl;
