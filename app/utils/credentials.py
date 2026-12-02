"""Gestionnaire d'identifiants Windows : liste et suppression d'identifiants enregistrés.

Passe par l'API Windows (CredEnumerateW / CredDeleteW) plutôt que par `cmdkey`, dont la sortie
dépend de la langue de Windows. Seuls les noms des identifiants sont lus, jamais les mots de passe.
"""

from __future__ import annotations

import ctypes
import fnmatch
import logging
from ctypes import wintypes
from dataclasses import dataclass
from app.i18n import tr

log = logging.getLogger(__name__)


class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


class CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        (tr("Type"), wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.c_void_p),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


@dataclass(frozen=True)
class StoredCredential:
    target: str
    type: int


def list_credentials() -> list[StoredCredential]:
    """Identifiants enregistrés pour l'utilisateur courant (nom et type uniquement)."""
    try:
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    except (OSError, AttributeError):
        return []
    count = wintypes.DWORD()
    creds = ctypes.POINTER(ctypes.POINTER(CREDENTIALW))()
    if not advapi.CredEnumerateW(None, 0, ctypes.byref(count), ctypes.byref(creds)):
        return []       # ERROR_NOT_FOUND : aucun identifiant
    try:
        found = []
        for i in range(count.value):
            cred = creds[i].contents
            if cred.TargetName:
                found.append(StoredCredential(cred.TargetName, cred.Type))
        return found
    finally:
        advapi.CredFree(creds)


def delete_credential(cred: StoredCredential) -> bool:
    try:
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    except (OSError, AttributeError):
        return False
    ok = bool(advapi.CredDeleteW(cred.target, cred.type, 0))
    if not ok:
        log.warning("Identifiant non supprimé : %s (erreur %s)", cred.target, ctypes.get_last_error())
    return ok


def matching(creds: list[StoredCredential], patterns: tuple[str, ...]) -> list[StoredCredential]:
    """Identifiants dont le nom correspond à l'un des motifs (fnmatch, sans tenir compte de la casse).

    Le préfixe « LegacyGeneric:target= » ajouté par certaines versions de Windows est ignoré.
    """
    result = []
    for cred in creds:
        name = cred.target.lower()
        if name.startswith("legacygeneric:target="):
            name = name[len("legacygeneric:target="):]
        if any(fnmatch.fnmatchcase(name, p.lower()) for p in patterns):
            result.append(cred)
    return result


def delete_matching(patterns: tuple[str, ...]) -> tuple[int, int]:
    """Supprime les identifiants correspondants ; renvoie (supprimés, échecs)."""
    deleted = failed = 0
    for cred in matching(list_credentials(), patterns):
        if delete_credential(cred):
            deleted += 1
        else:
            failed += 1
    return deleted, failed
