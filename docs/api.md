# De API voor scripts

Alles wat de web-app doet, gaat via dezelfde HTTP-API: wat je in de browser kunt, kun je ook
met een script. Deze pagina is een korte rondleiding; de volledige lijst met elk veld staat in
de ingebouwde documentatie:

- **https://media.jbogaert.be/api/docs**: alle endpoints, om te bekijken en uit te proberen;
- **https://media.jbogaert.be/api/openapi.json**: dezelfde beschrijving als OpenAPI 3, voor
  een generator of Postman.

Bovenaan elk bestand in `api/app/routers/` staat ook een korte lijst van wat dat bestand doet.

In de voorbeelden staat `$P` voor het adres (`https://media.jbogaert.be`, of `http://<ip>` in
het LAN) en `$T` voor je token. Ze gebruiken `curl` en `jq`.

## Inloggen

De API werkt met een **token** (Bearer). Je krijgt er een met je e-mailadres en wachtwoord:

```sh
P=https://media.jbogaert.be
T=$(curl -s "$P/api/v1/auth/login" -H 'Content-Type: application/json' \
  -d '{"email": "jij@example.org", "password": "...", "device": "mijn script"}' | jq -r .access_token)
curl -s "$P/api/v1/auth/me" -H "Authorization: Bearer $T" | jq .
```

- Staat **tweestapsverificatie** aan, zet dan ook `"code": "123456"` (uit je
  authenticator-app) in de JSON; zonder code krijg je `401 totp_required`.
- Het token werkt een kwartier (`expires_in`, in seconden). Het antwoord bevat ook een
  `refresh_token`: daarmee krijg je een nieuw paar zonder wachtwoord, en elk refresh-token werkt
  maar één keer:

  ```sh
  curl -s "$P/api/v1/auth/refresh" -H 'Content-Type: application/json' \
    -d "{\"refresh_token\": \"$R\"}"
  ```

- De login verschijnt onder **Account → Sessies** met de naam uit `device`; daar trek je hem
  ook weer in. Een beheerder die je account blokkeert, maakt elk token meteen ongeldig.

**App-wachtwoorden** (Account → Apps en synchronisatie) zijn voor WebDAV, CalDAV en CardDAV,
niet voor deze API. Voor een script dat alleen bestanden heen en weer zet, is WebDAV vaak het
eenvoudigst (zie onderaan).

## Fouten

Een fout heeft altijd dezelfde vorm, met een vaste `code` om in je script op te testen en een
Nederlandse `message` voor mensen:

```json
{"detail": {"code": "name_taken", "message": "Er staat al iets met die naam", "params": {"name": "plan.txt"}}}
```

Veelvoorkomend: `401` (token verlopen: vernieuwen), `403 not_yours` / `forbidden`, `404
not_found` (ook als je iets niet mag zien), `409` (iets veranderde intussen, of de naam bestaat
al), `422 invalid_input` (met `params.field`), `429 rate_limited` (wacht `Retry-After`
seconden).

## Bestanden

Elke map en elk bestand heeft een id (een UUID). Je begint bij je hoofdmap:

```sh
H="Authorization: Bearer $T"
ROOT=$(curl -s "$P/api/v1/files/root" -H "$H" | jq -r .id)

# Wat erin staat (per pagina; ?after=<next> voor de volgende)
curl -s "$P/api/v1/files/$ROOT/children" -H "$H" | jq '.children[] | {id, name, kind}'

# Een map maken
MAP=$(curl -s "$P/api/v1/files/$ROOT/folders" -H "$H" -H 'Content-Type: application/json' \
  -d '{"name": "Scans"}' | jq -r .id)

# Uploaden (conflict=rename, replace of fail als de naam al bestaat)
curl -s -X PUT "$P/api/v1/files/$MAP/upload?name=factuur.pdf&conflict=replace" -H "$H" \
  --data-binary @factuur.pdf | jq .id

# Downloaden
curl -s "$P/api/v1/files/<id>/content" -H "$H" -o factuur.pdf

# Hernoemen of verplaatsen, en weggooien (naar de prullenbak)
curl -s -X PATCH "$P/api/v1/files/<id>" -H "$H" -H 'Content-Type: application/json' \
  -d '{"name": "factuur-2026.pdf", "parent_id": "<andere map>"}'
curl -s -X DELETE "$P/api/v1/files/<id>" -H "$H"
```

