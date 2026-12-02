"""Catalogues de traduction.

Chaque module de ce dossier définit `ENTRIES` : texte français -> (en, es, de, it, pt, nl), dans cet ordre.
Les {champs} doivent rester identiques (même nom) : `python tools/i18n_check.py` le vérifie.
"""

from __future__ import annotations

import importlib
import pkgutil

ORDER = ("en", "es", "de", "it", "pt", "nl")

# Valeurs internes (catégories, noms par défaut…) gardées en français dans le code et traduites à l'affichage.
EXTRA_SOURCES = ("Windows", "Navigateurs", "Applications", "Développement", "Microsoft 365", "Inconnu")


def _load() -> dict[str, dict[str, str]]:
    catalog: dict[str, dict[str, str]] = {}
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
        module = importlib.import_module(f"{__name__}.{info.name}")
        for source, values in module.ENTRIES.items():
            catalog[source] = dict(zip(ORDER, values))
    return catalog


CATALOG = _load()
