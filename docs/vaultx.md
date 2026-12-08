# VaultX-snapshots ontvangen (plugin `vaultx`)

Vraag van Jonas (6-12): "Ontvangstkant voor de versleutelde read-only sync van Vault-X (notities +
kluis), afstemmen met het Vault-X-project." Het protocol komt uit VaultX zelf
(`vaultx/docs/media-sync.md`, client `backend/app/services/media_sync.py`); media volgt het.

Plugin `vaultx` (integratie, standaard **uit**: zonder token kan niemand sturen). Geen migratie,
geen taak; bestanden in `data_dir/vaultx` (`<id>.vxsnap`, `<id>.json`, `viewer.html`). Kan het
platform die map niet maken (in het cluster is `/data` van root), dan gebruikt het
`data_dir/plugins/_data/vaultx` en zegt het dat één keer in het log; `platform-bijwerken.sh`
maakt de map vooraf aan met de juiste eigenaar.

## Instellen

1. Beheer → Plugins → VaultX-snapshots: aan, *Token voor VaultX* = een lang willekeurig token
   (`openssl rand -hex 32`), eventueel *Grootste snapshot (MB)* (standaard 1024).
2. VaultX → Integraties → Sync met media: URL `https://media.jbogaert.be`, hetzelfde token en
   een wachtzin. *Nu naar media sturen*.
3. Media → Meer → VaultX: de snapshots (tijdstip, instantie, versie, aantallen, grootte),
   **Viewer openen** en **Nieuwste downloaden**.

## Protocol (`/api/vaultx-sync/v1`, `Authorization: Bearer <token>`)

| Methode | Pad | Antwoord |
|---------|-----|----------|
| `PUT` | `/snapshots/{id}` (`JJJJMMDDTHHMMSSZ`, octet-stream) | `201 {id, size, sha256}`; 422 zonder `VXSNAP1`-kop of als `X-VaultX-Sha256` niet klopt; 413 boven de grens |
| `GET` | `/snapshots` | `{snapshots: [{id, size, sha256, created_at, instance, head}]}`, nieuwste eerst |
| `GET` | `/snapshots/{id}` of `/latest` | de blob |
| `DELETE` | `/snapshots/{id}` | 204; 404 als hij weg is; 409 voor de nieuwste |
| `PUT` | `/viewer` (text/html, ≤ 20 MB) | 200 |

Elke poging staat in het log van het platform (`platform.vaultx`): `VaultX-snapshot ontvangen:
snapshot <id> (<n> bytes) (van <ip>)` of `VaultX-snapshot geweigerd: ongeldig token (… van <ip>)`,
ook `geen token`, de reden van een 413/422 en `opslaan mislukt: <fout>` bij een 500. Het token
zelf komt nooit in het log. Dezelfde mislukking binnen een minuut staat er maar één keer in.
De pagina VaultX toont de laatste poging (tijdstip, gelukt of de fout; setting `vaultx_last`).

Media leest alleen de onversleutelde kop (`format`, `created_at`, `instance`, `version`,
`schema`, `counts`); de rest is AES-256-GCM met een sleutel uit de wachtzin van VaultX.

## De viewer

- `GET /api/v1/vaultx` (ingelogd, niet de gast) geeft getekende adressen (10 minuten) voor de
  viewer en de nieuwste snapshot.
- De viewer is HTML van VaultX. Media serveert hem met `Content-Security-Policy: sandbox
  allow-scripts allow-downloads …`: hij draait in een eigen (opaque) oorsprong en kan niet bij
  de sessie van het platform. In zijn meta-tag `vaultx-snapshot-url` zet media een getekend
  adres van de nieuwste snapshot (met `Access-Control-Allow-Origin: *`).
- Ontsleutelen gebeurt in de browser (wachtzin, account, master password); media ziet niets.

Niet gebouwd: `/vaultx/` als vast adres zonder login (VaultX' doc noemt het); de pagina `/vaultx`
in de app opent de viewer na het inloggen.
