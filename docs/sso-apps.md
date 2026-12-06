# Inloggen bij andere apps (SSO)

Stand: 6-12-2026, thread "Home Assistant inloggen via platform". Vraag van Jonas: in Home Assistant
(en later andere apps) een knop **"Inloggen met platform"** op het inlogscherm, naast de gewone
login. De gewone login blijft altijd werken als reserve (break-glass).

## Wat het is

De plugin **`sso-apps`** ("Inloggen bij andere apps (SSO)", Beheer → Plugins, standaard uit) maakt
van het platform een kleine **OpenID Connect-provider**. Eigen code, geen Authentik nodig:

- authorization code flow met **PKCE (S256)**, id_token ondertekend met **RS256**;
- de app logt in via de gewone loginpagina van het platform (wachtwoord, 2FA, passkey); zonder
  geldige platform-login geen code;
- per app: naam, exacte terugkeeradressen, wie mag (alle gebruikers of alleen beheerders; gasten
  en geblokkeerde accounts nooit).

| Wat | Waar |
|---|---|
| Discovery | `<publiek adres>/api/v1/sso/.well-known/openid-configuration` |
| Issuer | `<publiek adres>/api/v1/sso` |
| Toestemmingspagina | `/sso?r=…` in de web-app (`web/src/sso/SsoPage.tsx`) |
| Beheer | Beheer → Plugins → Inloggen bij andere apps → openklappen (`web/src/admin/SsoApps.tsx`) |
| Code | `api/app/routers/sso.py`, `api/app/sso/core.py` |

Het **publieke adres** stel je in bij de plugin (bv. `https://media.jbogaert.be`). Leeg = het adres
waarmee de app het platform aanspreekt; achter Nginx Proxy Manager vul je het best in.

## Waar alles staat (geen migratie)

In de tabel `setting`:

- `sso_clients`: de apps. Het geheim alleen als SHA-256; de beheerder ziet het één keer.
- `sso_key`: de RSA-sleutel (2048 bit), versleuteld met het app-geheim (zoals de sleutel van
  Vertalen). De eerste node die hem nodig heeft, maakt hem; in het cluster lezen alle nodes dezelfde.
- `sso_codes`: de openstaande codes (60 s, eenmalig: de rij wordt met `FOR UPDATE` gelezen en de
  code weggehaald, dus ook in het cluster maar één keer bruikbaar).

Access tokens zijn zelf ondertekend (RS256, 10 minuten, `typ: sso_access`): `/userinfo` kijkt de
handtekening na en of de gebruiker nog mag. Er zijn geen refresh tokens.

## Claims

`sub` (het id van de gebruiker, verandert nooit), `email`, `email_verified`, `name`,
`preferred_username` (het e-mailadres), `groups` (`platform-users`, plus `platform-admins` voor
een beheerder), `role`.

## Veiligheid

- Een onbekende app of een terugkeeradres dat niet exact klopt: 400, nooit een redirect (geen open
  redirect). Andere fouten gaan als `?error=…&state=…` terug naar de app.
- De aanvraag naar `/sso` is ondertekend (HS256 met het app-geheim, 10 minuten): de pagina kan niet
  met een ander adres of een andere app vervalst worden.
- Fout app-geheim bij `/token`: telt per IP (20 per 5 minuten, dan 429).
- Uit = geen routes (404); de apps houden hun eigen login.

## Home Assistant

De Home Assistant-integratie (`platform_sso`) staat los van dit repo (Jonas, 6-12): een eigen
pakket met README en tests, nu in de projectbestanden (`home-assistant-sso/platform_sso-0.1.0.zip`). Kort:

1. Platform: Beheer → Plugins → **Inloggen bij andere apps** aanzetten, publiek adres invullen,
   openklappen, **App toevoegen**: naam "Home Assistant", terugkeeradres
   `https://<jouw-ha>/auth/platform_sso/callback`. Kopieer client-id en geheim.
2. Home Assistant: de map `custom_components/platform_sso` naar `/config/custom_components/`, herstarten, toevoegen via
   Instellingen → Apparaten en diensten, adres, client-id en geheim invullen, herstarten.
3. Het inlogscherm van Home Assistant toont nu onder het gewone formulier de knop
   **Inloggen met platform**. De eerste keer koppel je je platform-account éénmalig aan je
   bestaande Home Assistant-gebruiker (met je HA-wachtwoord); er wordt nooit zomaar een nieuwe
   gebruiker gemaakt.

## TrueNAS

Onderzocht en **overgeslagen** (Jonas, 6-12: alleen een knop naast de gewone login, anders
overslaan). TrueNAS SCALE (25.04/25.10) heeft voor de web-UI alleen lokale accounts, Active
Directory, LDAP en IPA. Inloggen met OpenID Connect in de web-UI is er niet in de community-editie
(volgens het forum gekoppeld aan TrueNAS Connect of Enterprise). LDAP geeft geen knop maar alleen
een andere gebruikersnaam en wachtwoord, en een TrueNAS-app kan het inlogscherm niet veranderen.
