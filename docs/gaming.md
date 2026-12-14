# Gaming (plugin `gaming`)

Vraag van Jonas (6-12): een Gaming-tab die via de browser streamt naar Sunshine-servers
(Moonlight). Keuze van Jonas (7-12): **Moonlight Web als losse container**, niet zelf het
Moonlight-protocol bouwen. Jonas (8-12): Moonlight Web **ingebed in media**, met standaard muis
Relative, de muis vast bij een klik, een knop volledig scherm en H.265 als de browser het kan.

## Opbouw

```
browser ──https── platform (tab Gaming: Moonlight Web ingebed, adres + status)
   │
   └──https (proxy) + WebRTC UDP 40000-40100── Moonlight Web (infra/gaming) ──Moonlight── Sunshine-pc
```

- **Moonlight Web** ([moonlight-web-stream](https://github.com/MrCreativ3001/moonlight-web-stream),
  GPL-3.0, Rust): een losse container met een vaste versie (`infra/gaming/compose.yaml`), niet in
  het basisimage. Gebruikers, pc's en koppelingen staan in zijn eigen `data.json` (volume).
- **Aanvulling van het platform** (`infra/gaming/platform/`): `start.sh` zet bij het starten
  `<script src=platform.js>` in `index.html` en `stream.html` van Moonlight Web (het image zelf
  verandert niet) en start dan zoals het image. `platform.js`:
  - zet één keer per browser de standaard: muis **Relative**, **volledig scherm bij de eerste
    klik** in de stream (in Relative zet Moonlight Web dan ook de muis vast) en **H.265** als de
    browser dat via WebRTC kan ontvangen (anders blijft H.264). Wat je daarna in de instellingen
    van Moonlight Web kiest, blijft staan (merkteken `platformDefaults` in zijn localStorage);
  - ingebed: opent een spel in hetzelfde kader (Moonlight Web opent het anders met
    `window.open` in een nieuw tabblad). Afsluiten gaat terug naar de lijst (Moonlight Web zelf);
  - ingebed: zegt aan media dat het er is (`{type: "platform-moonlight", page}`), niets anders.
- **Platform**: plugin `gaming` (standaard uit; categorie integratie). Optie *Adres van Moonlight
  Web*; `frame_option` zet de origin daarvan in `frame-src` van de CSP zolang de plugin aan staat
  (`docs/inbedden.md`). `GET /api/v1/gaming` geeft het adres en of het antwoordt (één GET, 3 s
  timeout, 30 s onthouden). Het adres mag geen login bevatten (`plugins.origin_of`).
- **Tab Gaming** (`/gaming`, niet voor gasten, `web/src/gaming/`): Moonlight Web in een iframe
  met `allow="fullscreen; pointer-lock; keyboard-map; gamepad; autoplay; microphone"` en een
  sandbox met `allow-pointer-lock` (nooit `allow-top-navigation`). Knoppen **Volledig scherm**
  (het kader), **Opnieuw laden** en **In eigen venster**.

## Toetsenbord, muis en volledig scherm

- Klik in het beeld: Moonlight Web zet zijn pagina op volledig scherm en (Relative) de muis vast.
  De knop Volledig scherm van media zet het hele kader vol; de eerste klik in het beeld zet dan
  nog de muis vast.
- **Keyboard Lock** (Esc, Alt+Tab, Windows-toets naar het spel) kan alleen het bovenste venster.
  Moonlight Web 3.0.2 vraagt dat ingebed zelf aan de ouder (`postMessage` met
  `{type: "REQUEST_KEYBOARD_LOCK", keys}`). De pagina doet het dan voor hem
  (`navigator.keyboard.lock`), alleen voor berichten uit het eigen kader met de origin van het
  ingestelde adres en alleen zolang het scherm vol staat; bij het verlaten van volledig scherm
  of de pagina laat ze los. Esc ingedrukt houden verlaat volledig scherm (Chromium). Firefox en
  Safari kennen Keyboard Lock niet: daar verlaat Esc meteen volledig scherm.
- Controllers (Gamepad API) en Keyboard Lock vragen een veilige verbinding (https).

## Wanneer media Moonlight Web niet kan inbedden

`web/src/gaming/frame.ts` (`embedMode`) kiest; de pagina zegt dan waarom en toont **Spelen** in
een eigen venster, zoals vroeger:

- **http in een https-pagina** (gemengde inhoud): de browser blokkeert het kader.
- **Een andere site dan media** (ander domein, ander IP of ander schema): Moonlight Web bewaart
  zijn login in de cookie `mlSession` met `SameSite=Strict`. In een kader op een andere site
  stuurt of bewaart de browser die niet, dus inloggen lukt er nooit. Media en Moonlight Web
  moeten op dezelfde site staan, bv. `https://media.<domein>` en `https://moonlight.<domein>`
  (zelfde domein, poort maakt niet uit).

Daarom de aanbevolen opstelling: Moonlight Web achter dezelfde proxy als media, met https op een
eigen subdomein (WebSockets aan). Het beeld zelf gaat via WebRTC (UDP) rechtstreeks naar de
container, niet via de proxy.

Zonder de aanvulling (oude container) werkt het kader ook, maar opent een spel in een nieuw
tabblad; de pagina zegt dan dat de container bijgewerkt moet worden (geen bericht van
`platform.js` binnen 3 s na het laden).

## Login

Moonlight Web heeft eigen gebruikers; de eerste login maakt de beheerder. Een enkele login via
het platform (header `X-Forwarded-User`) kan pas met een vertrouwde proxy ervoor; niet gebouwd.

## Codecs

Moonlight Web stuurt zijn voorkeur (instelling *Video Codec*) samen met wat de browser kan
afspelen naar Sunshine. H.265 geeft bij dezelfde bitrate een scherper beeld dan H.264. AV1 kan
alleen als de GPU van de gaming-pc AV1 kan coderen (NVIDIA RTX 40 of nieuwer, AMD RX 7000, Intel
Arc); kies het dan zelf in Moonlight Web (of *Auto*). Een 4K-stream met de standaard 10 Mbit/s
is wazig in beweging: zet de bitrate in de instellingen van Moonlight Web hoger (in het LAN
bv. 40-80 Mbit/s). Een rol kan codecs en een maximum bitrate opleggen (Moonlight Web, Beheer).

## Installeren

Zie `infra/gaming/README.md`. De container hoort op een machine in het LAN met TCP 8080 (voor de
proxy) en UDP 40000-40100 open in het LAN. Buiten huis: TURN-server of UDP naar buiten (niet
standaard).

## Tests

- `api/tests/test_gaming.py`: manifest, adres (geen login erin), status met cache, CSP.
- `web/src/gaming/frame.test.ts`: allow/sandbox, dezelfde site, waarom niet ingebed, berichten.
- `e2e/test_gaming_ingebed.py`: een nagebootste Moonlight Web met de echte `platform.js`:
  standaardinstellingen (één keer), spel in hetzelfde kader, Keyboard Lock in volledig scherm,
  de knop Volledig scherm, afsluiten, zonder aanvulling (nieuw tabblad + melding) en een andere
  site (niet ingebed).
- Met de echte Moonlight Web 3.0.2 (handmatig, 8-12): `start.sh` zet het script in beide
  pagina's, inloggen in een kader op dezelfde site lukt, de instellingen tonen Relative en
  volledig scherm bij de eerste klik, een spel opent in het kader.
