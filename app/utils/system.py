"""Fonctions système : droits admin, exécution de commandes, ouverture de fichiers."""

from __future__ import annotations

import base64
import ctypes
import logging
import os
import subprocess
import sys
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from app.i18n import tr

log = logging.getLogger(__name__)

# Empêche l'ouverture d'une fenêtre console noire pour les commandes lancées en arrière-plan.
CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_CONSOLE = 0x00000010


@dataclass
class CommandResult:
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def output(self) -> str:
        return (self.stdout + ("\n" + self.stderr if self.stderr else "")).strip()


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch() -> bool:
    """Relance l'application (mêmes droits, mêmes options). Renvoie True si la relance a démarré."""
    if getattr(sys, "frozen", False):
        command = [sys.executable, *sys.argv[1:]]
    else:
        command = [sys.executable, os.path.abspath(sys.argv[0]), *sys.argv[1:]]
    try:
        subprocess.Popen(command, cwd=os.getcwd(), close_fds=True)
    except OSError:
        log.exception("Relance impossible")
        return False
    return True


def relaunch_as_admin() -> bool:
    """Relance l'application avec élévation UAC. Renvoie True si la relance a démarré."""
    if getattr(sys, "frozen", False):
        exe = sys.executable
        params = subprocess.list2cmdline(sys.argv[1:])
    else:
        exe = sys.executable
        params = subprocess.list2cmdline([os.path.abspath(sys.argv[0]), *sys.argv[1:]])
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, os.getcwd(), 1)
    return rc > 32


def decode_output(data: bytes | None) -> str:
    """Décode la sortie d'un outil console (UTF-8, sinon page de code OEM type cp850)."""
    if not data:
        return ""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return data.decode("oem")
        except (UnicodeDecodeError, LookupError):
            return data.decode("mbcs", errors="replace")


ERROR_CANT_ACCESS_FILE = 1920


def launch_error_message(exc: OSError) -> str:
    """Message d'échec de lancement d'un programme (jamais d'exception : la tâche se termine proprement)."""
    log.warning("Lancement impossible : %s", exc)
    if getattr(exc, "winerror", None) == ERROR_CANT_ACCESS_FILE:
        # Typiquement winget (alias d'application du Microsoft Store) pendant que « Programme d'installation
        # d'application » se met lui-même à jour.
        return (tr("Le programme est momentanément inaccessible (il est peut-être en cours de mise à jour par "
                   "Windows). Réessayez dans quelques minutes. ({strerror})", strerror=exc.strerror))
    return tr("Impossible de lancer le programme : {value}", value=exc.strerror or exc)


def run_command(args: list[str] | str, timeout: float | None = None) -> CommandResult:
    """Lance une commande sans fenêtre et récupère sa sortie."""
    log.debug("run_command: %s", args)
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        return CommandResult(-1, "", tr("Programme introuvable : {exc}", exc=exc))
    except subprocess.TimeoutExpired:
        return CommandResult(-2, "", tr("Délai d'attente dépassé."))
    except OSError as exc:
        return CommandResult(-1, "", launch_error_message(exc))
    return CommandResult(proc.returncode, decode_output(proc.stdout), decode_output(proc.stderr))


RC_TIMEOUT = -2      # délai d'attente dépassé
RC_CANCELLED = -3    # interrompu par l'utilisateur


def kill_process_tree(pid: int) -> None:
    """Termine un processus et tous ceux qu'il a lancés (installateur, msiexec…)."""
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=30,
                       creationflags=CREATE_NO_WINDOW, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        log.warning("Impossible de terminer le processus %s", pid, exc_info=True)


