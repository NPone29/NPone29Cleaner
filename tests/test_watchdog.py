"""Détecteur de blocage de l'interface : écrit la pile du fil bloqué dans le journal, sauf dans un dialogue."""

import logging
import time
import traceback

from app.ui import watchdog
from app.ui.watchdog import FreezeWatchdog


class FrozenRoot:
    """Fenêtre dont la boucle d'évènements ne tourne pas : `after` n'exécute jamais rien."""

    def after(self, _ms, _fn):
        return "after#1"


def _stack(filename: str):
    return lambda: [traceback.FrameSummary(filename, 12, "work")]


def test_freeze_is_logged(caplog):
    caplog.set_level(logging.WARNING, logger=watchdog.__name__)
    dog = FreezeWatchdog(FrozenRoot(), threshold=0.2, check=0.05, stack_source=_stack("backup.py"))
    time.sleep(0.6)
    dog.stop()
    assert any("Interface bloquée" in r.message and "backup.py" in r.message for r in caplog.records)


def test_native_dialog_is_not_a_freeze(caplog):
    caplog.set_level(logging.WARNING, logger=watchdog.__name__)
    dog = FreezeWatchdog(FrozenRoot(), threshold=0.2, check=0.05,
                         stack_source=_stack("C:/Python/Lib/tkinter/commondialog.py"))
    time.sleep(0.6)
    dog.stop()
    assert not caplog.records


def test_recovery_is_logged(caplog):
    caplog.set_level(logging.WARNING, logger=watchdog.__name__)

    class Root:
        def __init__(self):
            self.pending = []

        def after(self, _ms, fn):
            self.pending.append(fn)

    root = Root()
    dog = FreezeWatchdog(root, threshold=0.2, check=0.05, stack_source=_stack("app.py"))
    time.sleep(0.5)                     # bloquée
    for _ in range(10):                 # la boucle d'évènements repart
        fns, root.pending = root.pending, []
        for fn in fns:
            fn()
        time.sleep(0.05)
    dog.stop()
    messages = [r.message for r in caplog.records]
    assert any("bloquée" in m for m in messages)
    assert any("de nouveau réactive" in m for m in messages)
