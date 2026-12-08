# Meldingen op je telefoon (plugin `ntfy`)

Stand: 6-12-2026 (bijgewerkt 8-12), feature "Meldingscentrum (ntfy)" van Jonas' planning. Eigen code, geen
ntfy-server of container: het platform praat zelf zoals een ntfy-server, zodat de gratis ntfy-app
(Android via F-Droid/Play, iOS) de meldingen van het belletje (`app/notify.py`) als pushmelding
toont, ook als de web-app dicht is.

## Gebruik

1. /beheer → Plugins: "Meldingen op je telefoon" staat standaard aan.
2. Account → **Meldingen op je telefoon** → Aanzetten. Je krijgt een server (het adres van het
   platform, `https://<jouw domein>`) en een geheim onderwerp (`p` + 32 tekens), met een QR-code.
3. In de ntfy-app: Instellingen → Verbindingsprotocol → **JSON-stream** (WebSocket kan niet: op
   het platform is de enige WebSocket de office-tunnel). Scan dan de QR-code (of tik op "Op deze
   telefoon openen"): de app opent het onderwerp met de juiste server. Met de hand kan ook: + →
   "Ander server gebruiken", server en onderwerp invullen.
4. **Testmelding sturen** zet een melding in het belletje die meteen naar je telefoon gaat.

## Hoe

| Route | Wat |
|---|---|
| `GET/POST/DELETE /api/v1/ntfy` | ingelogd: je onderwerp zien, aanmaken (`{"renew": true}` = nieuw), weghalen |
| `POST /api/v1/ntfy/test` | testmelding (soort `test`) voor jezelf; 409 `ntfy_off` als het nog uit staat |
| `GET /<onderwerp>/json` | ntfy JSON-stroom (één bericht per regel), `open` en elke 45 s `keepalive` |
| `GET /<onderwerp>/sse` en `/raw` | hetzelfde als Server-Sent Events, of alleen de tekst |
| `GET /ntfy/<onderwerp>/...` | hetzelfde onder het oude pad (blijft werken) |
| `?poll=1&since=all\|latest\|<unix>\|<id>\|10m` | oude meldingen (hoogstens 50), bij poll daarna sluiten |

- Onderwerpen staan in setting `ntfy_topics` (`{onderwerp: user_id}`), geen migratie. Het
  onderwerp is de sleutel (128 bit willekeurig); een nieuw maakt het oude ongeldig.
- Waarom ook in de wortel (8/12): de ntfy-app aanvaardt voor zijn eigen server geen pad in het
  adres, en een ntfy-link (`ntfy://<host>/<onderwerp>?display=Platform`, plus `secure=false` bij
  http) kent alleen host en poort. De route in de wortel vangt alleen `p` + 32 hex (eigen
  padconvertor `ntfytopic`), zodat ze geen pagina van de app in de weg zit. De QR-code bevat die
  link; heeft het adres voor de app (eigen ntfy-server, hieronder) een pad, dan is er geen QR-code.
- Stil (8/12): een **geslaagde** reservekopie blijft in het belletje, maar gaat niet als push naar
  de telefoon en niet per mail (`notify.quiet`); een mislukte wel. Zo kwam "Reservekopie gelukt"
  soms drie keer binnen (een per node/back-upsoort).
- Staat ook plugin `ntfy-client` aan, dan zet Aanzetten de ingebouwde server ("Media", alleen
  lezen) met je onderwerp in Pushmeldingen; Uitzetten haalt hem weer weg.
- Een nieuwe melding komt meteen als ze op dezelfde node ontstaat (`app.events`), anders binnen
  5 s: de stroom kijkt met een eigen korte sessie in `notification`. Zo werkt het in het cluster
  zonder pub/sub en zonder databaseverbinding die openblijft.
- De tekst is dezelfde als in de web-app (`web/src/notify/api.ts`), in de taal van de gebruiker
  (nl of en). Een klik op de melding opent de link van de melding in de web-app.
- Uit = geen routes (404), niets geïmporteerd, geen JS (het blok in Account is een eigen chunk).
  De onderwerpen blijven bewaard.

## Als de app geen pad in het serveradres aanvaardt

Sinds 8/12 niet meer nodig: de server is het adres van het platform zelf, zonder pad. Een oude
instelling met `/ntfy` of een proxy host naar `/ntfy/` blijft werken.

## Met het relaycluster van ClusterForge (postfix-relay 1.1.0 met ntfy)

/beheer → Plugins → Meldingen op je telefoon → Instellingen:

- **Eigen ntfy-server**: `http://<VIP van het relaycluster>`.
- **Token om te sturen**: een token van die ntfy-server dat mag sturen.
- **Adres voor de app**: bv. `https://ntfy.<domein>` (proxy host in NPM), anders de server.
- **Adres van het platform**: voor de link in de melding.

Dan gaat elke melding ook naar die server, op het onderwerp van elke gebruiker die het in
Account aanzette (haakpunt `notification_added` in `app/notify.py`, op de achtergrond, één keer
per melding: de node die de melding maakt, stuurt ze). Account toont dan dat adres; in de app log
je in met een gebruiker van die ntfy-server (die vraagt een login om te lezen). Het ingebouwde
adres `/ntfy` blijft ook werken.

## Centrale ntfy van ClusterForge (8/12)

De centrale ntfy-server geeft elke app een token dat alleen naar zijn eigen topic mag schrijven
(`media`). De geheime onderwerpen per gebruiker hierboven passen daar niet in: gebruik voor de
centrale server de plugin **Meldingen naar ntfy (beheer)** (`docs/ntfy-media.md`). Het
ingebouwde adres `/ntfy` per gebruiker blijft werken.