def run_cancellable(args: list[str], timeout: float | None = None, cancel=None,
                    poll: float = 0.3, on_tick=None, tick: float = 1.0) -> CommandResult:
    """Comme `run_command`, mais interruptible à tout moment via l'évènement `cancel`.

    La sortie passe par des fichiers temporaires et non par des tubes : un programme lancé par la commande
    (ex. l'installateur d'un logiciel) qui resterait ouvert ne peut donc pas bloquer la lecture. En cas
    d'annulation ou de délai dépassé, toute l'arborescence de processus est terminée.

    `on_tick(pid, sortie)` est appelé environ toutes les `tick` secondes pendant l'exécution, avec la sortie
    standard reçue jusque-là (suivi en direct). Une erreur dans `on_tick` n'interrompt jamais la commande.
    """
    import tempfile
    import time

    log.debug("run_cancellable: %s", args)
    deadline = time.monotonic() + timeout if timeout else None
    # Fichier nommé : relu par un second descripteur pendant que la commande écrit, sans déplacer sa
    # position d'écriture (un descripteur hérité partage sa position avec le processus enfant).
    fd, out_path = tempfile.mkstemp(prefix="npone29_", suffix=".out")
    try:
        with os.fdopen(fd, "wb") as out, open(out_path, "rb") as reader, tempfile.TemporaryFile() as err:
            try:
                proc = subprocess.Popen(args, stdout=out, stderr=err, stdin=subprocess.DEVNULL,
                                        creationflags=CREATE_NO_WINDOW)
            except FileNotFoundError as exc:
                return CommandResult(-1, "", tr("Programme introuvable : {exc}", exc=exc))
            except OSError as exc:
                return CommandResult(-1, "", launch_error_message(exc))
            received = bytearray()
            next_tick = time.monotonic() + tick
            stopped = None
            while True:
                try:
                    proc.wait(timeout=poll)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if cancel is not None and cancel.is_set():
                    stopped = (RC_CANCELLED, tr("Interrompu par l'utilisateur."))
                elif deadline is not None and time.monotonic() > deadline:
                    stopped = (RC_TIMEOUT, tr("Délai d'attente dépassé."))
                if stopped:
                    kill_process_tree(proc.pid)
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    break
                if on_tick is not None and time.monotonic() >= next_tick:
                    next_tick = time.monotonic() + tick
                    received += reader.read()
                    try:
                        on_tick(proc.pid, decode_output(bytes(received)))
                    except Exception:
                        log.warning("Suivi en direct impossible", exc_info=True)
            received += reader.read()
            err.seek(0)
            stdout, stderr = decode_output(bytes(received)), decode_output(err.read())
    finally:
        try:
            os.remove(out_path)
        except OSError:      # encore ouvert par un programme resté en arrière-plan : supprimé plus tard
            log.debug("Fichier temporaire conservé : %s", out_path)
    if stopped:
        return CommandResult(stopped[0], stdout, (stderr + "\n" + stopped[1]).strip())
    return CommandResult(proc.returncode, stdout, stderr)


def run_powershell(script: str, timeout: float | None = None) -> CommandResult:
    """Exécute un script PowerShell (Windows PowerShell 5.1) sans fenêtre, sortie UTF-8."""
    full = "[Console]::OutputEncoding = [Text.Encoding]::UTF8\n$ProgressPreference = 'SilentlyContinue'\n" + script
    encoded = base64.b64encode(full.encode("utf-16-le")).decode("ascii")
    return run_command(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
        timeout=timeout,
    )


def launch_console(command: str, elevated: bool = False) -> bool:
    """Ouvre une console visible qui exécute `command` (ex. sfc /scannow)."""
    verb = "runas" if elevated and not is_admin() else "open"
    rc = ctypes.windll.shell32.ShellExecuteW(None, verb, "cmd.exe", f"/k {command}", None, 1)
    return rc > 32


def open_path(path: str | Path) -> None:
    os.startfile(str(path))  # noqa: S606 - ouverture volontaire par l'utilisateur


def reveal_in_explorer(path: str | Path) -> None:
    """Ouvre l'Explorateur avec le fichier sélectionné."""
    p = Path(path)
    if p.exists() and p.is_file():
        subprocess.Popen(f'explorer.exe /select,"{p}"')
    elif p.exists():
        subprocess.Popen(["explorer.exe", str(p)])
    elif p.parent.exists():
        subprocess.Popen(["explorer.exe", str(p.parent)])


def open_url(url: str) -> None:
    webbrowser.open(url)
