# Release-checklist (eerste publieke release v0.9.0)

Alles hieronder staat klaar in de eigen repo. Niets is getagd of gepubliceerd: dat gebeurt pas
op Jonas' teken.

## Klaar

- Versie 0.9.0 in `api/app/__init__.py`, `api/pyproject.toml` en `web/package.json`.
- `CHANGELOG.md` met de sectie `[0.9.0]`; `tools/release/notes.py v0.9.0` geeft de releasenotes.
- `.github/workflows/release.yml`: draait alleen bij een tag `v*.*.*` (image naar GHCR,
  GitHub-release met de notes uit de changelog).
- Documentatiesite EN + NL in `docs-site/` (MkDocs Material); `.github/workflows/docs.yml`
  bouwt hem bij elke PR en zet hem alleen live met *Run workflow* → `publish = true`.
- Screenshots en demo-GIF uit demogegevens (`tools/demo/demo.sh`).
- Licentie AGPL-3.0 (`LICENSE`).
- README EN + NL, `SECURITY.md`, `CONTRIBUTING.md`, issue-templates, PR-template.

## Op Jonas' teken (in deze volgorde)

1. ~~Licentie~~: gekozen op 13/12, AGPL-3.0 (`LICENSE`, README's, `pyproject.toml`, `package.json`).
2. **Datum** in `CHANGELOG.md` bij `[0.9.0]` op de dag van de tag zetten.
3. **Interne notities** nalopen voor de publieke organisatie: `docs/` (ontwerpnotities in het
   Nederlands) en testgegevens. Eventueel een verse geschiedenis in de publieke repo.
4. **Tag**: `git tag -a v0.9.0 -m "v0.9.0" && git push origin v0.9.0` (de workflow doet de rest).
5. **GitHub Pages**: *Settings → Pages → Source: GitHub Actions*, dan *Actions → Docs → Run
   workflow* met `publish = true`.
6. **Discussions**: *Settings → General → Features → Discussions* aanzetten; het issue-template
   `config.yml` kan dan naar Discussions verwijzen.
7. In de plugin `updates` de releasebron (en de docs-URL) naar de publieke repo zetten, als die
   anders heet.
