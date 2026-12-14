# Netwerk testen (plugins `netwerk-snelheid` en `netwerk-sitecheck`)

Een nieuwe tab **Netwerk** in het bovenmenu (7-12). Beide plugins staan standaard aan; niet voor
gasten.

Sinds 7-12 (Jonas: "beide tabs mogen verwerkt worden naar 1") is **Netwerk** één pagina
(`/netwerk`, `netwerk/NetwerkPage.tsx`) met de snelheidstest en de site-check onder elkaar, elk
alleen als zijn plugin aan staat. De oude adressen tonen dezelfde pagina.

## Snelheidstest (`/netwerk/snelheid`)

Zoals OpenSpeedTest, maar ingebouwd: de browser meet hoe snel hij met deze server praat.

- Ping en jitter: 12 lege verzoeken na elkaar (`GET /api/v1/netwerk/snelheid/ping`).
- Download: 4 verzoeken tegelijk, 8 seconden lang, willekeurige bytes (niet te comprimeren).
- Upload: 4 lussen die blokken van 4 MB sturen, 8 seconden lang.
- Elke meting wordt bewaard met toestel, IP-adres en een eigen naam (bv. "Wifi zolder").

Let op: achter een proxy (NPM, Cloudflare) meet je de hele weg, inclusief de proxy. Voor het
LAN: open het platform rechtstreeks op het IP.

## Site-check (`/netwerk/sitecheck`)

Zoals Web-Check: de **server** kijkt een website na (`app/netwerk/sitecheck.py`):

DNS (A/AAAA/MX/NS/TXT/CAA, DNSSEC, SPF/DMARC) via DNS-over-HTTPS, IP met reverse DNS en ASN,
HTTP met de keten van doorverwijzingen, tijd tot eerste byte, cookies, beveiligingskoppen (met een
score), of HTTP naar HTTPS stuurt, het certificaat (uitgever, geldigheid, SAN's, TLS-versie),
pagina en techniek (titel, meta, Open Graph, generator, herkende software), robots.txt / sitemap /
security.txt, bekende poorten, en het domein via RDAP (registrar, registratie- en vervaldatum).

Opties (Beheer → Plugins): `doh_url` (standaard Cloudflare) en `ports` (poorten nakijken aan/uit).
Interne adressen (LAN, localhost) mag alleen een beheerder nakijken. Elk verslag wordt bewaard
(de laatste 200 per gebruiker).
