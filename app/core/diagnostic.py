"""Diagnostic « Pourquoi mon PC est lent ? » : une série de vérifications rapides, chacune avec sa solution.

Rien n'est modifié pendant le diagnostic : il ne fait que lire l'état du PC.
"""

from __future__ import annotations

import logging
import re
import time
import winreg
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta

import psutil

from app.utils.system import run_command
from app.i18n import tr

log = logging.getLogger(__name__)

POWER_SAVER = "a1841308-3541-4fab-bc81-f71556f20b4a"
BALANCED = "381b4222-f694-41f0-9685-ff5bb260df2e"

# Processus système à ne pas montrer comme « coupables » (ils ne font qu'indiquer l'inactivité).
IGNORED = {"system idle process", "idle", "system", "registry", "memory compression", "secure system"}


@dataclass
class Finding:
    id: str
    level: str               # ok | info | warn
    title: str
    detail: str
    action: tuple[str, str] | None = None     # (libellé du bouton, clé d'action pour l'interface)


@dataclass
class ProcessUsage:
    name: str
    cpu: float = 0.0       # % du processeur entier
    memory: int = 0        # octets
    count: int = 0         # nombre de processus regroupés


FRIENDLY_NAMES = {
    "chrome": "Google Chrome", "msedge": "Microsoft Edge", "firefox": "Firefox", "brave": "Brave",
    "msedgewebview2": tr("Edge WebView (Teams, Widgets…)"), "code": "VS Code", "ms-teams": "Teams", "teams": "Teams",
    "discord": "Discord", "steam": "Steam", "steamwebhelper": "Steam", "spotify": "Spotify",
    "msmpeng": tr("Antivirus Microsoft Defender"), "searchhost": tr("Recherche Windows"), "explorer": tr("Explorateur Windows"),
    "onedrive": "OneDrive", "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "outlook": "Outlook",
    "olk": "Outlook", "claude": "Claude", "python": "Python", "dwm": tr("Affichage Windows (dwm)"),
    "svchost": tr("Services Windows"),
}


def _pretty(name: str) -> str:
    base = name[:-4] if name.lower().endswith(".exe") else name
    return FRIENDLY_NAMES.get(base.lower(), base)


def group_processes(samples: list[tuple[str, float, int]]) -> list[ProcessUsage]:
    """Regroupe par nom (Chrome lance des dizaines de processus) : (nom, cpu %, mémoire) → totaux."""
    groups: dict[str, ProcessUsage] = {}
    for name, cpu, memory in samples:
        if not name or name.lower() in IGNORED:
            continue
        pretty = _pretty(name)
        usage = groups.setdefault(pretty.lower(), ProcessUsage(pretty))
        usage.cpu += cpu
        usage.memory += memory
        usage.count += 1
    return list(groups.values())


def sample_processes(duration: float = 1.5) -> list[ProcessUsage]:
    procs = list(psutil.process_iter(["name"]))
    for proc in procs:
        try:
            proc.cpu_percent(None)
        except psutil.Error:
            pass
    time.sleep(duration)
    cores = psutil.cpu_count() or 1
    samples = []
    for proc in procs:
        try:
            with proc.oneshot():
                samples.append((proc.info.get("name") or "", proc.cpu_percent(None) / cores,
                                proc.memory_info().rss))
        except psutil.Error:
            continue
    return group_processes(samples)


def _top(processes: list[ProcessUsage], key, count: int = 3) -> list[ProcessUsage]:
    return sorted(processes, key=key, reverse=True)[:count]


def _names(processes: list[ProcessUsage], fmt) -> str:
    return ", ".join(f"{p.name} ({fmt(p)})" for p in processes)


# --------------------------------------------------------------------------- vérifications (fonctions pures)

def check_cpu(total: float, processes: list[ProcessUsage]) -> Finding:
    top = [p for p in _top(processes, lambda p: p.cpu) if p.cpu >= 1]
    who = tr(" Les plus gourmands : {names}.", names=_names(top, lambda p: f'{p.cpu:.0f} %')) if top else ""
    if total >= 80:
        return Finding("cpu", "warn", tr("Processeur très occupé ({total:.0f} %)", total=total),
                       tr("Un ou plusieurs programmes utilisent presque tout le processeur.") + who +
                       tr(" Fermez ceux dont vous n'avez pas besoin."), (tr("Gestionnaire des tâches"), "taskmgr"))
    if total >= 50:
        return Finding("cpu", "info", tr("Processeur assez occupé ({total:.0f} %)", total=total), tr("Rien d'anormal si vous "
                       "travaillez ou jouez en ce moment.") + who, (tr("Gestionnaire des tâches"), "taskmgr"))
    return Finding("cpu", "ok", tr("Processeur disponible ({total:.0f} %)", total=total), tr("Le processeur n'est pas surchargé."))


