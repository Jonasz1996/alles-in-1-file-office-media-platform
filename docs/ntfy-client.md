# Pushmeldingen in de web-app (plugin `ntfy-client`)

Stand: 7-12-2026 (bijgewerkt 8-12), op vraag van Jonas. Een ntfy-client in het platform, zoals de ntfy-app op de
telefoon: berichten van een ntfy-server ontvangen, lezen en beheren. Los van plugin `ntfy` (die
stuurt de meldingen van het platform naar je telefoon). Geen container, geen extra afhankelijkheid.

## Gebruik

1. /beheer → Plugins: "ntfy-client" aanzetten (standaard aan).
2. Mail & meldingen → **Pushmeldingen** → Server toevoegen: naam, adres (bv.
   `http://<ntfy-server>:<poort>`), eventueel gebruiker+wachtwoord of token. Het platform test de
   server meteen (`/v1/health`).
3. Topic volgen (bv. `monitoring`, `systemen`, `media`, `clusterforge`). De oude berichten komen
   meteen binnen, nieuwe binnen 60 s.
4. Per bericht: gelezen, verwijderen. Per topic: alles gelezen, leegmaken, dempen, ontvolgen,
   **minimale prioriteit**, zelf een bericht sturen. Meerdere servers kunnen naast elkaar.
5. Zette je in Account "Meldingen op je telefoon" aan, dan staat de ingebouwde server van het
   platform ("Media", ingebouwd) er vanzelf, met je eigen onderwerp: alleen lezen.

## Prioriteit

Elk topic heeft een minimale prioriteit (1 = alles, 5 = alleen urgent). Een bericht eronder
wordt bewaard en getoond (iets lichter), maar telt niet als ongelezen. Zabbix → ntfy zoals in
Jonas' monitoring: Disaster 5, High 4, Average 3, Warning 2, Information 1.

## Hoe

- Servers en topics per gebruiker in setting `ntfy_client`; wachtwoord/token versleuteld
  (`secrets.seal`). Berichten in tabel `ntfy_message` (migratie 0045), uniek per gebruiker +
  topic + ntfy-id, zodat meerdere nodes tegelijk ophalen geen dubbels geeft. Max 1000 per topic.
- Achtergrondtaak `app.ntfy_client:loop` doet elke 60 s
  `GET <server>/<topic>/json?poll=1&since=<laatste id>`; een gedempt topic, of een bericht onder
  de minimale prioriteit, wordt als gelezen bewaard. Nieuwe berichten → event `ntfy-client`, de
  pagina herlaadt.
- De ingebouwde server (`builtin` in de instelling) haalt niets over het netwerk: hij leest de
  meldingen van het belletje zoals de ntfy-stroom (`app.routers.ntfy:poll_local`). Je kunt hem
  niet aanpassen of er iets op sturen (409 `ntfy_builtin`).
- API: `/api/v1/ntfy-client` (servers, subs, messages, read, refresh, send). Gasten: 403.
- Links in berichten: alleen http(s).
- Uit = geen routes, geen taak, geen JS; tabel en instellingen blijven bewaard.
