# Bijdragen

[English](CONTRIBUTING.md) · Nederlands

Bedankt voor je hulp!

- **Bugs en ideeën**: open een issue met een van de sjablonen. Vermeld de versie uit *Beheer →
  Over & updates*.
- **Beveiligingsproblemen**: nooit in een publiek issue, zie [SECURITY.nl.md](SECURITY.nl.md).
- **Pull requests**: één onderwerp per PR, met tests. Nieuwe functies komen als plugin
  (`docs/plugins.md`): aan en uit te zetten, en niets in de kern als ze uit staan. Alle tekst die
  een gebruiker ziet gaat via de vertaalbestanden (`web/src/i18n/areas/<gebied>.nl.ts` en
  `.en.ts`), nooit vast in de code.

## Ontwikkelen

```bash
# API
cd api && uv sync && uv run pytest -q && uv run ruff check . && uv run ruff format --check .
# Webapp
cd web && npm ci && npm run typecheck && npm test && npm run build && npm run budget
# Documentatiesite
pip install -r requirements-docs.txt && mkdocs serve
```

Schermafbeeldingen voor de documentatie komen alleen van demogegevens (`tools/demo/`), nooit van
een echte installatie.

## Releases

Versies volgen semver. Zet de wijzigingen in `CHANGELOG.md` onder een kop `## [X.Y.Z]` (de
release notes zijn in het Engels) en verhoog `api/app/__init__.py`. De maintainer publiceert de
release `vX.Y.Z` in de webinterface van GitHub met die notes; de release-workflow bouwt dan het
image op GHCR (amd64 en arm64) en publiceert de documentatie. Maak nooit releases vanuit een
workflow of een script.

## Licentie

Het project valt onder de [AGPL-3.0](LICENSE). Met een pull request ga je ermee akkoord dat jouw
bijdrage onder dezelfde voorwaarden valt.
