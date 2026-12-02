"""Page Réseau : test de la connexion Internet et réseaux Wi-Fi enregistrés."""

from __future__ import annotations

import tkinter as tk

import customtkinter as ctk

from app.core import network
from app.core.network import ConnectionReport, WifiProfile
from app.ui import theme
from app.ui.pages.base import Page
from app.ui.widgets import (LEVEL_COLORS, Card, PageHeader, StatusLine, Table, ask_yes_no, danger_button,
                            neutral_button, primary_button)


class NetworkPage(Page):
    page_id = "network"

    def __init__(self, master, app):
        super().__init__(master, app)
        self.profiles: list[WifiProfile] = []
        self.connected: set[str] = set()
        self.busy = False
        self._loaded = False

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        top.grid_columnconfigure(0, weight=1)
        PageHeader(top, "Réseau et Wi-Fi",
                   "Testez votre connexion Internet et retrouvez les mots de passe des réseaux Wi-Fi enregistrés.") \
            .grid(row=0, column=0, sticky="ew")
        neutral_button(top, "←  Outils", lambda: self.app.show_page("tools"), width=100) \
            .grid(row=0, column=1, sticky="ne", padx=(12, 0))

        # ---- Test de connexion
        test = Card(self)
        test.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        test.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(test, text="Test de la connexion", font=theme.font(15, "bold"), anchor="w") \
            .grid(row=0, column=0, sticky="w", padx=16, pady=(14, 4))
        self.test_btn = primary_button(test, "Tester ma connexion", self._test, width=170)
        self.test_btn.grid(row=0, column=2, rowspan=2, padx=16, pady=12)
        self.metrics = ctk.CTkLabel(test, text="Temps de réponse, débit et accès aux sites, en une dizaine de "
                                              "secondes.", font=theme.font(12), text_color=theme.MUTED, anchor="w")
        self.metrics.grid(row=1, column=0, columnspan=2, sticky="w", padx=16, pady=(0, 6))
        self.verdict = ctk.CTkFrame(test, fg_color="transparent", height=1)
        self.verdict.grid(row=2, column=0, columnspan=3, sticky="ew", padx=16, pady=(0, 10))

        # ---- Wi-Fi
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(bar, text="Réseaux Wi-Fi enregistrés", font=theme.font(15, "bold")).pack(side="left")
        danger_button(bar, "Oublier", self._forget, width=90).pack(side="right")
        self.qr_btn = neutral_button(bar, "QR code", self._qr, width=90)
        self.qr_btn.pack(side="right", padx=(0, 8))
        neutral_button(bar, "Copier le mot de passe", self._copy, width=10).pack(side="right", padx=(0, 8))
        neutral_button(bar, "Afficher le mot de passe", self._show_password, width=10).pack(side="right", padx=(0, 8))

        self.table = Table(self, [
            ("name", "Réseau", 260, "w", True),
            ("security", "Sécurité", 170, "w", False),
            ("password", "Mot de passe", 200, "w", True),
            ("state", "État", 110, "center", False),
        ], selectmode="browse", on_double_click=lambda _iid: self._show_password(), height=8)
        self.table.grid(row=3, column=0, sticky="nsew")

        self.status = StatusLine(self)
        self.status.grid(row=4, column=0, sticky="ew", pady=(10, 0))

    def on_show(self) -> None:
        if not self._loaded:
            self._loaded = True
            self._load_wifi()

    # ------------------------------------------------------------------ Wi-Fi
    def _load_wifi(self) -> None:
        self.status.busy("Lecture des réseaux Wi-Fi enregistrés…")
        self.dispatcher.run(lambda: (network.list_wifi_profiles(), network.connected_ssids()),
                            on_done=self._wifi_loaded, on_error=lambda e: self.status.idle(f"Erreur : {e}"))

    def _wifi_loaded(self, data: tuple[list[WifiProfile], set[str]]) -> None:
        self.profiles, self.connected = data
        self._render()
        if not self.profiles:
            self.status.idle("Aucun réseau Wi-Fi enregistré (ce PC est peut-être relié par câble, ou n'a pas de "
                             "Wi-Fi).")
        elif not any(p.password for p in self.profiles) and not self.is_admin:
            self.status.idle(f"{len(self.profiles)} réseau(x). Les mots de passe ne sont lisibles qu'avec les droits "
                             "administrateur : relancez l'application en administrateur.")
        else:
            self.status.idle(f"{len(self.profiles)} réseau(x) Wi-Fi enregistré(s). Sélectionnez-en un pour voir son "
                             "mot de passe ou le partager.")

    def _render(self, revealed: str | None = None) -> None:
        rows = []
        for i, p in enumerate(self.profiles):
            if p.is_open:
                pwd = "Aucun (réseau ouvert)"
            elif not p.password:
                pwd = "Non lisible"
            else:
                pwd = p.password if p.name == revealed else "••••••••"
            state = "Connecté" if p.ssid in self.connected or p.name in self.connected else ""
            rows.append((str(i), [p.name, network.security_label(p.security), pwd, state], None,
                         ("ok",) if state else ()))
        self.table.set_rows(rows)
        if revealed is not None:
            index = next((i for i, p in enumerate(self.profiles) if p.name == revealed), None)
            if index is not None:
                self.table.tree.selection_set(str(index))

    def _selected(self) -> WifiProfile | None:
        sel = self.table.selected()
        if not sel:
            self.status.set_text("Sélectionnez d'abord un réseau dans la liste.")
            return None
        return self.profiles[int(sel[0])]

    def _show_password(self) -> None:
        profile = self._selected()
        if profile:
            self._render(revealed=profile.name)

    def _copy(self) -> None:
        profile = self._selected()
        if not profile:
            return
        if not profile.password:
            self.status.set_text("Ce réseau n'a pas de mot de passe lisible.")
            return
        self.clipboard_clear()
        self.clipboard_append(profile.password)
        self.status.set_text(f"Mot de passe de « {profile.name} » copié.")

    def _qr(self) -> None:
        profile = self._selected()
        if not profile:
            return
        if not profile.is_open and not profile.password:
            self.status.set_text("Mot de passe non lisible : impossible de créer le QR code.")
            return
        matrix = network.qr_matrix(network.wifi_qr_payload(profile))
        if matrix is None:
            self.status.set_text("Le QR code nécessite le module « qrcode » (pip install qrcode).")
            return
        QrWindow(self, profile, matrix)

    def _forget(self) -> None:
        profile = self._selected()
        if not profile:
            return
        if not ask_yes_no(self, "Oublier ce réseau",
                          f"Oublier le réseau « {profile.name} » ?\n\nLe PC ne s'y connectera plus tout seul et il "
                          "faudra retaper le mot de passe pour s'y reconnecter."):
            return
        if network.forget_wifi(profile.name):
            self.status.set_text(f"Réseau « {profile.name} » oublié.")
            self._load_wifi()
        else:
            self.status.set_text("Impossible d'oublier ce réseau (droits administrateur nécessaires ?).")

    # ------------------------------------------------------------------ test
    def _test(self) -> None:
        if self.busy:
            return
        self.busy = True
        self.test_btn.configure(state="disabled")
        for child in self.verdict.winfo_children():
            child.destroy()
        self.status.busy("Test de la connexion…")
        progress = self.dispatcher.wrap(lambda text: self.status.busy(text))
        self.dispatcher.run(network.test_connection, progress, on_done=self._tested,
                            on_error=lambda e: self.status.idle(f"Erreur : {e}"), on_finally=self._test_idle)

    def _test_idle(self) -> None:
        self.busy = False
        self.test_btn.configure(state="normal")

    def _tested(self, report: ConnectionReport) -> None:
        parts = [f"Internet : {'oui' if report.internet else 'non'}"]
        if report.latency_ms is not None:
            parts.append(f"Temps de réponse : {report.latency_ms:.0f} ms")
        if report.download_mbps is not None:
            parts.append(f"Débit : {report.download_mbps:.0f} Mb/s")
        self.metrics.configure(text="   •   ".join(parts), text_color=theme.NEUTRAL_TEXT, font=theme.font(13, "bold"))
        for level, text in network.connection_verdict(report):
            ctk.CTkLabel(self.verdict, text=("✓  " if level == "ok" else "⚠  ") + text, font=theme.font(12),
                         text_color=LEVEL_COLORS.get(level, theme.MUTED) if level != "ok" else theme.NEUTRAL_TEXT,
                         anchor="w", justify="left", wraplength=760).pack(anchor="w", pady=1)
        self.status.idle("Test terminé.")


