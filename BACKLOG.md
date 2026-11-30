# Backlog

Jonas (30/11): niet wachten; een eigen backlog van minstens tien punten, elk als eigen PR met
groene CI, één voor één, en een nieuwe backlog als deze leeg is. Wat alleen Jonas kan (mergen,
credentials, destructieve stappen) staat onderaan, gebundeld.

Elke thread heeft hier zijn eigen deel; bij een merge-conflict in dit bestand beide delen houden.

## Tools-tab en platform (thread "Tools-tab in het platform bouwen")

Gestapeld op #40 (en die op #39 … #20). Volgorde = volgorde van werken.

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 1 | Inloggen via Authentik (OIDC, naast de eigen accounts; koppelen op e-mail, instellen in /beheer) | SSO | #41 | klaar, wacht op CI |
| 2 | Statuspagina voor ClusterForge/Zabbix: `/api/v1/metrics` (Prometheus-tekst, met een sleutel) | integratie | | |
| 3 | Audio en video omzetten op /tools (via de mediaworker; mp3, m4a, opus, mp4) | feature | | |
| 4 | PDF's vergelijken (tekst van twee PDF's naast elkaar, met de verschillen) | feature | | |
| 5 | PDF-info: metadata, pagina's, maten, lettertypen, of er formulieren/handtekeningen zijn | feature | | |
| 6 | Bestanden slepen en plakken op elke tool-pagina (nu alleen een knop) | UX | | |
| 7 | Favoriete en recent gebruikte tools bovenaan /tools | UX | | |
| 8 | Zware tools per gebruiker begrenzen (nu alleen 2 tegelijk voor de hele server) | security | | |
| 9 | Opruimen van achtergebleven tijdelijke mappen van de tools bij het starten | robuustheid | | |
| 10 | e2e-rooktest: elke tool op /tools opent zonder fout (Playwright) | tests | | |
| 11 | Handleiding voor gebruikers: "Tools" in de hulp van de app | docs | | |
| 12 | Eigen vertaalmotor (OPUS-MT in analyse), zodat LibreTranslate weg kan | feature | | geblokkeerd (zie onder) |

## Wat Jonas zelf moet doen (gebundeld)

- **Mergen** in deze volgorde: #20 → #21 → #22 → #23 → #32 → #34 → #35 → #39 → #40 → de PR's
  van deze backlog.
- **Authentik (punt 1):** in Authentik een OAuth2/OpenID-provider en applicatie maken; de
  redirect-URI staat in /beheer → Inloggen via Authentik. Client-ID en -geheim daar invullen.
- **Vertaalmotor (punt 12):** huggingface.co toestaan in de cloudomgeving van deze threads (de
  modellen ophalen en de omzetting controleren), en kiezen of analyse in het cluster aan mag.
- **Containers weghalen:** IT-Tools en Stirling PDF, als `docs/tools-containers.md` voor jou
  klopt (na de merge van #39 en #40).
