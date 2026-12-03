"""Page Réseau : test de débit Internet (comme speedtest.net) et réseaux Wi-Fi enregistrés."""

from __future__ import annotations

import threading
import tkinter as tk
from datetime import datetime

import customtkinter as ctk

from app.core import network, speedtest
from app.core.network import WifiProfile
from app.core.speedtest import SpeedResult, format_speed
from app.ui import theme
from app.ui.pages.base import Page
from app.ui.speedgauge import PHASE_COLORS, SpeedGauge
from app.ui.widgets import (LEVEL_COLORS, Card, PageHeader, StatusLine, Table, ask_yes_no, danger_button,
                            neutral_button, primary_button)
from app.i18n import tr

# (clé, titre, unité, couleur)
TILES = [
    ("ping", tr("Ping"), "ms", PHASE_COLORS["ping"]),
    ("jitter", tr("Gigue"), "ms", PHASE_COLORS["ping"]),
    ("download", tr("↓  Téléchargement"), "Mb/s", PHASE_COLORS["download"]),
    ("upload", tr("↑  Envoi"), "Mb/s", PHASE_COLORS["upload"]),
]
TILE_COLORS = {key: color for key, _title, _unit, color in TILES}
PHASE_LABELS = {"ping": tr("Mesure du ping…"), "download": tr("Téléchargement"), "upload": tr("Envoi")}


