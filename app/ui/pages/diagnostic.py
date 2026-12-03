"""Page Diagnostic : « Pourquoi mon PC est lent ? », avec une solution pour chaque problème trouvé."""

from __future__ import annotations

import subprocess

import customtkinter as ctk

from app.core.diagnostic import Finding, run_diagnostic, set_balanced_power
from app.ui import theme
from app.ui.pages.base import Page
from app.ui.widgets import (LEVEL_COLORS, LEVEL_SYMBOLS, Badge, Card, PageHeader, StatusLine, TipBox,
                            neutral_button, primary_button, symbol)
from app.i18n import tr


class DiagnosticPage(Page):
    page_id = "diagnostic"

    def __init__(self, master, app):
        super().__init__(master, app)
        self.busy = False
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        PageHeader(self, tr("Pourquoi mon PC est lent ?"),
                   tr("Un diagnostic en quelques secondes : programmes gourmands, mémoire, disque, démarrage, mode "
                   "d'alimentation, santé des disques… Rien n'est modifié sans votre accord.")) \
            .grid(row=0, column=0, sticky="ew", pady=(0, 12))

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.run_btn = primary_button(bar, tr("Lancer le diagnostic"), self.start, width=180)
        self.run_btn.pack(side="left")
        self.summary = ctk.CTkLabel(bar, text="", font=theme.font(16, "bold"))
        self.summary.pack(side="left", padx=16)

        self.tip = TipBox(self, tr("Astuce : lancez le diagnostic au moment où le PC rame, pour voir quel programme "
                                "en est responsable."))
        self.tip.grid(row=2, column=0, sticky="ew", pady=(0, 10))

        self.list_frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.list_frame.grid(row=3, column=0, sticky="nsew")
        self.list_frame.grid_columnconfigure(0, weight=1)

        self.status = StatusLine(self)
        self.status.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        self.status.set_text(tr("Cliquez sur « Lancer le diagnostic »."))

    def start(self) -> None:
        if self.busy:
            return
        self.busy = True
        self.run_btn.configure(state="disabled")
        self.summary.configure(text="")
        for child in self.list_frame.winfo_children():
            child.destroy()
        self.status.busy(tr("Diagnostic en cours…"))
        progress = self.dispatcher.wrap(lambda text: self.status.busy(text))
        self.dispatcher.run(run_diagnostic, progress, on_done=self._show, on_error=self._on_error,
                            on_finally=self._idle)

    def _idle(self) -> None:
        self.busy = False
        self.run_btn.configure(state="normal")

    def _show(self, findings: list[Finding]) -> None:
        problems = [f for f in findings if f.level == "warn"]
        hints = [f for f in findings if f.level == "info"]
        if problems:
            self.summary.configure(text=tr("{count} problème(s) trouvé(s)", count=len(problems)), text_color=theme.WARNING)
        elif hints:
            self.summary.configure(text=tr("Pas de problème, quelques conseils"), text_color=theme.ACCENT)
        else:
            self.summary.configure(text=tr("Tout va bien !"), text_color=theme.SUCCESS)
        for row, finding in enumerate(findings):
            self._card(row, finding)
        self.status.idle(tr("Diagnostic terminé. Relancez-le après avoir appliqué une solution pour vérifier."))

    def _card(self, row: int, finding: Finding) -> None:
        card = Card(self.list_frame)
        card.grid(row=row, column=0, sticky="ew", pady=4, padx=(0, 6))
        card.grid_columnconfigure(1, weight=1)
        sym, sym_font = symbol(LEVEL_SYMBOLS.get(finding.level, "i"), 13)
        Badge(card, text=sym, width=28, height=28, corner_radius=14, font=sym_font, text_color="#ffffff",
              fg_color=LEVEL_COLORS.get(finding.level, theme.ACCENT)) \
            .grid(row=0, column=0, rowspan=2, padx=(14, 12), pady=12, sticky="n")
        ctk.CTkLabel(card, text=finding.title, font=theme.font(14, "bold"), anchor="w") \
            .grid(row=0, column=1, sticky="w", pady=(10, 0))
        detail = ctk.CTkLabel(card, text=finding.detail, font=theme.font(12), text_color=theme.MUTED, anchor="w",
                              justify="left", wraplength=640)
        detail.grid(row=1, column=1, sticky="w", pady=(0, 10))
        if finding.action and finding.level != "ok":
            label, key = finding.action
            neutral_button(card, label, lambda k=key: self._act(k), width=10) \
                .grid(row=0, column=2, rowspan=2, padx=14)

    def _act(self, key: str) -> None:
        if key.startswith("page:"):
            self.app.show_page(key[5:])
        elif key == "taskmgr":
            subprocess.Popen(["taskmgr.exe"])
        elif key == "power_balanced":
            if set_balanced_power():
                self.app.notify(tr("Mode Équilibré activé"), tr("Le processeur n'est plus bridé."), "success")
                self.start()
            else:
                self.app.notify(tr("Mode d'alimentation"), tr("Impossible de changer le mode d'alimentation."), "error")

    def _on_error(self, exc: BaseException) -> None:
        self.status.idle(tr("Erreur : {exc}", exc=exc))
