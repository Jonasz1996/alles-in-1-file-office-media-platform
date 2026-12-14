"""Inzichten (plugin `inzichten`, docs/inzichten.md): dashboards en monitoring over de gegevens
van het platform zelf, zoals Power BI maar eigen code.

- sources.py: de vaste lijst van bronnen met hun maten en indelingen (geen vrije SQL);
- query.py: een tegel-vraag omzetten in één SELECT, met cache;
- dashboards.py: standaard dashboards en de vorm van een tegel;
- meter.py: de achtergrondtaak die elke minuut het systeem meet (alleen als de plugin aan staat).

Niets hiervan wordt geïmporteerd als de plugin uit staat (tests/test_plugins_kosten.py).
"""