class NetworkPage(Page):
    page_id = "network"

    def __init__(self, master, app):
        super().__init__(master, app)
        self.profiles: list[WifiProfile] = []
        self.connected: set[str] = set()
        self.busy = False
        self._loaded = False
        self._cancel = threading.Event()
        self._phase = ""

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        top.grid_columnconfigure(0, weight=1)
        PageHeader(top, tr("Réseau et Wi-Fi"),
                   tr("Testez votre connexion Internet et retrouvez les mots de passe des réseaux Wi-Fi enregistrés.")) \
            .grid(row=0, column=0, sticky="ew")
        neutral_button(top, tr("←  Outils"), lambda: self.app.show_page("tools"), width=100) \
            .grid(row=0, column=1, sticky="ne", padx=(12, 0))

        # ---- Test de débit
        test = Card(self)
        test.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        test.grid_columnconfigure(1, weight=1)
        self.gauge = SpeedGauge(test)
        self.gauge.grid(row=0, column=0, rowspan=2, padx=(12, 4), pady=10)
        self._build_results(test)

        # ---- Wi-Fi
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(bar, text=tr("Réseaux Wi-Fi enregistrés"), font=theme.font(15, "bold")).pack(side="left")
        danger_button(bar, tr("Oublier"), self._forget, width=90).pack(side="right")
        self.qr_btn = neutral_button(bar, tr("QR code"), self._qr, width=90)
        self.qr_btn.pack(side="right", padx=(0, 8))
        neutral_button(bar, tr("Copier le mot de passe"), self._copy, width=10).pack(side="right", padx=(0, 8))
        neutral_button(bar, tr("Afficher le mot de passe"), self._show_password, width=10).pack(side="right", padx=(0, 8))

        self.table = Table(self, [
            ("name", tr("Réseau"), 260, "w", True),
            ("security", tr("Sécurité"), 170, "w", False),
            ("password", tr("Mot de passe"), 200, "w", True),
            ("state", tr("État"), 110, "center", False),
        ], selectmode="browse", on_double_click=lambda _iid: self._show_password(), height=6)
        self.table.grid(row=3, column=0, sticky="nsew")

        self.status = StatusLine(self)
        self.status.grid(row=4, column=0, sticky="ew", pady=(10, 0))

    def on_show(self) -> None:
        if not self._loaded:
            self._loaded = True
            self._load_wifi()

    # ------------------------------------------------------------------ Wi-Fi
    def _load_wifi(self) -> None:
        self.status.busy(tr("Lecture des réseaux Wi-Fi enregistrés…"))
        self.dispatcher.run(lambda: (network.list_wifi_profiles(), network.connected_ssids()),
                            on_done=self._wifi_loaded, on_error=lambda e: self.status.idle(tr("Erreur : {e}", e=e)))

    def _wifi_loaded(self, data: tuple[list[WifiProfile], set[str]]) -> None:
        self.profiles, self.connected = data
        self._render()
        if not self.profiles:
            self.status.idle(tr("Aucun réseau Wi-Fi enregistré (ce PC est peut-être relié par câble, ou n'a pas de "
                             "Wi-Fi)."))
        elif not any(p.password for p in self.profiles) and not self.is_admin:
            self.status.idle(tr("{count} réseau(x). Les mots de passe ne sont lisibles qu'avec les droits "
                                "administrateur : relancez l'application en administrateur.",
                                count=len(self.profiles)))
        else:
            self.status.idle(tr("{count} réseau(x) Wi-Fi enregistré(s). Sélectionnez-en un pour voir son mot de "
                                "passe ou le partager.", count=len(self.profiles)))

    def _render(self, revealed: str | None = None) -> None:
        rows = []
        for i, p in enumerate(self.profiles):
            if p.is_open:
                pwd = tr("Aucun (réseau ouvert)")
            elif not p.password:
                pwd = tr("Non lisible")
            else:
                pwd = p.password if p.name == revealed else "••••••••"
            state = tr("Connecté") if p.ssid in self.connected or p.name in self.connected else ""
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
            self.status.set_text(tr("Sélectionnez d'abord un réseau dans la liste."))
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
            self.status.set_text(tr("Ce réseau n'a pas de mot de passe lisible."))
            return
        self.clipboard_clear()
        self.clipboard_append(profile.password)
        self.status.set_text(tr("Mot de passe de « {name} » copié.", name=profile.name))

    def _qr(self) -> None:
        profile = self._selected()
        if not profile:
            return
        if not profile.is_open and not profile.password:
            self.status.set_text(tr("Mot de passe non lisible : impossible de créer le QR code."))
            return
        matrix = network.qr_matrix(network.wifi_qr_payload(profile))
        if matrix is None:
            self.status.set_text(tr("Le QR code nécessite le module « qrcode » (pip install qrcode)."))
            return
        QrWindow(self, profile, matrix)

    def _forget(self) -> None:
        profile = self._selected()
        if not profile:
            return
        if not ask_yes_no(self, tr("Oublier ce réseau"),
                          tr("Oublier le réseau « {name} » ?\n\nLe PC ne s'y connectera plus tout seul et il "
                             "faudra retaper le mot de passe pour s'y reconnecter.",
                             name=profile.name)):
            return
        if network.forget_wifi(profile.name):
            self.status.set_text(tr("Réseau « {name} » oublié.", name=profile.name))
            self._load_wifi()
        else:
            self.status.set_text(tr("Impossible d'oublier ce réseau (droits administrateur nécessaires ?)."))

    # ------------------------------------------------------------------ test de débit
    def _build_results(self, card) -> None:
        side = ctk.CTkFrame(card, fg_color="transparent")
        side.grid(row=0, column=1, sticky="nsew", padx=(8, 16), pady=(14, 4))
        side.grid_columnconfigure(0, weight=1)
        head = ctk.CTkFrame(side, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text=tr("Test de débit"), font=theme.font(16, "bold"), anchor="w").pack(side="left")
        self.server_label = ctk.CTkLabel(head, text=tr("Serveur : le plus proche (Cloudflare)"), font=theme.font(12),
                                         text_color=theme.MUTED, anchor="e")
        self.server_label.pack(side="right")

        tiles = ctk.CTkFrame(side, fg_color="transparent")
        tiles.grid(row=1, column=0, sticky="ew", pady=(10, 8))
        tiles.grid_columnconfigure(tuple(range(len(TILES))), weight=1, uniform="tile")
        self.tile_values: dict[str, ctk.CTkLabel] = {}
        self.tile_frames: dict[str, ctk.CTkFrame] = {}
        for col, (key, title, unit, color) in enumerate(TILES):
            tile = ctk.CTkFrame(tiles, fg_color="transparent", corner_radius=10, border_width=2,
                                border_color=theme.CARD_BORDER)
            tile.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 4, 0))
            ctk.CTkLabel(tile, text=title, font=theme.font(12, "bold"), text_color=color, anchor="w") \
                .pack(anchor="w", padx=12, pady=(8, 0))
            line = ctk.CTkFrame(tile, fg_color="transparent")
            line.pack(anchor="w", padx=12, pady=(0, 8))
            value = ctk.CTkLabel(line, text="—", font=theme.font(24, "bold"), anchor="w")
            value.pack(side="left")
            ctk.CTkLabel(line, text=unit, font=theme.font(11), text_color=theme.MUTED).pack(side="left", padx=(5, 0),
                                                                                           pady=(8, 0))
            self.tile_values[key], self.tile_frames[key] = value, tile

        actions = ctk.CTkFrame(side, fg_color="transparent")
        actions.grid(row=2, column=0, sticky="ew")
        self.test_btn = primary_button(actions, tr("▶  Lancer le test"), self._test, width=170)
        self.test_btn.pack(side="left")
        self.stop_btn = neutral_button(actions, tr("Arrêter"), self._stop_test, width=90)
        self.previous = ctk.CTkLabel(actions, text="", font=theme.font(12), text_color=theme.MUTED, anchor="w",
                                     justify="left")
        self.previous.pack(side="left", padx=(14, 0))
        self._show_previous()

        self.verdict = ctk.CTkFrame(side, fg_color="transparent")
        self.verdict.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.verdict.bind("<Configure>", lambda _e: self._wrap_verdict(), add="+")
        self._verdict_text("info", tr("Environ 20 secondes : ping, puis téléchargement et envoi sur plusieurs "
                                   "connexions, comme speedtest.net. Fermez les téléchargements en cours pour un "
                                   "résultat juste. Évitez-le en partage de connexion : sur une connexion rapide, "
                                   "un test utilise beaucoup de données."))

    def _verdict_text(self, level: str, text: str) -> None:
        symbol = {"ok": "✓  ", "warn": "⚠  "}.get(level, "")
        color = theme.NEUTRAL_TEXT if level == "ok" else LEVEL_COLORS.get(level, theme.MUTED)
        if level == "info":
            color = theme.MUTED
        ctk.CTkLabel(self.verdict, text=symbol + text, font=theme.font(12), text_color=color, anchor="w",
                     justify="left", wraplength=self._verdict_width()).pack(anchor="w", pady=1)

    def _verdict_width(self) -> int:
        """Largeur disponible pour le texte sous le compteur (les textes allemands sont longs : pas de valeur fixe)."""
        width = self.verdict.winfo_width() / self.verdict._get_widget_scaling()
        return int(width) - 8 if width > 200 else 560

    def _wrap_verdict(self) -> None:
        width = self._verdict_width()
        for label in self.verdict.winfo_children():
            if isinstance(label, ctk.CTkLabel) and label.cget("wraplength") != width:
                label.configure(wraplength=width)

    def _show_previous(self) -> None:
        last = self.settings.get("speedtest_last") or {}
        try:
            when = datetime.fromisoformat(last["when"])
        except (KeyError, TypeError, ValueError):
            self.previous.configure(text="")
            return
        self.previous.configure(text=tr("Test précédent, le {when:%d/%m à %H:%M} :\n↓ {speed}   ↑ {speed2} Mb/s   "
                                        "ping {value:.0f} ms", when=when,
                                        speed=format_speed(last.get('download_mbps')),
                                        speed2=format_speed(last.get('upload_mbps')),
                                        value=last.get('ping_ms') or 0))

    def _set_tile(self, key: str, text: str) -> None:
        self.tile_values[key].configure(text=text)

    def _highlight(self, phase: str) -> None:
        for key, frame in self.tile_frames.items():
            active = key == phase or (phase == "ping" and key == "jitter")
            color = TILE_COLORS[key] if active else theme.CARD_BORDER
            frame.configure(border_color=color)

    def _test(self) -> None:
        if self.busy:
            return
        self.busy = True
        self._cancel = threading.Event()
        self._phase = ""
        self.test_btn.configure(state="disabled")
        self.stop_btn.pack(side="left", padx=(8, 0), after=self.test_btn)
        for child in self.verdict.winfo_children():
            child.destroy()
        for key, *_rest in TILES:
            self._set_tile(key, "—")
        self.server_label.configure(text=tr("Recherche du serveur le plus proche…"))
        self.gauge.set_phase("ping", PHASE_LABELS["ping"])
        self.gauge.reset(PHASE_LABELS["ping"])
        self.status.busy(tr("Test de débit en cours…"))
        progress = self.dispatcher.wrap(self._progress)
        self.dispatcher.run(speedtest.run_speedtest, progress, self._cancel, on_done=self._tested,
                            on_error=self._test_failed, on_finally=self._test_idle)

    def _stop_test(self) -> None:
        self._cancel.set()
        self.status.busy(tr("Arrêt du test…"))

    def _progress(self, phase: str, value, fraction: float) -> None:
        if phase == "server":
            self.server_label.configure(text=tr("Serveur : {value}", value=value) if "…" not in str(value) else str(value))
        elif phase == "ping":
            self._highlight("ping")
            self._set_tile("ping", f"{value:.0f}")
        elif phase == "done_ping":
            self._set_tile("ping", f"{value:.0f}")
        elif phase == "done_jitter" and value is not None:
            self._set_tile("jitter", f"{value:.0f}")
        elif phase in ("download", "upload"):
            if phase != self._phase:
                self._phase = phase
                self._highlight(phase)
                self.gauge.set_phase(phase, PHASE_LABELS[phase])
            self.gauge.set_speed(value)
            self._set_tile(phase, format_speed(value))
            self.status.busy(f"{PHASE_LABELS[phase]}… {int(fraction * 100)} %")
        elif phase in ("done_download", "done_upload"):
            key = phase[5:]
            self._set_tile(key, format_speed(value))
            self.gauge.reset(f"{PHASE_LABELS[key]} : {format_speed(value)} Mb/s" if value else PHASE_LABELS[key])

    def _test_failed(self, exc: BaseException) -> None:
        self.gauge.reset(tr("Test arrêté") if isinstance(exc, speedtest.Cancelled) else tr("Erreur"))
        self.server_label.configure(text=tr("Serveur : le plus proche (Cloudflare)"))
        if isinstance(exc, speedtest.Cancelled):
            self.status.idle(tr("Test arrêté."))
        else:
            self.status.idle(tr("Erreur : {exc}", exc=exc))

    def _test_idle(self) -> None:
        self.busy = False
        self.test_btn.configure(state="normal")
        self.stop_btn.pack_forget()
        self._highlight("")

    def _tested(self, result: SpeedResult) -> None:
        if result.internet:
            self.gauge.set_phase("download", tr("↓ Téléchargement"))
            self.gauge.set_speed(result.download_mbps or 0)
            self.settings.set("speedtest_last", result.to_dict())
        else:
            self.gauge.reset(tr("Pas de connexion"))
            self.server_label.configure(text=tr("Serveur injoignable"))
        for level, text in speedtest.verdict(result):
            self._verdict_text(level, text)
        self.status.idle(tr("Test terminé.") if result.internet else tr("Pas d'accès à Internet."))
        self.previous.configure(text="")     # le résultat est dans les cases : « précédent » n'a plus de sens

    def on_theme_change(self) -> None:
        self.gauge.redraw()


class QrWindow(ctk.CTkToplevel):
    """Fenêtre affichant le QR code à scanner avec l'appareil photo d'un téléphone."""

    MODULE = 8

    def __init__(self, parent, profile: WifiProfile, matrix: list[list[bool]]):
        super().__init__(parent)
        self.title(tr("Partager « {name} »", name=profile.name))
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
        ctk.CTkLabel(self, text=tr("Scannez ce code avec l'appareil photo d'un téléphone\npour rejoindre « {ssid} "
                                   "» sans taper le mot de passe.",
                                   ssid=profile.ssid), font=theme.font(12),
                     justify="center").pack(padx=24)
        neutral_button(self, tr("Fermer"), self.destroy, width=120).pack(pady=(10, 20))
        self.after(150, self._grab)

    def _grab(self) -> None:
        try:
            self.grab_set()
            self.focus_force()
        except tk.TclError:
            pass
