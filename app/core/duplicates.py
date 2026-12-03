"""Recherche des fichiers en double : mêmes octets, quel que soit leur nom.

Trois passes pour rester rapide : on regroupe par taille, puis par empreinte des premiers Ko, et enfin par
empreinte du fichier entier. Deux fichiers ne sont jamais déclarés identiques sur leur nom ou leur taille seuls.

Les fichiers « disponibles en ligne uniquement » (OneDrive…) sont ignorés : les lire forcerait leur
téléchargement (des Go parfois), et une lecture bloquée pendant ce téléchargement empêche d'arrêter la recherche.
"""

from __future__ import annotations

import hashlib
import os
import threading
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from app.core.bigfiles import _SKIP_DIR_NAMES, _SKIP_FILE_NAMES
from app.i18n import tr

HEAD_BYTES = 64 * 1024
CHUNK = 1024 * 1024
CLOUD_ATTRIBUTES = 0x00001000 | 0x00040000 | 0x00400000  # OFFLINE | RECALL_ON_OPEN | RECALL_ON_DATA_ACCESS


@dataclass
class DuplicateFile:
    path: str
    modified: datetime

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def folder(self) -> str:
        return os.path.dirname(self.path)


@dataclass
class DuplicateGroup:
    size: int
    files: list[DuplicateFile]

    @property
    def wasted(self) -> int:
        """Espace récupérable en ne gardant qu'un exemplaire."""
        return self.size * (len(self.files) - 1)


def _walk(root: str, min_size: int, cancel: threading.Event | None,
          progress: Callable[[str], None] | None,
          counters: dict[str, int] | None = None) -> dict[int, list[tuple[str, float]]]:
    by_size: dict[int, list[tuple[str, float]]] = defaultdict(list)
    stack = [root]
    dirs = 0
    while stack:
        if cancel is not None and cancel.is_set():
            break
        current = stack.pop()
        dirs += 1
        if progress and dirs % 200 == 0:
            progress(f"{dirs} dossiers parcourus… {current[-60:]}")
        try:
            with os.scandir(current) as it:
                entries = list(it)
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink() or getattr(entry, "is_junction", lambda: False)():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if entry.name.lower() not in _SKIP_DIR_NAMES and not entry.name.startswith("$"):
                        stack.append(entry.path)
                    continue
                if entry.name.lower() in _SKIP_FILE_NAMES:
                    continue
                st = entry.stat(follow_symlinks=False)
                if st.st_size < min_size:
                    continue
                if getattr(st, "st_file_attributes", 0) & CLOUD_ATTRIBUTES:
                    if counters is not None:
                        counters["cloud"] = counters.get("cloud", 0) + 1
                    continue
                by_size[st.st_size].append((entry.path, st.st_mtime))
            except OSError:
                continue
    return by_size


def _hash(path: str, limit: int | None, cancel: threading.Event | None) -> bytes | None:
    digest = hashlib.blake2b(digest_size=20)
    remaining = limit
    try:
        with open(path, "rb") as f:
            while remaining is None or remaining > 0:
                if cancel is not None and cancel.is_set():
                    return None
                data = f.read(CHUNK if remaining is None else min(CHUNK, remaining))
                if not data:
                    break
                digest.update(data)
                if remaining is not None:
                    remaining -= len(data)
    except OSError:
        return None
    return digest.digest()


def _split(candidates: list[tuple[str, float]], limit: int | None,
           cancel: threading.Event | None) -> list[list[tuple[str, float]]]:
    groups: dict[bytes, list[tuple[str, float]]] = defaultdict(list)
    for path, mtime in candidates:
        h = _hash(path, limit, cancel)
        if h is not None:
            groups[h].append((path, mtime))
    return [g for g in groups.values() if len(g) > 1]


def find_duplicates(root: str, min_size: int = 1024 * 1024, cancel: threading.Event | None = None,
                    progress: Callable[[str], None] | None = None,
                    counters: dict[str, int] | None = None) -> list[DuplicateGroup]:
    """Groupes de fichiers identiques sous `root`, du plus grand gaspillage au plus petit.

    `counters["cloud"]` : nombre de fichiers en ligne uniquement ignorés."""
    by_size = _walk(root, max(1, min_size), cancel, progress, counters)
    candidates = [(size, files) for size, files in by_size.items() if len(files) > 1]
    total = len(candidates)
    result: list[DuplicateGroup] = []
    for index, (size, files) in enumerate(sorted(candidates, key=lambda c: c[0], reverse=True)):
        if cancel is not None and cancel.is_set():
            break
        if progress and index % 20 == 0:
            progress(tr("Comparaison du contenu… {index}/{total}", index=index, total=total))
        for head_group in _split(files, HEAD_BYTES, cancel):
            same = head_group if size <= HEAD_BYTES else _split(head_group, None, cancel)
            groups = [same] if size <= HEAD_BYTES else same
            for group in groups:
                ordered = sorted(group, key=lambda f: f[1])      # le plus ancien d'abord (l'original)
                result.append(DuplicateGroup(size, [DuplicateFile(p, datetime.fromtimestamp(m))
                                                    for p, m in ordered]))
    return sorted(result, key=lambda g: g.wasted, reverse=True)


def copies_to_remove(group: DuplicateGroup) -> list[DuplicateFile]:
    """Proposition par défaut : garder le plus ancien exemplaire (souvent l'original), retirer les autres."""
    return group.files[1:]
