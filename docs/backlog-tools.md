# Backlog: Tools-tab en losse containers vervangen

Het deel van de thread "Tools-tab in het platform bouwen" bij de hoofdbacklog in `BACKLOG.md`
(PR #41, thread "Backlog zelfstandig afwerken"). Punt 1 (Authentik) en de gezondheid/metrics voor
ClusterForge (punt 4 daar) liggen hier. Elk punt is een eigen PR met groene CI.

Gestapeld op #40 (en die op #39 … #20). Volgorde = volgorde van werken.

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 1 | Inloggen via Authentik (OIDC, naast de eigen accounts; koppelen op e-mail, instellen in /beheer) | SSO | #46 | klaar, wacht op CI |
| 2 | Gezondheid met details voor ClusterForge/Zabbix: `/health/details` (JSON) en `/metrics` (Prometheus-tekst), met een token (= punt 4 van BACKLOG.md) | integratie | #50 | klaar, wacht op CI |
| 3 | Audio en video omzetten op /tools (via de mediaworker; mp3, m4a, opus, mp4) | feature | | later: vraagt een nieuwe opdracht in de mediaworker |
| 4 | PDF's vergelijken (tekst van twee PDF's naast elkaar, met de verschillen) | feature | #58 | klaar, wacht op CI |
| 5 | PDF-info: metadata, pagina's, maten, lettertypen, of er formulieren/handtekeningen zijn | feature | #54 | klaar, wacht op CI |
| 6 | Bestanden slepen en plakken op elke tool-pagina (nu alleen een knop) | UX | #60 | klaar, wacht op CI |
| 7 | Favoriete en recent gebruikte tools bovenaan /tools | UX | #66 | klaar, wacht op CI |
| 8 | Zware tools per gebruiker begrenzen (nu alleen 2 tegelijk voor de hele server) | security | #73 | klaar, wacht op CI: 1 per gebruiker, 2 op de server |
| 9 | Opruimen van achtergebleven tijdelijke mappen van de tools (bij het starten wiste elke node de gedeelde map helemaal; in het cluster nu alleen wat ouder is dan 6 uur, plus elk uur) | robuustheid | #70 | klaar, wacht op CI |
| 10 | e2e-rooktest: elke tool op /tools opent zonder fout (Playwright) | tests | #?? | klaar, wacht op CI |
| 11 | Handleiding voor gebruikers: "Tools" (docs/handleiding/tools.md) | docs | #?? | klaar, wacht op CI |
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
