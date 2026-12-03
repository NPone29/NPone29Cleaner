"""Vérifie les traductions : textes sans traduction, traductions en trop, {champs} différents.

    python tools/i18n_check.py            -> rapport (code de retour 1 s'il manque quelque chose)
    python tools/i18n_check.py --missing  -> liste des textes français sans traduction (fichier par fichier)

Les textes à traduire sont les chaînes littérales passées à tr(...) ou translate(code, ...) dans app/ et main.py,
plus EXTRA_SOURCES dans app/locales/__init__.py (valeurs internes traduites seulement à l'affichage).
"""

from __future__ import annotations

import ast
import string
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def source_texts() -> dict[str, list[str]]:
    """Texte français -> fichiers où il apparaît."""
    found: dict[str, list[str]] = {}
    files = [ROOT / "main.py", *sorted((ROOT / "app").rglob("*.py"))]
    for path in files:
        if "locales" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            index = {"tr": 0, "translate": 1}.get(name)
            if index is None or len(node.args) <= index:
                continue
            arg = node.args[index]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                found.setdefault(arg.value, []).append(path.relative_to(ROOT).as_posix())
    from app.locales import EXTRA_SOURCES

    for text in EXTRA_SOURCES:
        found.setdefault(text, []).append("app/locales/__init__.py")
    return found


def fields(text: str) -> list[str]:
    return sorted(f"{name}{':' + spec if spec else ''}".split(":")[0] for _lit, name, spec, _conv in
                  string.Formatter().parse(text) if name is not None)


def check() -> tuple[list[str], list[str]]:
    from app.i18n import LANGUAGES, SOURCE
    from app.locales import CATALOG

    sources = source_texts()
    langs = [c for c in LANGUAGES if c != SOURCE]
    problems: list[str] = []
    missing = [t for t in sources if t not in CATALOG or any(not CATALOG[t].get(c) for c in langs)]
    for text, translations in CATALOG.items():
        if text not in sources:
            problems.append(f"Traduction inutilisée : {text!r}")
            continue
        try:
            expected = fields(text)
        except ValueError as exc:
            problems.append(f"Texte français invalide ({exc}) : {text!r}")
            continue
        for code, value in translations.items():
            try:
                got = fields(value)
            except ValueError as exc:
                problems.append(f"[{code}] format invalide ({exc}) : {value!r}")
                continue
            if got != expected:
                problems.append(f"[{code}] champs {got} au lieu de {expected} : {value!r}")
    return missing, problems


def main() -> int:
    if "--missing" in sys.argv:
        sources = source_texts()
        from app.locales import CATALOG

        by_file: dict[str, list[str]] = {}
        for text, where in sources.items():
            if text not in CATALOG:
                by_file.setdefault(where[0], []).append(text)
        for path, texts in sorted(by_file.items()):
            print(f"== {path} ({len(texts)})")
            for t in texts:
                print(repr(t))
        return 0
    missing, problems = check()
    for p in problems:
        print(p)
    print(f"{len(missing)} texte(s) sans traduction complète, {len(problems)} problème(s).")
    return 1 if missing or problems else 0


if __name__ == "__main__":
    sys.exit(main())
