"""API-documentatie alleen buiten productie (pentest 13/12: /redoc publiek leesbaar)."""

from app.config import Settings
from app.main import api_docs_on


def test_standaard_uit_in_productie():
    assert api_docs_on(Settings(environment="production")) is False
    assert api_docs_on(Settings(environment="development")) is True


def test_keuze_wint():
    assert api_docs_on(Settings(environment="production", api_docs="aan")) is True
    assert api_docs_on(Settings(environment="development", api_docs="uit")) is False