def check_memory(percent: float, total: int, processes: list[ProcessUsage]) -> Finding:
    from app.utils.fmt import human_size

    top = _top(processes, lambda p: p.memory)
    who = tr(" Les plus gourmands : {names}.", names=_names(top, lambda p: human_size(p.memory))) if top else ""
    if percent >= 85:
        return Finding("ram", "warn", tr("Mémoire presque pleine ({percent:.0f} %)", percent=percent),
                       tr("Quand la mémoire est pleine, Windows utilise le disque à la place, ce qui ralentit tout.") +
                       who + tr(" Fermez des onglets ou des programmes.") +
                       (tr(" Avec moins de 8 Go, ajouter de la mémoire aiderait beaucoup.") if total < 7.5 * 1024 ** 3
                        else ""), (tr("Gestionnaire des tâches"), "taskmgr"))
    if percent >= 70:
        return Finding("ram", "info", tr("Mémoire bien utilisée ({percent:.0f} %)", percent=percent), tr("Encore de la marge.") + who)
    return Finding("ram", "ok", tr("Mémoire suffisante ({percent:.0f} % utilisés)", percent=percent), tr("Pas de manque de mémoire."))


def check_disk_space(free: int, total: int) -> Finding:
    from app.utils.fmt import human_size

    ratio = free / total if total else 1
    text = tr("{size} libres sur {size2}", size=human_size(free), size2=human_size(total))
    if ratio < 0.10:
        return Finding("space", "warn", tr("Disque C: presque plein"), tr("{text}. Sous 10 %, Windows ralentit et les "
                                                                      "mises à jour peuvent échouer.",
                                                                      text=text), (tr("Nettoyer"), "page:cleaner"))
    if ratio < 0.20:
        return Finding("space", "info", tr("Espace disque un peu juste"), tr("{text}. Un nettoyage peut faire du bien.",
                                                                         text=text),
                       (tr("Nettoyer"), "page:cleaner"))
    return Finding("space", "ok", tr("Espace disque suffisant"), text + ".")


def check_startup(enabled: int) -> Finding:
    if enabled >= 10:
        return Finding("startup", "warn", tr("{enabled} programmes au démarrage", enabled=enabled),
                       tr("C'est beaucoup : ils ralentissent l'allumage du PC et restent ouverts en arrière-plan. "
                       "Désactivez ceux qui ne servent pas tout le temps."), (tr("Gérer le démarrage"), "page:startup"))
    if enabled >= 6:
        return Finding("startup", "info", tr("{enabled} programmes au démarrage", enabled=enabled),
                       tr("Vous pourriez en désactiver quelques-uns."), (tr("Gérer le démarrage"), "page:startup"))
    return Finding("startup", "ok", tr("{enabled} programme(s) au démarrage", enabled=enabled), tr("Raisonnable."))


def check_power_plan(guid: str | None) -> Finding:
    if guid and guid.lower() == POWER_SAVER:
        return Finding("power", "warn", tr("Mode « Économie d'énergie » activé"),
                       tr("Ce mode bride volontairement le processeur. Le mode « Équilibré » est plus rapide et reste "
                       "économe."), (tr("Passer en mode Équilibré"), "power_balanced"))
    return Finding("power", "ok", tr("Mode d'alimentation normal"), tr("Le processeur n'est pas bridé."))


def check_uptime(uptime: timedelta) -> Finding:
    days = uptime.days
    if days >= 7:
        return Finding("uptime", "warn", tr("PC allumé depuis {days} jours", days=days),
                       tr("Un redémarrage libère la mémoire et termine les mises à jour. Attention : « Arrêter » ne "
                       "suffit pas toujours (démarrage rapide), choisissez « Redémarrer »."))
    if days >= 3:
        return Finding("uptime", "info", tr("PC allumé depuis {days} jours", days=days), tr("Pensez à redémarrer de temps en temps."))
    return Finding("uptime", "ok", tr("Redémarré récemment"), tr("Rien à faire."))


