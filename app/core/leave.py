"""« Je quitte le PC » : déconnexion de tous les comptes, effacement des traces, puis verrouillage ou fermeture
de la session Windows. Pensé pour les PC partagés (école, famille) ou avant de prêter son ordinateur.
"""

from __future__ import annotations

import ctypes
import logging
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from app.core import cleaner, logout
from app.core.logout import LogoutOptions, LogoutResult, ProcessMatch
from app.utils import winapi
from app.utils.system import run_command, run_powershell
from app.i18n import tr

log = logging.getLogger(__name__)

BROWSERS = (ProcessMatch("chrome.exe"), ProcessMatch("msedge.exe"), ProcessMatch("brave.exe"),
            ProcessMatch("firefox.exe"), ProcessMatch("opera.exe"), ProcessMatch("vivaldi.exe"))
CHROMIUM_HISTORY = ("History", "History-journal", "Visited Links", "Top Sites", "Top Sites-journal", "Sessions",
                    "Current Session", "Current Tabs", "Last Session", "Last Tabs", "Shortcuts", "Shortcuts-journal")
FINAL_ACTIONS = {"lock": tr("Verrouiller le PC"), "signout": tr("Fermer ma session Windows"), "none": tr("Ne rien faire")}


@dataclass
class LeaveOptions:
    logout_ids: list[str] = field(default_factory=list)     # comptes à déconnecter (ids de logout.build_targets)
    keep_passwords: bool = True
    history: bool = True
    recent: bool = True
    clipboard: bool = True
    recycle_bin: bool = False


@dataclass
class StepReport:
    name: str
    ok: bool
    detail: str = ""


def _chromium_user_data() -> list[Path]:
    local = logout._local()
    return [local / "Google" / "Chrome" / "User Data", local / "Microsoft" / "Edge" / "User Data",
            local / "BraveSoftware" / "Brave-Browser" / "User Data", local / "Vivaldi" / "User Data"]


def clear_browser_history() -> StepReport:
    stuck = logout.close_processes(BROWSERS)
    errors = 0
    profiles = 0
    for user_data in _chromium_user_data():
        for profile in logout._chromium_profiles(user_data):
            profiles += 1
            result = LogoutResult("history")
            logout._remove_all([profile / name for name in CHROMIUM_HISTORY], result, tr("Historique"))
            errors += len(result.errors)
    for profile in logout._firefox_profiles():
        profiles += 1
        places = profile / "places.sqlite"
        if not places.is_file():
            continue
        try:
            con = sqlite3.connect(f"file:{places}?mode=rw", uri=True, timeout=5)
            try:
                con.execute("DELETE FROM moz_historyvisits")
                con.commit()
            finally:
                con.close()
        except sqlite3.Error:
            errors += 1
        result = LogoutResult("history")
        logout._remove_all([profile / "formhistory.sqlite"], result, tr("Historique"))
        errors += len(result.errors)
    if stuck:
        return StepReport(tr("Historique des navigateurs"), False, tr("Navigateur impossible à fermer : {items}.",
                                                                  items=', '.join(stuck)))
    if errors:
        return StepReport(tr("Historique des navigateurs"), False, tr("Une partie de l'historique n'a pas pu être effacée."))
    return StepReport(tr("Historique des navigateurs"), True, tr("{profiles} profil(s) effacé(s), favoris conservés.",
                                                             profiles=profiles))


def clear_recent_files() -> StepReport:
    roaming = logout._roaming()
    target = next(t for t in cleaner.build_targets() if t.id == "recent_files")
    result = cleaner.clean_target(target)
    jump = LogoutResult("recent")
    for folder in (roaming / "Microsoft" / "Windows" / "Recent" / "AutomaticDestinations",
                   roaming / "Microsoft" / "Windows" / "Recent" / "CustomDestinations"):
        logout._clear_dir_contents(folder, jump, tr("Récents"))
    return StepReport(tr("Fichiers récents"), not result.failed and not jump.errors,
                      tr("{deleted} raccourci(s) effacé(s) (Accès rapide, listes de raccourcis).",
                         deleted=result.deleted))


CLIPBOARD_SCRIPT = r"""
Add-Type -AssemblyName System.Windows.Forms
[System.Windows.Forms.Clipboard]::Clear()
try {
  $null = [Windows.ApplicationModel.DataTransfer.Clipboard, Windows.ApplicationModel.DataTransfer, ContentType = WindowsRuntime]
  $ok = [Windows.ApplicationModel.DataTransfer.Clipboard]::ClearHistory()
  Write-Output "HISTORY=$ok"
} catch { Write-Output "HISTORY=False" }
"""


def clear_clipboard() -> StepReport:
    out = run_powershell(CLIPBOARD_SCRIPT, timeout=30)
    if out.ok:
        return StepReport(tr("Presse-papiers"), True, tr("Vidé, historique Windows+V compris."))
    return StepReport(tr("Presse-papiers"), False, tr("Impossible de vider le presse-papiers."))


def empty_recycle_bin() -> StepReport:
    _size, count = winapi.query_recycle_bin()
    if not count:
        return StepReport(tr("Corbeille"), True, tr("Déjà vide."))
    ok = winapi.empty_recycle_bin()
    return StepReport(tr("Corbeille"), ok, tr("{count} élément(s) supprimé(s) définitivement.", count=count) if ok else tr("Non vidée."))


def run_leave(options: LeaveOptions, progress: Callable[[str], None] | None = None) -> list[StepReport]:
    def step(text: str) -> None:
        if progress:
            progress(text)

    reports: list[StepReport] = []
    targets = {t.id: t for t in logout.build_targets()}
    logout_options = LogoutOptions(keep_passwords=options.keep_passwords)
    for target_id in options.logout_ids:
        target = targets.get(target_id)
        if target is None:
            continue
        step(tr("Déconnexion : {name}…", name=target.name))
        result = logout.logout_target(target, logout_options)
        reports.append(StepReport(target.name, result.ok, " ".join(result.errors) or tr("Déconnecté.")))
    for enabled, label, fn in ((options.history, tr("Effacement de l'historique…"), clear_browser_history),
                               (options.recent, tr("Effacement des fichiers récents…"), clear_recent_files),
                               (options.clipboard, tr("Vidage du presse-papiers…"), clear_clipboard),
                               (options.recycle_bin, tr("Vidage de la corbeille…"), empty_recycle_bin)):
        if not enabled:
            continue
        step(label)
        try:
            reports.append(fn())
        except Exception as exc:
            log.exception("Étape « %s » échouée", label)
            reports.append(StepReport(label.rstrip("…"), False, str(exc)))
    return reports


def lock_pc() -> bool:
    return bool(ctypes.windll.user32.LockWorkStation())


def sign_out_windows() -> bool:
    """Ferme la session Windows (les applications encore ouvertes sont fermées par Windows)."""
    return run_command(["shutdown", "/l"], timeout=30).ok


def finish(action: str) -> bool:
    if action == "lock":
        return lock_pc()
    if action == "signout":
        return sign_out_windows()
    return True
