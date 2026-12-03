"""Outils de maintenance ponctuels (DNS, SFC, DISM, Explorateur…)."""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from typing import Callable

from app.utils.system import CommandResult, is_admin, launch_console, run_command
from app.i18n import tr


def flush_dns() -> CommandResult:
    return run_command(["ipconfig", "/flushdns"], timeout=30)


TASKKILL_NOT_FOUND = 128   # taskkill : aucun processus de ce nom (l'Explorateur a planté)


def restart_explorer() -> CommandResult:
    result = run_command(["taskkill", "/f", "/im", "explorer.exe"], timeout=30)
    time.sleep(1.0)
    subprocess.Popen(["explorer.exe"])
    if result.returncode == TASKKILL_NOT_FOUND:
        # Rien à arrêter : c'est justement le cas où l'Explorateur a planté, et on vient de le relancer.
        return CommandResult(0, result.stdout, "")
    return result


def run_sfc() -> bool:
    return launch_console("sfc /scannow", elevated=True)


def run_dism() -> bool:
    return launch_console("DISM /Online /Cleanup-Image /RestoreHealth", elevated=True)


def run_chkdsk_scan() -> bool:
    return launch_console("chkdsk C: /scan", elevated=True)


def open_disk_cleanup() -> None:
    subprocess.Popen(["cleanmgr.exe"])


def open_storage_settings() -> None:
    subprocess.Popen(["explorer.exe", "ms-settings:storagesense"])


def open_windows_update() -> None:
    subprocess.Popen(["explorer.exe", "ms-settings:windowsupdate"])


def open_device_manager() -> None:
    subprocess.Popen(["mmc.exe", "devmgmt.msc"])


def open_system_protection() -> None:
    subprocess.Popen(["SystemPropertiesProtection.exe"])


def reset_network() -> bool:
    """Réinitialise Winsock et la pile IP (redémarrage nécessaire ensuite).

    `&` et non `&&` : `netsh int ip reset` signale souvent un « Accès refusé » sur une sous-clé, même en
    administrateur ; chaque étape doit s'exécuter quel que soit le résultat de la précédente."""
    return launch_console("netsh winsock reset & netsh int ip reset & ipconfig /flushdns", elevated=True)


@dataclass
class MaintenanceAction:
    id: str
    title: str
    description: str
    run: Callable[[], object]
    admin: bool = False
    background: bool = False   # True : s'exécute en arrière-plan et renvoie un CommandResult
    confirm: str | None = None  # question posée avant de lancer l'action (None : aucune confirmation)


ACTIONS: list[MaintenanceAction] = [
    MaintenanceAction("dns", tr("Vider le cache DNS"),
                      tr("Corrige certains sites qui ne s'ouvrent plus ou des erreurs de connexion."),
                      flush_dns, background=True),
    MaintenanceAction("explorer", tr("Redémarrer l'Explorateur"),
                      tr("Débloque la barre des tâches ou le bureau qui ne répondent plus."),
                      restart_explorer, background=True),
    MaintenanceAction("sfc", tr("Réparer les fichiers système (SFC)"),
                      tr("Analyse et répare les fichiers Windows endommagés (10 à 20 min)."),
                      run_sfc, admin=True),
    MaintenanceAction("dism", tr("Réparer l'image Windows (DISM)"),
                      tr("Répare l'image système si SFC n'y arrive pas (Internet requis)."),
                      run_dism, admin=True),
    MaintenanceAction("chkdsk", tr("Vérifier le disque C:"),
                      tr("Recherche les erreurs du système de fichiers, sans redémarrage."),
                      run_chkdsk_scan, admin=True),
    MaintenanceAction("network_reset", tr("Réinitialiser le réseau"),
                      tr("Winsock + pile IP + DNS. À utiliser si Internet ne fonctionne plus. Redémarrage requis."),
                      reset_network, admin=True,
                      confirm=tr("Cette opération réinitialise la configuration réseau (un redémarrage sera "
                                 "nécessaire). Continuer ?")),
    MaintenanceAction("cleanmgr", tr("Nettoyage de disque Windows"),
                      tr("Outil intégré : anciennes installations de Windows (Windows.old), etc."),
                      open_disk_cleanup),
    MaintenanceAction("storage", tr("Assistant de stockage"),
                      tr("Paramètres Windows de nettoyage automatique."), open_storage_settings),
    MaintenanceAction("wu", tr("Ouvrir Windows Update"),
                      tr("Mises à jour de Windows lui-même."), open_windows_update),
    MaintenanceAction("devmgr", tr("Gestionnaire de périphériques"),
                      tr("Vue détaillée du matériel et des pilotes."), open_device_manager),
    MaintenanceAction("restore", tr("Protection du système"),
                      tr("Gérer les points de restauration."), open_system_protection),
]


def admin_available() -> bool:
    return is_admin()
