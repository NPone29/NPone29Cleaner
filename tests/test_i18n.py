import importlib.util
from pathlib import Path

import pytest

from app import i18n
from app.i18n import tr
from app.utils.fmt import human_size

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def restore_language():
    previous = i18n.language()
    yield
    i18n.set_language(previous)


def _i18n_check():
    spec = importlib.util.spec_from_file_location("i18n_check", ROOT / "tools" / "i18n_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_catalog_is_complete_and_valid():
    missing, problems = _i18n_check().check()
    assert missing == []
    assert problems == []


def test_every_locale_file_is_loaded():
    # Les catalogues sont importés en toutes lettres (sinon absents du .exe PyInstaller) : aucun fichier oublié.
    from app import locales

    files = {p.stem for p in (ROOT / "app" / "locales").glob("*.py") if p.stem != "__init__"}
    assert {m.__name__.rsplit(".", 1)[1] for m in locales.MODULES} == files


def test_translation_and_fields():
    i18n.set_language("de")
    assert tr("Sauvegarde") == "Sicherung"
    assert tr("Total : {size}", size="2 GB") == "Gesamt: 2 GB"


def test_french_is_the_source():
    i18n.set_language("fr")
    assert tr("Sauvegarde") == "Sauvegarde"
    assert tr("Total : {size}", size="2 Go") == "Total : 2 Go"


def test_missing_translation_falls_back_to_english_then_french(monkeypatch):
    from app.locales import CATALOG

    monkeypatch.setitem(CATALOG, "Texte de test", {"en": "Test text"})
    i18n.set_language("es")
    assert tr("Texte de test") == "Test text"
    assert tr("Texte absent du catalogue") == "Texte absent du catalogue"


def test_broken_translation_uses_french(monkeypatch):
    i18n.set_language("en")
    monkeypatch.setitem(i18n._table, "Total : {size}", "Total: {taille}")
    assert tr("Total : {size}", size="1 GB") == "Total : 1 GB"


def test_unknown_language_becomes_english():
    assert i18n.set_language("xx") == "en"
    assert i18n.language() == "en"


def test_preferred_language_order(monkeypatch):
    monkeypatch.setattr(i18n, "installer_language", lambda: "de")
    monkeypatch.setattr(i18n, "system_language", lambda: "it")
    assert i18n.preferred_language("nl") == "nl"
    assert i18n.preferred_language(None) == "de"
    assert i18n.preferred_language("xx") == "de"

    monkeypatch.setattr(i18n, "installer_language", lambda: None)
    assert i18n.preferred_language(None) == "it"

    monkeypatch.setattr(i18n, "system_language", lambda: None)
    assert i18n.preferred_language(None) == "en"


def test_size_units_follow_language():
    i18n.set_language("fr")
    assert human_size(1536) == "1,5 Ko"
    assert human_size(512) == "512 o"
    i18n.set_language("en")
    assert human_size(1536) == "1.5 KB"
    assert human_size(512) == "512 B"
    i18n.set_language("de")
    assert human_size(1536) == "1,5 KB"
