# Inloggen via Authentik (SSO)

Naast het eigen wachtwoord kan het inlogscherm een knop **Inloggen met Authentik** tonen
(OpenID Connect, authorization code met PKCE). De eigen accounts blijven werken; SSO is een extra
weg naar hetzelfde account. De code staat in `api/app/routers/auth_oidc.py`, het scherm in
`/beheer` → Beveiliging.

## Instellen

1. In Authentik: **Applications → Providers → Create → OAuth2/OpenID Provider**.
   - Client type: *Confidential*.
   - Redirect URI: die van /beheer → Beveiliging → Inloggen via Authentik, bijvoorbeeld
     `https://media.jbogaert.be/api/v1/auth/oidc/callback`.
   - Scopes: `openid`, `email` en `profile` (de standaard).
   - Signing key: een certificaat (RS256). Zonder ondertekensleutel tekent Authentik met HS256 en
     het client-geheim; dat werkt ook.
2. **Applications → Create**: een applicatie met die provider. Wil je het beperken, bind dan een
   groep of gebruik het veld "Alleen voor deze groep" in het platform (claim `groups`).
3. In het platform: /beheer → Beveiliging → Inloggen via Authentik. Vul de **issuer** in (in
   Authentik: "OpenID Configuration Issuer", bijvoorbeeld
   `https://auth.jbogaert.be/application/o/platform/`), het client-ID en het geheim. Opslaan
   controleert of de discovery van de provider bereikbaar is (anders 503 sso_unreachable).
4. Achter Nginx Proxy Manager met een ander adres dan de server zelf ziet: vul **Adres van het
   platform** in (`https://media.jbogaert.be`), zodat de redirect-URI klopt.

## Hoe een login een account vindt

Principe: SSO is een **toevoeging**, geen omzetting. Inloggen met e-mailadres, wachtwoord en 2FA
blijft altijd werken (voor de apps en API-clients, en als Authentik of de proxy plat ligt), en
SSO zet dat nooit uit.

- Alleen de **koppeling** telt (het account in Authentik, `sub`, rij `auth_oidc_links` in de
  tabel `setting`). Een ander e-mailadres in Authentik geeft geen ander account.
- Een bestaand account koppelt **nooit vanzelf**. Een SSO-login met het e-mailadres van een
  bestaand account dat nog niet gekoppeld is, geeft `sso_not_linked`: de gebruiker logt in met
  zijn wachtwoord, gaat naar **Account → Inloggen via Authentik → Koppelen**, bevestigt met zijn
  wachtwoord (en 2FA-code) en logt dan in bij Authentik. Ontkoppelen kan op dezelfde plek. Het
  beveiligingslog toont `sso_linked` en `sso_unlinked`.
- Met "Nieuwe accounts aanmaken" maakt een onbekend (geverifieerd) adres een **gewone gebruiker**
  aan, nooit een beheerder, en alleen als er nog geen account met dat adres is. Zo'n account kan
  bij Account **zelf een wachtwoord instellen** zonder het huidige te kennen (het heeft er nog
  geen), zodat gewoon inloggen ook werkt. Ontkoppelen kan pas daarna.
- De 2FA van het platform geldt niet voor SSO: zet MFA in Authentik aan.
- Een geblokkeerd account blijft geblokkeerd.

Koppelingen van voor deze regel (de eerste login koppelde toen op e-mailadres) blijven staan.

## Problemen

De callback stuurt terug naar `/?sso=<code>`; het inlogscherm zegt er een zin bij. In het log
van de app staat `inloggen via OIDC: <code>`.

| Code | Betekenis |
|------|-----------|
| sso_failed | De provider weigerde, het token klopte niet (handtekening, issuer, client-ID, nonce) of de provider was niet bereikbaar. Klopt de issuer exact (met `/` achteraan)? |
| sso_unknown | Geen account met dat e-mailadres, en "Nieuwe accounts aanmaken" staat uit. |
| sso_not_linked | Er is een account met dat e-mailadres, maar het is niet gekoppeld. De gebruiker koppelt het zelf bij Account. |
| sso_taken | (koppelen) Dat Authentik-account hangt al aan een ander account hier. |
| sso_email | Geen (geverifieerd) e-mailadres in het token. Scope `email` aan? Of zet "vertrouwen" aan. |
| sso_group | Niet in de groep van "Alleen voor deze groep". |
| sso_expired | De cookie met de state ontbrak of was ouder dan 10 minuten (ander venster, of cookies geblokkeerd). |

Een koppeling ongedaan maken: de gebruiker doet het zelf bij Account, of `UPDATE setting SET
value = value - '<sub>' WHERE key = 'auth_oidc_links';` (PostgreSQL).
