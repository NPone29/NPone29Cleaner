"""Détecteur de blocage de l'interface.

Si le fil de l'interface ne traite plus les évènements pendant quelques secondes (Windows affiche alors
« ne répond plus »), un fil de surveillance écrit dans le journal ce qu'il était en train de faire (pile d'appels),
puis la durée totale du blocage. Les blocages occasionnels (disque en veille, antivirus, réseau…) sont rarement
reproductibles : le journal permet d'en trouver la cause.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
import traceback

log = logging.getLogger(__name__)

# Fenêtres modales natives de Windows (Oui/Non, choix d'un dossier…) : l'interface y attend l'utilisateur, ce
# n'est pas un blocage.
_DIALOG_FILES = ("commondialog.py", "messagebox.py", "filedialog.py", "simpledialog.py")


def _main_stack() -> list[traceback.FrameSummary]:
    frame = sys._current_frames().get(threading.main_thread().ident)
    return traceback.extract_stack(frame) if frame is not None else []


def _in_dialog(stack: list[traceback.FrameSummary]) -> bool:
    return any(entry.filename.replace("\\", "/").rsplit("/", 1)[-1] in _DIALOG_FILES for entry in stack)


class FreezeWatchdog:
    BEAT_MS = 250

    def __init__(self, root, threshold: float = 2.0, repeat: float = 10.0, check: float = 0.25,
                 stack_source=_main_stack) -> None:
        self.root = root
        self.threshold = threshold      # secondes sans réponse avant d'écrire dans le journal
        self.repeat = repeat            # nouvelle pile si le blocage dure (ce qui bloque a pu changer)
        self.check = check
        self._stack_source = stack_source
        self._last_beat = time.monotonic()
        self._stop = threading.Event()
        self._beat()
        threading.Thread(target=self._watch, name="freeze-watchdog", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _beat(self) -> None:
        self._last_beat = time.monotonic()
        if self._stop.is_set():
            return
        try:
            self.root.after(self.BEAT_MS, self._beat)
        except Exception:       # fenêtre détruite
            self._stop.set()

    def _watch(self) -> None:
        frozen_since: float | None = None
        next_report = 0.0
        reports = 0
        previous = time.monotonic()
        while not self._stop.wait(self.check):
            now = time.monotonic()
            if now - previous > self.check + 5:
                # Ce fil-ci a lui-même été suspendu (mise en veille du PC) : ce n'est pas un blocage.
                self._last_beat = now
                frozen_since = None
            previous = now
            silent = now - self._last_beat
            if silent < self.threshold:
                if frozen_since is not None and reports:
                    log.warning("Interface de nouveau réactive après %.1f s de blocage", now - frozen_since)
                frozen_since = None
                continue
            if frozen_since is None:
                frozen_since, next_report, reports = self._last_beat, now, 0
            if now < next_report or reports >= 3:
                continue
            stack = self._stack_source()
            if _in_dialog(stack):
                next_report = now + self.threshold
                continue
            reports += 1
            next_report = now + self.repeat
            log.warning("Interface bloquée depuis %.1f s. Fil de l'interface :\n%s", now - frozen_since,
                        "".join(traceback.format_list(stack[-25:])).rstrip())
