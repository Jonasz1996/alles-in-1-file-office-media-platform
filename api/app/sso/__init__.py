"""Het platform als inlogdienst voor andere apps (plugin "sso-apps", docs/sso-apps.md).

Andere systemen in huis (Home Assistant, TrueNAS, ...) laten je inloggen met je platform-account.
Alles staat in `core.py`, in drie delen:

- `clients`: welke apps er mogen (setting "sso_clients"); het geheim alleen als SHA-256.
- `keys`: de RSA-sleutel waarmee het platform id_tokens ondertekent (setting "sso_key",
  versleuteld met het app-geheim, zoals de sleutel van Vertalen).
- `codes`: de eenmalige autorisatiecodes (setting "sso_codes", 60 s, op elke node dezelfde).

SSO komt erbij en vervangt niets: elke app houdt haar eigen lokale login. De kern importeert
niets hiervan: alleen de plugin (app/plugins/catalog.py).
"""