class QrWindow(ctk.CTkToplevel):
    """Fenêtre affichant le QR code à scanner avec l'appareil photo d'un téléphone."""

    MODULE = 8

    def __init__(self, parent, profile: WifiProfile, matrix: list[list[bool]]):
        super().__init__(parent)
        self.title(f"Partager « {profile.name} »")
        self.configure(fg_color=theme.WINDOW_BG)
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        size = len(matrix) * self.MODULE
        canvas = tk.Canvas(self, width=size, height=size, bg="#ffffff", highlightthickness=0)
        canvas.pack(padx=24, pady=(24, 10))
        for y, row in enumerate(matrix):
            for x, dark in enumerate(row):
                if dark:
                    canvas.create_rectangle(x * self.MODULE, y * self.MODULE, (x + 1) * self.MODULE,
                                            (y + 1) * self.MODULE, fill="#000000", outline="")
        ctk.CTkLabel(self, text=f"Scannez ce code avec l'appareil photo d'un téléphone\npour rejoindre "
                                f"« {profile.ssid} » sans taper le mot de passe.", font=theme.font(12),
                     justify="center").pack(padx=24)
        neutral_button(self, "Fermer", self.destroy, width=120).pack(pady=(10, 20))
        self.after(150, self._grab)

    def _grab(self) -> None:
        try:
            self.grab_set()
            self.focus_force()
        except tk.TclError:
            pass
