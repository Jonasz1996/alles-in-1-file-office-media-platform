# Release-checklist (eerste publieke release v0.9.0)

Alles hieronder staat klaar in de eigen repo. Niets is getagd of gepubliceerd: dat gebeurt pas
op Jonas' teken.

## Klaar

- Versie 0.9.0 in `api/app/__init__.py`, `api/pyproject.toml` en `web/package.json`.
- `CHANGELOG.md` met de sectie `[0.9.0]`; `tools/release/notes.py v0.9.0` geeft de releasenotes.
- `.github/workflows/release.yml`: draait alleen op `release: types: [published]` (Jonas
  publiceert de release zelf in de webinterface); bouwt dan het image naar GHCR. Maakt zelf nooit
  een release aan.
- 1-regel-installatie (vaste regel Jonas 14/12): `docs/install.sh` (Linux) en `docs/install.ps1`
  (Windows), via de docs-site op `https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install.sh`
  en `.../install.ps1`. Ze halen `deploy/compose.yaml` uit jbogaert-labs (main) en het image
  `ghcr.io/jbogaert-labs/alles-in-1-file-office-media-platform:latest`. Vereisten-tabel in README en
  docs/install(.nl).md, op metingen (14/12), met dezelfde waarden als de scripts: zonder optionele
  onderdelen 2/4 cores, 1/4 GB RAM, 10/20 GB + bestanden (install.ps1: 4/8 GB RAM voor Windows zelf);
  met alles 2/4 cores, 4/8 GB, 30/50 GB.
- README in de afgesproken volgorde, met onderaan "About this project".
- Documentatiesite EN + NL volgens de vaste regel (Jonas 14/12): `docs/<pagina>.md` (EN) en
  `docs/<pagina>.nl.md` (NL), `mkdocs.yml` in de root (material + mkdocs-static-i18n, suffix,
  geen navigation.instant), site_url `https://docs.jbogaert.be/alles-in-1-file-office-media-platform/`,
  repo_url `https://github.com/jbogaert-labs/alles-in-1-file-office-media-platform`. Pagina's: index,
  install, configuration, backup, updating, security, privacy, faq. De interne notities in `docs/`
  staan in `exclude_docs` en komen niet op de site. `mkdocs build --strict` draait in CI (job Docs).
  Publiceren naar Pages gebeurt centraal via de org-workflow: geen eigen Pages-workflow.
- Documentation-link bovenaan beide README's.
- Screenshots en demo-GIF uit demogegevens (`tools/demo/demo.sh`).
- Licentie AGPL-3.0 (`LICENSE`).
- README EN + NL, `SECURITY.md`, `CONTRIBUTING.md`, issue-templates, PR-template.

## Op Jonas' teken (in deze volgorde)

1. ~~Licentie~~: gekozen op 13/12, AGPL-3.0 (`LICENSE`, README's, `pyproject.toml`, `package.json`).
2. **Datum** in `CHANGELOG.md` bij `[0.9.0]` op de dag van de tag zetten.
3. **Interne notities** nalopen voor de publieke organisatie: `docs/` (ontwerpnotities in het
   Nederlands, ±49 bestanden noemen nog interne IP's of hostnamen; ze staan niet op de docs-site,
   maar de releaseworkflow kan ze toch blokkeren) en testgegevens. Eventueel een verse geschiedenis in de publieke repo.
4. **Release**: Jonas publiceert v0.9.0 zelf in de webinterface (tag v0.9.0, notes uit
   `CHANGELOG.md`); de workflow bouwt dan het image. Pas daarna werken de 1-regel-installaties
   (ze hebben `:latest` op GHCR nodig).
5. **Documentatie**: wordt centraal gepubliceerd via de org-workflow (docs.jbogaert.be). Hier niets te doen.
6. **Discussions**: *Settings → General → Features → Discussions* aanzetten; het issue-template
   `config.yml` kan dan naar Discussions verwijzen.
7. **README** (14/12, ontwerp goedgekeurd door Jonas): `README.md` + `README.nl.md` volgen het
   concept van de GitHub-startpagina (logo, badges, links, screenshots, waarschuwing vroege fase,
   features, snel starten, vereisten, andere manieren, docs, security, steunen, About, licentie).
   De security-badges (Scorecard, CodeQL, Best Practices) blijven HTML-commentaar tot na de
   pentestronde. De About-zin niet aanpassen. Screenshots in `docs/assets/screenshots/`
   (dashboard, files, photos, films, home) komen van een demo-server met verzonnen gegevens en de
   nep-providers van de tests (nooit echte namen, mailadressen, domeinen of IP's).
   Geen eigen `FUNDING.yml`: die van de organisatie geldt.
8. In de plugin `updates` de releasebron (en de docs-URL) naar de publieke repo zetten, als die
   anders heet.
