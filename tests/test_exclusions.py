"""Motifs d'exclusion de la sauvegarde : une seule expression compilée, même résultat que fnmatch."""

import fnmatch

from app.core.backup import DEFAULT_EXCLUDES, _excluded

NAMES = ["Thumbs.db", "desktop.ini", "~$Rapport.docx", "photo.JPG", "notes.tmp", "a.TMP", "film.mkv",
         "fichier", "cache.part", ".DS_Store", "x[1].txt", "é.crdownload"]


def _reference(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(name.lower(), p.lower()) for p in patterns)


def test_same_result_as_fnmatch():
    patterns = list(DEFAULT_EXCLUDES) + ["*.mkv", "x[[]1].txt", "fich?er"]
    for name in NAMES:
        assert _excluded(name, patterns) == _reference(name, patterns), name


def test_no_patterns():
    assert not _excluded("Thumbs.db", [])
