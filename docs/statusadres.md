# Statusadres in het LAN

Plugin `statusadres` (ingebouwd, standaard aan; Jonas 8-12, voor de tegel "API-sleutels en
verbruik" van zijn homepage). Een klein adres **zonder login en zonder sleutel**, alleen vanuit
het eigen netwerk, dat gecachet teruggeeft wat het platform zelf van OpenSubtitles krijgt
(`/api/v1/infos/user`). Code: `api/app/routers/statusadres.py`, tests:
`api/tests/test_statusadres.py`.

## Adres

```
GET http://<adres van het platform in het LAN>/api/v1/status/opensubtitles
```

Poort 80 (gewoon http in het LAN). In het cluster is het adres het VIP van het platform (hetzelfde
als `PLATFORM_LAN_ADDRESS`), zodat het na een failover blijft werken; bij de single install het IP
van de container.

```json
{
  "opensubtitles": {
    "status": "ok",
    "remaining_downloads": 15,
    "allowed_downloads": 20,
    "downloads_count": 5,
    "reset_time_utc": "2026-12-09T00:00:00Z",
    "checked_at": "2026-12-08T14:05:12Z"
  }
}
```

| `status` | Betekenis |
| --- | --- |
| `ok` | Zoals OpenSubtitles het nu zegt. |
| `stale` | De vraag aan OpenSubtitles lukte nu niet; de laatste goede tellers met hun `checked_at`, en `error`. |
| `not_configured` | Geen sleutel van OpenSubtitles in Beheer → Media → Ondertitels. Alle tellers `null`. |
| `no_account` | Een sleutel zonder account: OpenSubtitles geeft dan geen tellers. Alle tellers `null`. |
| `error` | Nog niet gelukt sinds de start of sinds een andere sleutel. `error`: `refused` (sleutel of account geweigerd), `limited` (te veel vragen) of `failed` (niet bereikbaar, fout antwoord). |

- **Nooit** de sleutel, de gebruikersnaam, het wachtwoord, het user_id of het niveau van het
  account; ook niet de tekst van een fout.
- **Gecachet**: hoogstens één vraag aan OpenSubtitles per 15 minuten, één tegelijk (wie intussen
  vraagt, krijgt hetzelfde antwoord). Het token van de login gaat 12 uur mee; een geweigerd token
  = één keer opnieuw inloggen. Een andere sleutel of een ander account in Beheer telt meteen. Een
  homepage die één keer per uur vraagt, kost dus één aanvraag per uur bij OpenSubtitles.
- **reset_time_utc**: `/infos/user` zegt het niet. OpenSubtitles zet de teller om middernacht UTC
  terug (hun melding bij een volle teller: "Your quota will be renewed in … (… 23:59:59 UTC)"),
  dus de eerstvolgende middernacht UTC na `checked_at` (01:00 in Brussel in de winter).
- `Cache-Control: no-store`; geen CORS: de homepage vraagt het server-side op.

## Alleen het LAN

Het adres van wie vraagt **en** elk adres in `X-Forwarded-For`, `X-Real-IP` en `Forwarded` moet
in het LAN liggen: 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, loopback, link-local of fc00::/7.
Anders `403 lan_only`. Wie via Nginx Proxy Manager van buiten komt (je eigen domein), wordt dus
geweigerd, ook als `PLATFORM_TRUSTED_PROXIES` leeg is (dan lijkt NPM zelf de vrager, maar NPM zet
het echte adres in `X-Forwarded-For` en `X-Real-IP`).

## Uitzetten

Beheer → Plugins → **Statusadres in het LAN** uit: de route bestaat dan niet meer (404).
