"""Catalogues de traduction.

Chaque module de ce dossier définit `ENTRIES` : texte français -> (en, es, de, it, pt, nl), dans cet ordre.
Les {champs} doivent rester identiques (même nom) : `python tools/i18n_check.py` le vérifie.

Les modules sont importés un par un, en toutes lettres : PyInstaller n'embarque dans le .exe que ce qu'il voit
importé (une recherche des fichiers du dossier au lancement ne trouvait rien dans le .exe, qui restait en
français). Un nouveau fichier de traduction s'ajoute donc aussi à MODULES (tests/test_i18n.py le vérifie).
"""

from __future__ import annotations

from app.locales import (
    core_backup,
    core_diagnostic,
    core_drivers,
    core_hardware,
    core_tools,
    ui_app,
    ui_backup_a,
    ui_backup_b,
    ui_pages_a,
    ui_pages_b,
    ui_pages_c,
)

ORDER = ("en", "es", "de", "it", "pt", "nl")

# Valeurs internes (catégories, noms par défaut…) gardées en français dans le code et traduites à l'affichage.
EXTRA_SOURCES = ("Windows", "Navigateurs", "Applications", "Développement", "Microsoft 365", "Inconnu")

MODULES = (core_backup, core_diagnostic, core_drivers, core_hardware, core_tools, ui_app, ui_backup_a,
           ui_backup_b, ui_pages_a, ui_pages_b, ui_pages_c)


def _load() -> dict[str, dict[str, str]]:
    catalog: dict[str, dict[str, str]] = {}
    for module in MODULES:
        for source, values in module.ENTRIES.items():
            catalog[source] = dict(zip(ORDER, values))
    return catalog


CATALOG = _load()