Zoeken (naam, inhoud, foto's): `GET /api/v1/search?q=factuur&limit=30`.

## Delen

```sh
# Met iemand van het platform (permission read of write); het id van die persoon vind je
# met GET /api/v1/directory?q=eva (users[].id)
curl -s "$P/api/v1/files/$MAP/shares" -H "$H" -H 'Content-Type: application/json' \
  -d '{"user_id": "<id van Eva>", "permission": "read"}'

# Een openbare link, eventueel met wachtwoord en einddatum
curl -s "$P/api/v1/files/$MAP/links" -H "$H" -H 'Content-Type: application/json' \
  -d '{"permission": "read"}' | jq -r '.link.url'   # /s/<token>, achter $P

# Alles wat jij deelt, en wat met jou gedeeld is
curl -s "$P/api/v1/shares" -H "$H" | jq .
curl -s "$P/api/v1/shared-with-me" -H "$H" | jq .
```

## Activiteit en opmerkingen

```sh
# Wie wat deed, de nieuwste eerst; ?folder=<id> voor één map, ?who=others, ?action=created
curl -s "$P/api/v1/activity?who=others&limit=20" -H "$H" | jq '.items[] | {at, actor_name, action, name}'

# Opmerkingen bij een map of bestand lezen en schrijven; @Naam vermeldt iemand die het ziet
curl -s "$P/api/v1/files/$MAP/comments" -H "$H" | jq '.comments[] | {author_name, text}'
curl -s "$P/api/v1/files/$MAP/comments" -H "$H" -H 'Content-Type: application/json' \
  -d '{"text": "Nieuwe scans staan erin, @Eva"}'
```

Hooguit 30 opmerkingen per minuut per gebruiker (`429 rate_limited`).

## Agenda en taken

```sh
# Afspraken in een periode (hoogstens 62 dagen, met tijdzone); herhalingen staan er per keer
# in, &birthdays=true voegt de verjaardagen uit je contacten toe
curl -s -G "$P/api/v1/agenda/events" -H "$H" \
  --data-urlencode start=2026-12-01T00:00:00+01:00 --data-urlencode end=2027-01-01T00:00:00+01:00 \
  | jq '.[] | {summary, starts_at, all_day}'

# Je agenda's en adresboeken (met hun id)
curl -s "$P/api/v1/agenda" -H "$H" | jq '.calendars[] | {id, name}'

# Een afspraak maken
curl -s "$P/api/v1/agenda/events" -H "$H" -H 'Content-Type: application/json' -d '{
  "calendar_id": "<id>", "summary": "Tandarts",
  "start": "2026-12-14T09:00:00+01:00", "end": "2026-12-14T09:30:00+01:00"}'

# Taken: lijst, nieuwe, afvinken (If-Match: de etag uit de lijst)
curl -s "$P/api/v1/agenda/tasks" -H "$H" | jq .
curl -s "$P/api/v1/agenda/tasks" -H "$H" -H 'Content-Type: application/json' \
  -d '{"calendar_id": "<id>", "summary": "Vuilnis buiten", "due": "2026-12-02"}'
curl -s -X PUT "$P/api/v1/agenda/tasks/<id>/done" -H "$H" -H 'If-Match: <etag>' \
  -H 'Content-Type: application/json' -d '{"done": true}'
```

## WebDAV, CalDAV en CardDAV (met een app-wachtwoord)

Voor rclone, een back-upscript of een agenda-app werkt het platform als een Nextcloud-server:

| Wat | Adres |
|-----|-------|
| Bestanden (WebDAV) | `$P/remote.php/dav/files/<je e-mailadres>/` |
| Agenda's (CalDAV) | `$P/remote.php/dav/calendars/<je e-mailadres>/` |
| Contacten (CardDAV) | `$P/remote.php/dav/addressbooks/users/<je e-mailadres>/` |

```sh
curl -s -u "jij@example.org:<app-wachtwoord>" -T factuur.pdf \
  "$P/remote.php/dav/files/jij@example.org/Scans/factuur.pdf"
```

Meer over rclone, TrueNAS en de Nextcloud-apps: [fase-7/nextcloud-en-truenas.md](fase-7/nextcloud-en-truenas.md).

## Goed om te weten

- Alle tijden zijn ISO 8601; wat de server teruggeeft, staat in UTC (`...Z`).
- Een lijst met veel items heeft een cursor (`next`, `after`, `before`); vraag de volgende
  pagina tot die `null` is.
- Live gebeurtenissen (nieuwe bestanden, meldingen) komen als Server-Sent Events op
  `GET /api/v1/events`; de web-app gebruikt dat voor het belletje.
- Een beheerder ziet onder `/api/docs` ook de endpoints van `/beheer` (tag `beheer`); voor een
  gewone gebruiker geven die `403`.
