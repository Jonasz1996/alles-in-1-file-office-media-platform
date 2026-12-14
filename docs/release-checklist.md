# Release-checklist (eerste publieke release v0.9.0)

Alles hieronder staat klaar in de eigen repo. Niets is getagd of gepubliceerd: dat gebeurt pas
op Jonas' teken.

## Klaar

- Versie 0.9.0 in `api/app/__init__.py`, `api/pyproject.toml` en `web/package.json`.
- `CHANGELOG.md` met de sectie `[0.9.0]`; `tools/release/notes.py v0.9.0` geeft de releasenotes.
- **Publiceren naar `jbogaert-labs/media`** (Jonas 14/12): de dev-repo houdt zijn naam, de
  publieke repo heet `media`. `.github/workflows/publiceer.yml` (Actions → Run workflow, inputs
  `version` en `dry_run`, standaard dry-run) roept
  `jbogaert-labs/.github/.github/workflows/publish-to-public.yml@main` aan: schone export zonder
  `.publicignore` en de dev-workflows, gitleaks + scan op interne adressen (uitzonderingen in
  `.release-allow`, één regex per regel, GEEN commentaar: een kapotte regex maakt de org-scan stil
  "schoon"), en zonder dry-run één commit + tag `vX.Y.Z` in de publieke repo. Lokaal dezelfde scan:
  `tools/release/publiek-scan.sh`.
- `.github/public-workflows/release.yml` wordt de release-workflow van de publieke repo: alleen op
  `release: types: [published]` (Jonas publiceert zelf in de webinterface); bouwt het image
  `ghcr.io/jbogaert-labs/media` (amd64) en de docs naar GitHub Pages (`docs.jbogaert.be/media/`).
  Maakt zelf nooit een release aan. In de dev-repo draait er geen release-workflow meer.
- `.publicignore`: interne docs (alles in `docs/` behalve de sitepagina's, de installers en
  `assets/`), `infra/cluster`, `infra/ansible`, `infra/inventaris`, `infra/scripts`,
  `infra/single/README.md` + `tests/`, `api/tests`, `api/tests_analyse`, `e2e`, de BACKLOG's.
- Bewuste uitzonderingen (`.release-allow`): docs.jbogaert.be/media, de sponsorlink, generieke
  voorbeeldadressen 192.168.0/1.x en 10.0.0.x, de RFC 1918-lijst, en `clients_repo` (de client-apps
  komen nog uit de release `clients` van de dev-repo).
- 1-regel-installatie (vaste regel Jonas 14/12): `docs/install.sh` (Linux) en `docs/install.ps1`
  (Windows), via de docs-site op `https://docs.jbogaert.be/media/install.sh`
  en `.../install.ps1`. Ze halen `deploy/compose.yaml` uit jbogaert-labs (main) en het image
  `ghcr.io/jbogaert-labs/media:latest`. Vereisten-tabel in README en
  docs/install(.nl).md, op metingen (14/12), met dezelfde waarden als de scripts: zonder optionele
  onderdelen 2/4 cores, 1/4 GB RAM, 10/20 GB + bestanden (install.ps1: 4/8 GB RAM voor Windows zelf);
  met alles 2/4 cores, 4/8 GB, 30/50 GB.
- README in de afgesproken volgorde, met onderaan "About this project".
- Documentatiesite EN + NL volgens de vaste regel (Jonas 14/12): `docs/<pagina>.md` (EN) en
  `docs/<pagina>.nl.md` (NL), `mkdocs.yml` in de root (material + mkdocs-static-i18n, suffix,
  geen navigation.instant), site_url `https://docs.jbogaert.be/media/`,
  repo_url `https://github.com/jbogaert-labs/media`. Pagina's: index,
  install, configuration, backup, updating, security, privacy, faq. De interne notities in `docs/`
  staan in `exclude_docs` en komen niet op de site. `mkdocs build --strict` draait in CI (job Docs).
  Publiceren naar Pages: release.yml van de publieke repo (Jonas 14/12, vervangt de centrale regel).
- Documentation-link bovenaan beide README's.
- Screenshots en demo-GIF uit demogegevens (`tools/demo/demo.sh`).
- Licentie AGPL-3.0 (`LICENSE`).
- README EN + NL, `SECURITY.md`, `CONTRIBUTING.md`, issue-templates, PR-template.

## Op Jonas' teken (in deze volgorde)

1. ~~Licentie~~: gekozen op 13/12, AGPL-3.0 (`LICENSE`, README's, `pyproject.toml`, `package.json`).
2. **Dry-run**: Actions → *Publiceer naar jbogaert-labs/media* → version `0.9.0`, dry_run aan.
   Het artifact `public-export-v0.9.0` nakijken.
3. **Publiceren**: dezelfde workflow met dry_run uit: commit + tag `v0.9.0` in jbogaert-labs/media.
4. **Pages** in jbogaert-labs/media: *Settings → Pages → Source: GitHub Actions* (eenmalig).
5. **Release**: Jonas publiceert v0.9.0 zelf in de webinterface van jbogaert-labs/media (tag
   v0.9.0, notes uit `CHANGELOG.md`); release.yml bouwt dan het image en de docs. Pas daarna
   werken de 1-regel-installaties (ze hebben `:latest` op GHCR nodig).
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
8. ~~Releasebron van de plugin `updates`~~: standaard `jbogaert-labs/media` (14/12).