def check_disks(disks: list[tuple[str, str, int | None, int | None]]) -> Finding:
    """disks : (nom, type, santé Windows 0/1/2, usure % ou None)."""
    bad = [name for name, _m, health, wear in disks if (health not in (None, 0)) or (wear is not None and wear >= 90)]
    if bad:
        return Finding("disk_health", "warn", tr("Un disque montre des signes de faiblesse"),
                       tr("{items} : sauvegardez vos fichiers importants dès que possible.", items=', '.join(bad)),
                       (tr("Voir Mon PC"), "page:hardware"))
    hdd = [name for name, media, _h, _w in disks if "HDD" in media]
    if hdd and len(hdd) == len(disks):
        return Finding("disk_health", "info", tr("Windows est sur un disque dur mécanique"),
                       tr("Remplacer ce disque par un SSD rendrait le PC beaucoup plus rapide (démarrage, programmes)."),
                       (tr("Voir Mon PC"), "page:hardware"))
    return Finding("disk_health", "ok", tr("Disques en bonne santé"), tr("Aucun problème signalé."))


def check_pending_reboot(pending: bool) -> Finding:
    if pending:
        return Finding("reboot", "info", tr("Redémarrage en attente"),
                       tr("Des mises à jour attendent un redémarrage pour se terminer."))
    return Finding("reboot", "ok", tr("Aucun redémarrage en attente"), tr("Rien à faire."))


# --------------------------------------------------------------------------- lecture de l'état du PC

def active_power_scheme() -> str | None:
    out = run_command(["powercfg", "/getactivescheme"], timeout=15)
    match = re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", out.stdout, re.IGNORECASE)
    return match.group(0) if match else None


def set_balanced_power() -> bool:
    return run_command(["powercfg", "/setactive", BALANCED], timeout=15).ok


def reboot_pending() -> bool:
    keys = [r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired",
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending"]
    for path in keys:
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path))
            return True
        except OSError:
            continue
    return False


def _disk_states() -> list[tuple[str, str, int | None, int | None]]:
    from app.core import hardware, health

    try:
        import win32com.client  # type: ignore
        from app.core.drivers import _with_com

        def query():
            locator = win32com.client.Dispatch("WbemScripting.SWbemLocator")
            storage = locator.ConnectServer(".", r"root\Microsoft\Windows\Storage")
            return [(str(r.DeviceId), str(r.FriendlyName or tr("Disque")), int(r.MediaType or 0),
                     int(r.HealthStatus) if r.HealthStatus is not None else None, int(r.BusType or 0))
                    for r in storage.ExecQuery("SELECT DeviceId, FriendlyName, MediaType, HealthStatus, BusType "
                                               "FROM MSFT_PhysicalDisk")]
        rows = _with_com(query)
    except Exception:
        log.debug("État des disques indisponible", exc_info=True)
        return []
    reliability = health.disk_reliability()
    disks = []
    for device, name, media, state, bus in rows:
        if bus == 15:          # disque virtuel
            continue
        rel = reliability.get(device)
        media_name = hardware.MEDIA_TYPES.get(media, "Disque")
        disks.append((name, media_name, state, rel.wear if rel and "SSD" in media_name else None))
    return disks


def _enabled_startup() -> int:
    from app.core.startup import list_startup_entries

    try:
        return sum(1 for e in list_startup_entries() if e.enabled)
    except Exception:
        log.debug("Programmes au démarrage illisibles", exc_info=True)
        return 0


def run_diagnostic(progress=None) -> list[Finding]:
    """Lance toutes les vérifications (5 à 10 secondes). Les problèmes d'abord, puis le reste."""
    from datetime import datetime

    def step(text: str) -> None:
        if progress:
            progress(text)

    step(tr("Mesure de l'activité des programmes…"))
    psutil.cpu_percent(None)
    processes = sample_processes()
    cpu_total = psutil.cpu_percent(None)
    memory = psutil.virtual_memory()
    findings = [check_cpu(cpu_total, processes), check_memory(memory.percent, memory.total, processes)]

    step(tr("Vérification de l'espace disque…"))
    try:
        usage = psutil.disk_usage("C:\\")
        findings.append(check_disk_space(usage.free, usage.total))
    except OSError:
        pass

    step(tr("Vérification des programmes au démarrage…"))
    findings.append(check_startup(_enabled_startup()))
    step(tr("Vérification du mode d'alimentation…"))
    findings.append(check_power_plan(active_power_scheme()))
    findings.append(check_uptime(datetime.now() - datetime.fromtimestamp(psutil.boot_time())))
    findings.append(check_pending_reboot(reboot_pending()))
    step(tr("Vérification de la santé des disques…"))
    findings.append(check_disks(_disk_states()))

    order = {"warn": 0, "info": 1, "ok": 2}
    return sorted(findings, key=lambda f: order.get(f.level, 3))
