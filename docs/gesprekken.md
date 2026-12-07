# Gesprekken (plugin `gesprekken`)

Stand: 7-12-2026. Vraag van Jonas: "een chat/video-app zoals Nextcloud Talk, WhatsApp, Messenger +
integratie Android-app". Eigen code, geen Nextcloud Talk, Matrix of coturn.

## Wat het kan

- **Gesprekken** met één persoon (1-op-1, per paar maar één) of een **groep** (naam, beheerder die
  mensen toevoegt of eruit zet, zelf weggaan; er is altijd een beheerder).
- **Berichten**: tekst (Enter verstuurt, Shift+Enter een nieuwe regel), eigen bericht bewerken of
  weghalen ("Dit bericht is verwijderd"), "… typt…", oudere berichten laden.
- **Gelezen-status** zoals WhatsApp: ✓ verzonden, ✓✓ ontvangen (een toestel kreeg het binnen),
  blauwe ✓✓ gelezen (in een groep: door iedereen; de tooltip zegt door wie). Het aantal ongelezen
  staat in de lijst.
- **Bestanden delen**: een bestand of map uit Bestanden, of van het toestel (dat komt in de map
  *Gesprekken* in je Bestanden). Elk ander lid krijgt een gewone deling om te bekijken, zoals
  Nextcloud Talk: het staat ook bij Gedeeld met mij en opent in de gewone viewer. Een foto of video
  toont een miniatuur. Delen intrekken = bij Delen in Bestanden.
- **Bellen** met geluid of video, 1-op-1 en in een groep (iedereen met iedereen, goed tot een
  handvol mensen), microfoon en camera uit/aan, scherm delen. Het belscherm staat in de schil: een
  oproep komt op elke pagina binnen (met beltoon) en loopt door als je verder klikt. Niemand neemt
  op binnen 45 s: *gemiste oproep*. In het gesprek staat een regel met de duur.
- **Meldingen**: een nieuw bericht geeft een melding (belletje, en via de plugins ntfy en mail een
  pushmelding) voor wie nergens live verbonden is; een oproep altijd (prioriteit 5 in ntfy: de
  telefoon gaat over), een gemiste oproep ook. *Meldingen dempen* per gesprek.
- **Android-app** (0.3.0): tabblad *Gesprekken*, zie hieronder.

Gasten (rol guest) kunnen niet chatten.

## Hoe het werkt

- API: `api/app/routers/gesprekken.py` (lijst van routes bovenaan), oproepen en opruimtaak:
  `api/app/gesprekken.py`. Tabellen `chat_room`, `chat_member` (gelezen tot, ontvangen tot,
  gedempt, rol), `chat_message` (oplopend nummer) — migratie 0050.
- **Live** via de bestaande stroom `/api/v1/events` (Server-Sent Events): `chat.message`,
  `chat.changed`, `chat.read`, `chat.typing`, `chat.room`, en voor bellen `call.ring`,
  `call.joined`, `call.left`, `call.declined`, `call.signal`, `call.ended`. Geen WebSocket nodig:
  serve.py laat alleen de office-tunnel als WebSocket toe, en de signalen van WebRTC (offer, answer,
  ICE-kandidaten) zijn een handvol kleine berichten per oproep: de browser stuurt ze met
  `POST …/oproep/signaal`, het platform zet ze op de stroom van die ene ontvanger.
- **Oproepen** staan in het geheugen van het proces (zoals de stroom zelf): het platform draait als
  één actief proces (single, of op de VIP-node van het cluster). Een deelnemer zonder hartslag
  (10 s) valt na 35 s uit de oproep.
- **WebRTC**: `web/src/gesprekken/callStore.ts`. Wie opneemt of later meedoet, stuurt een offer naar
  elke deelnemer die er al is; wie er al zat, antwoordt alleen (geen "glare").
- Camera en microfoon: de kop `Permissions-Policy` staat `camera=(self), microphone=(self),
  display-capture=(self)` toe zolang de plugin aan staat (anders alles dicht, zoals vroeger).
  Bellen vraagt https (of localhost): de browser geeft anders geen microfoon.
- Uit: geen routes, geen taak, geen tab, geen belscherm (eigen chunks); de berichten blijven.

## Bellen buiten je eigen netwerk (TURN)

Thuis (zelfde LAN) vinden de toestellen elkaar rechtstreeks. Van buitenaf (4G, ergens anders) is
een **TURN-server** nodig die het beeld en geluid doorgeeft. Die is van ons: `infra/turn/turn.py`
(alleen de standaardbibliotheek van Python; STUN, TURN over UDP en TCP, tijdelijke gegevens volgens
de "TURN REST API"). Getest met Chromium in `e2e/test_turn_relay.py`.

1. Op een machine in het LAN (bv. de VIP-node of een eigen LXC): `infra/turn`, `.env` invullen
   (`TURN_SECRET`, `TURN_RELAY_IP` = LAN-IP, `TURN_EXTERNAL_IP` = publiek IP), `docker compose up -d`.
2. Router: **3478 UDP + TCP** en **49160–49200 UDP** doorsturen naar die machine. (Nginx Proxy
   Manager kan dit niet: het is geen http.)
3. Beheer → Plugins → Gesprekken → Instellingen: *TURN-server(s)*
   `turn:<publiek adres>:3478?transport=udp,turn:<publiek adres>:3478?transport=tcp`, *Geheim* =
   `TURN_SECRET`, optioneel *STUN-server(s)* `stun:<publiek adres>:3478`.

In het cluster (ClusterForge): een eigen stack `turn` op één node met `network_mode: host`, poorten
3478/udp+tcp en 49160-49200/udp publiceren, `TURN_RELAY_IP` = IP van die node.

## Android-app

Tabblad *Gesprekken* (`apps/android/.../ui/Chat.kt`): de pagina `/gesprekken` in een WebView, zodat
bellen precies werkt als in de browser. Het access-token komt van de app via
`addWebMessageListener` met alleen de origin van het platform (niet `addJavascriptInterface`, dat
ook een ingesloten frame zou zien); de web-app gebruikt die brug in `api.ts` (`appBridge`) in plaats
van het refresh-cookie. De WebView blijft bestaan bij een ander tabblad (een oproep loopt door);
een binnenkomende oproep laat de app naar Gesprekken springen. Met de app dicht komt de melding via
de ntfy-app (plugin ntfy).

## Niet gebouwd (nog)

Eind-tot-eind-versleuteling (de berichten staan zoals bestanden op het platform), spraakberichten,
reacties met emoji, berichten doorsturen, een SFU voor grote groepsgesprekken.
