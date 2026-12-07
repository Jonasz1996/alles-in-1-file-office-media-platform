# Pushmeldingen in de web-app (plugin `ntfy-client`)

Stand: 7-12-2026, op vraag van Jonas. Een ntfy-client in het platform, zoals de ntfy-app op de
telefoon: berichten van een ntfy-server ontvangen, lezen en beheren. Los van plugin `ntfy` (die
stuurt de meldingen van het platform naar je telefoon). Geen container, geen extra afhankelijkheid.

## Gebruik

1. /beheer → Plugins: "ntfy-client" aanzetten (standaard aan).
2. Accountmenu → **Pushmeldingen** → Server toevoegen: naam, adres (bv.
   `http://192.168.105.172:8093`), eventueel gebruiker+wachtwoord of token. Het platform test de
   server meteen (`/v1/health`).
3. Topic volgen (bv. `jonas-alerts`). De oude berichten komen meteen binnen, nieuwe binnen 60 s.
4. Per bericht: gelezen, verwijderen. Per topic: alles gelezen, leegmaken, dempen, ontvolgen,
   zelf een bericht sturen. Meerdere servers kunnen naast elkaar.

## Hoe

- Servers en topics per gebruiker in setting `ntfy_client`; wachtwoord/token versleuteld
  (`secrets.seal`). Berichten in tabel `ntfy_message` (migratie 0045), uniek per gebruiker +
  topic + ntfy-id, zodat meerdere nodes tegelijk ophalen geen dubbels geeft. Max 1000 per topic.
- Achtergrondtaak `app.ntfy_client:loop` doet elke 60 s
  `GET <server>/<topic>/json?poll=1&since=<laatste id>`; een gedempt topic bewaart berichten als
  gelezen. Nieuwe berichten → event `ntfy-client`, de pagina herlaadt.
- API: `/api/v1/ntfy-client` (servers, subs, messages, read, refresh, send). Gasten: 403.
- Links in berichten: alleen http(s).
- Uit = geen routes, geen taak, geen JS; tabel en instellingen blijven bewaard.
