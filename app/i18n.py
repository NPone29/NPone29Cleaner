"""Traduction de l'interface.

Les textes sont écrits en français dans le code et passent par `tr()` :

    tr("Analyse terminée")
    tr("{count} fichier(s) trouvé(s)", count=len(files))

Les traductions sont dans `app/locales/` (un dictionnaire par partie de l'application : texte français → texte de
chaque langue). Un texte sans traduction s'affiche en anglais, sinon en français : jamais de case vide.

La langue est choisie au démarrage (`set_language`), avant d'importer l'interface : les libellés définis au niveau
des modules (menus, listes…) sont traduits à l'import. Changer de langue demande donc de relancer l'application.
Vérification des catalogues : `python tools/i18n_check.py` (et le test tests/test_i18n.py).
"""

from __future__ import annotations

import ctypes
import logging
import sys

log = logging.getLogger(__name__)

SOURCE = "fr"
FALLBACK = "en"
# Code -> nom de la langue dans cette langue (affiché tel quel dans la liste de choix).
LANGUAGES: dict[str, str] = {
    "fr": "Français",
    "en": "English",
    "es": "Español",
    "de": "Deutsch",
    "it": "Italiano",
    "pt": "Português",
    "nl": "Nederlands",
}
# Langue principale Windows (PRIMARYLANGID) -> code.
_WINDOWS_LANGS = {0x0C: "fr", 0x09: "en", 0x0A: "es", 0x07: "de", 0x10: "it", 0x16: "pt", 0x13: "nl"}
REGISTRY_KEY = r"Software\NPone29Cleaner"      # valeur « Language » écrite par l'installateur

_language = SOURCE
_table: dict[str, str] = {}


def language() -> str:
    return _language


def set_language(code: str | None) -> str:
    """Active une langue (code inconnu : anglais). Renvoie le code retenu."""
    global _language, _table
    code = code if code in LANGUAGES else FALLBACK
    _language = code
    _table = {} if code == SOURCE else _build_table(code)
    return code


def _build_table(code: str) -> dict[str, str]:
    from app.locales import CATALOG

    table = {}
    for source, translations in CATALOG.items():
        text = translations.get(code) or translations.get(FALLBACK)
        if text:
            table[source] = text
    return table


def tr(text: str, /, **values) -> str:
    """Texte traduit dans la langue active ; `values` remplit les {champs} (format de str.format)."""
    translated = _table.get(text, text)
    if not values:
        return translated
    try:
        return translated.format(**values)
    except (KeyError, IndexError, ValueError):
        # Traduction abîmée : le texte français, lui, est toujours correct.
        log.warning("Traduction invalide (%s) : %r", _language, translated)
        return text.format(**values)


def translate(code: str, text: str, /, **values) -> str:
    """Texte dans une autre langue que celle de l'interface (ex. message affiché juste après un choix de langue)."""
    if code == SOURCE:
        translated = text
    else:
        from app.locales import CATALOG

        entry = CATALOG.get(text, {})
        translated = entry.get(code) or entry.get(FALLBACK) or text
    return translated.format(**values) if values else translated


def decimal(text: str) -> str:
    """« 1.5 » -> « 1,5 » sauf en anglais."""
    return text if _language == "en" else text.replace(".", ",")


# --------------------------------------------------------------------------- langue au démarrage

def system_language() -> str | None:
    """Langue de l'interface de Windows, si elle fait partie des langues proposées."""
    if not sys.platform.startswith("win"):
        return None
    try:
        langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    except (AttributeError, OSError):
        return None
    return _WINDOWS_LANGS.get(langid & 0x3FF)


def installer_language() -> str | None:
    """Langue choisie dans l'installateur (registre de l'utilisateur, sinon de la machine)."""
    if not sys.platform.startswith("win"):
        return None
    import winreg

    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, REGISTRY_KEY) as key:
                value, _kind = winreg.QueryValueEx(key, "Language")
        except OSError:
            continue
        if isinstance(value, str) and value in LANGUAGES:
            return value
    return None


def preferred_language(saved: str | None) -> str:
    """Réglage de l'utilisateur, sinon choix de l'installateur, sinon langue de Windows, sinon anglais."""
    for candidate in (saved, installer_language(), system_language()):
        if candidate in LANGUAGES:
            return candidate
    return FALLBACK
