"""De taal van de commandoregel (python -m app.cli, en wat install.sh daarvan laat zien).

PLATFORM_CLI_LANG, anders de standaardtaal van het platform (PLATFORM_DEFAULT_LOCALE), anders
Nederlands (zoals voor 0.9.1: wat een script of test van de uitvoer leest, blijft zo). Regels die
een script leest (de eerste regel van analyse-status: "Analyse: ok") blijven altijd hetzelfde.
"""

from __future__ import annotations

import os


def english() -> bool:
    lang = os.environ.get("PLATFORM_CLI_LANG") or os.environ.get("PLATFORM_DEFAULT_LOCALE") or ""
    return lang.strip().lower().startswith("en")


def t(nl: str, en: str) -> str:
    """De tekst in de taal van de commandoregel."""
    return en if english() else nl


def yes(answer: str) -> bool:
    """Een bevestiging, in beide talen."""
    return answer.strip().lower() in ("ja", "j", "yes", "y")
