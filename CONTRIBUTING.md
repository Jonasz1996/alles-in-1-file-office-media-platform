# Contributing

English · [Nederlands](CONTRIBUTING.nl.md)

Thank you for helping!

- **Bugs and ideas**: open an issue with one of the templates. Include the version from
  *Admin → About & updates*.
- **Security problems**: never in a public issue, see [SECURITY.md](SECURITY.md).
- **Pull requests**: one topic per PR, with tests. New features are built as a plugin
  (`docs/plugins.md`): switchable, and nothing in the core when off. All user-facing text goes
  through the translation files (`web/src/i18n/areas/<area>.nl.ts` and `.en.ts`), never
  hard-coded.

## Development

```bash
# API
cd api && uv sync && uv run pytest -q && uv run ruff check . && uv run ruff format --check .
# Web app
cd web && npm ci && npm run typecheck && npm test && npm run build && npm run budget
# Documentation site
pip install -r requirements-docs.txt && mkdocs serve
```

Screenshots for the docs come from demo data only (`tools/demo/`), never from a real
installation.

## Releases

Versions follow semver. Add the changes to `CHANGELOG.md` under a `## [X.Y.Z]` heading, bump
`api/app/__init__.py`. The maintainer publishes the release `vX.Y.Z` in the GitHub web interface
with those notes; the release workflow then builds the image on GHCR (amd64 and arm64) and publishes the
documentation. Never create releases from a workflow or a script.

## Licence

The project is licensed under the [AGPL-3.0](LICENSE). By sending a pull request you agree that
your contribution is licensed under the same terms.
