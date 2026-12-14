"""De taal van de teksten die de plugin weer zelf maakt (tweetaligheid, webcheck 14/12 ronde 2):
Nederlands of Engels. Eén ContextVar in plaats van een taal door elke functie te geven: de router
zet hem per verzoek (Accept-Language, die de web-app op de taal van de app zet); de meldingen
maken elke tekst in beide talen (`both`), want één melding gaat naar gebruikers van beide talen.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

LANG: ContextVar[str] = ContextVar("weer_lang", default="nl")


def en() -> bool:
    return LANG.get() == "en"


def tr(nl: str, en_text: str) -> str:
    """De tekst in de huidige taal."""
    return en_text if en() else nl


@contextmanager
def use(lang: str) -> Iterator[None]:
    token = LANG.set("en" if lang == "en" else "nl")
    try:
        yield
    finally:
        LANG.reset(token)


def both[T](make: Callable[[], T]) -> tuple[T, T]:
    """(Nederlands, Engels) van dezelfde berekening."""
    with use("nl"):
        nl = make()
    with use("en"):
        return nl, make()
