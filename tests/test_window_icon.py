"""Les fenêtres secondaires prennent l'icône de l'application dès leur création (jamais celle de CustomTkinter)."""

import tkinter as tk

import customtkinter as ctk
import pytest

from app.ui.widgets import install_window_icon
from app.utils.paths import resource_path


@pytest.fixture
def root():
    try:
        window = ctk.CTk()
    except tk.TclError:
        pytest.skip("Pas d'affichage disponible")
    window.withdraw()
    yield window
    window.destroy()


def test_toplevel_gets_app_icon_immediately(root, monkeypatch):
    icon = str(resource_path("assets/icon.ico"))
    install_window_icon(icon)
    calls = []
    original = ctk.CTkToplevel.iconbitmap
    monkeypatch.setattr(ctk.CTkToplevel, "iconbitmap",
                        lambda self, bitmap=None, default=None: (calls.append(bitmap), original(self, bitmap, default)))
    top = ctk.CTkToplevel(root)
    assert calls == [icon]                      # posée pendant la création, avant tout affichage
    root.after(400, root.quit)                  # laisse passer le délai de 200 ms de CustomTkinter
    root.mainloop()
    assert calls == [icon]                      # CustomTkinter n'a pas remplacé l'icône
    top.destroy()


def test_install_is_idempotent():
    icon = str(resource_path("assets/icon.ico"))
    install_window_icon(icon)
    first = ctk.CTkToplevel.__init__
    install_window_icon(icon)
    assert ctk.CTkToplevel.__init__ is first
