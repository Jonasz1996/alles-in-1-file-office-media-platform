# Ontwerp: inloggen via Authentik in de client-apps

Status: gebouwd (30-11-2026): server in branch `claude/project-thread-krh9f8-sso-server` (op
PR #46), Android 0.2.26 en desktop 0.2.4 in `claude/project-thread-krh9f8-sso-app`. Oorspronkelijk: Hangt af van OIDC-login via Authentik op de
server (stappenplan §Auth: "OIDC via Authentik … later ook OIDC-login voor apps"), die er nog
niet is. Dit document legt vast hoe de apps daarop aansluiten, zodat de serverkant er rekening
mee kan houden.

## Uitgangspunten

- De apps praten nooit rechtstreeks met Authentik. Ze kennen alleen het platform; het platform
  is de OIDC-client van Authentik (één client, één redirect-adres, het geheim blijft op de
  server).
- Na het inloggen krijgt de app dezelfde tokens als nu na `POST /api/v1/auth/login`: een
  access-token en een roterende refresh-token per toestel. Alles na de login (verversen,
  uitloggen, toestellen beheren op de website) blijft hetzelfde.
- Het wachtwoord van Authentik komt nooit in de app: inloggen gebeurt in de systeembrowser
  (Android: Custom Tab; desktop: de standaardbrowser), zodat passkeys en 2FA van Authentik
  gewoon werken.
- Inloggen met e-mail en wachtwoord van het platform blijft bestaan (fallback, en voor wie
  Authentik niet gebruikt).

## Verloop (PKCE tussen app en platform)

1. De app maakt een `code_verifier` (32 willekeurige bytes) en `code_challenge` =
   base64url(sha256(verifier)), en een `state`.
2. De app opent in de browser:
   `GET /api/v1/auth/oidc/start?app=android&challenge=…&state=…`
   Het platform onthoudt (challenge, app, state) kort (5 min) en stuurt door naar Authentik
   (met een eigen state en nonce richting Authentik).
3. Na het inloggen bij Authentik komt de browser terug op het platform
   (`/api/v1/auth/oidc/callback`). Het platform wisselt de code bij Authentik, zoekt of maakt
   de gebruiker (koppeling op `sub`, niet op e-mail) en maakt een **eenmalige app-code**
   (60 s geldig, één keer te gebruiken).
4. Het platform stuurt de browser naar de app:
   - Android: `platform://auth?code=…&state=…` (intent-filter op een eigen scheme in de app);
   - desktop: `http://127.0.0.1:<poort>/auth?code=…&state=…` (de app luistert even op een
     willekeurige poort op loopback, zoals RFC 8252 voorschrijft).
   Alleen deze twee vormen van terugkeer-adres zijn toegestaan; het platform kiest ze zelf op
   basis van `app=`, de app geeft geen vrij adres mee.
5. De app controleert `state` en wisselt de app-code in:
   `POST /api/v1/auth/oidc/app-token {code, verifier, device}` → dezelfde tokens als bij
   `/auth/login`. Het platform controleert sha256(verifier) tegen de challenge van stap 2. Een
   andere app die de terugkeer onderschept, heeft de verifier niet.

## In de apps

- **Android:** knop "Inloggen met Authentik" op het inlogscherm als `GET /api/v1/info` zegt dat
  OIDC aan staat; `androidx.browser` (Custom Tabs); een `<intent-filter>` met
  `android:scheme="platform"` en `android:host="auth"` op een kleine activity die de code
  doorgeeft.
- **Desktop (Tauri):** dezelfde knop in de instellingen; een `TcpListener` op `127.0.0.1:0`,
  de browser openen met het adres, één verzoek afwachten (max. 5 min), een korte "Je kunt dit
  venster sluiten"-pagina tonen.
- **webOS:** geen eigen login (de tv-app toont de website); daar logt de website zelf in via
  Authentik.

## Open punten voor de serverkant

- Koppelen van bestaande accounts aan een Authentik-`sub` (eenmalig, ingelogd, op de website).
- Wat als Authentik weg is: de fallback met wachtwoord blijft, behalve als de beheerder
  "alleen SSO" aanzet.
- Uitloggen in Authentik trekt de tokens van het platform niet in (dat doet "Toestellen" op de
  website); eventueel later back-channel logout.
