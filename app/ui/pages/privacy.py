"""Page Confidentialité : interrupteurs pour les publicités, suggestions et la collecte de données de Windows."""

from __future__ import annotations

import customtkinter as ctk

from app.core import privacy
from app.core.maintenance import restart_explorer
from app.core.privacy import PrivacySetting
from app.ui import theme
from app.ui.pages.base import Page
from app.ui.widgets import PageHeader, StatusLine, TipBox, neutral_button, success_button
from app.i18n import tr


class PrivacyPage(Page):
    page_id = "privacy"

    def __init__(self, master, app):
        super().__init__(master, app)
        self.switches: dict[str, ctk.CTkSwitch] = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        top.grid_columnconfigure(0, weight=1)
        PageHeader(top, tr("Confidentialité"),
                   tr("Moins de publicités, de suggestions et de données envoyées à Microsoft. Chaque interrupteur "
                   "est réversible.")).grid(row=0, column=0, sticky="ew")
        neutral_button(top, tr("←  Outils"), lambda: self.app.show_page("tools"), width=100) \
            .grid(row=0, column=1, sticky="ne", padx=(12, 0))

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        success_button(bar, tr("Tout protéger"), lambda: self._set_all(True), width=150).pack(side="left")
        neutral_button(bar, tr("Tout remettre comme à l'origine"), lambda: self._set_all(False), width=10) \
            .pack(side="left", padx=8)
        neutral_button(bar, tr("Redémarrer l'Explorateur"), self._restart_explorer, width=10).pack(side="right")

        TipBox(self, tr("Interrupteur activé = protégé. Ces réglages sont les mêmes que dans les Paramètres de "
                     "Windows, rassemblés au même endroit. Ils ne cassent aucune fonction de Windows.")) \
            .grid(row=2, column=0, sticky="ew", pady=(0, 10))

        self.list_frame = ctk.CTkScrollableFrame(self, fg_color=theme.CARD, corner_radius=12,
                                                 border_width=1, border_color=theme.CARD_BORDER)
        self.list_frame.grid(row=3, column=0, sticky="nsew")
        self.list_frame.grid_columnconfigure(0, weight=1)
        for row, setting in enumerate(privacy.SETTINGS):
            self._line(row, setting)

        self.status = StatusLine(self)
        self.status.grid(row=4, column=0, sticky="ew", pady=(10, 0))

    def _locked(self, setting: PrivacySetting) -> bool:
        return setting.admin and not self.is_admin

    def _line(self, row: int, setting: PrivacySetting) -> None:
        line = ctk.CTkFrame(self.list_frame, fg_color="transparent")
        line.grid(row=row, column=0, sticky="ew", padx=12, pady=6)
        line.grid_columnconfigure(0, weight=1)
        title = setting.title + (tr("   (administrateur requis)") if self._locked(setting) else "")
        ctk.CTkLabel(line, text=title, font=theme.font(13, "bold"), anchor="w").grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(line, text=setting.description, font=theme.font(11), text_color=theme.MUTED, anchor="w",
                     justify="left", wraplength=640).grid(row=1, column=0, sticky="w")
        if setting.note:
            ctk.CTkLabel(line, text=setting.note, font=theme.font(11), text_color=theme.WARNING, anchor="w",
                         justify="left", wraplength=640).grid(row=2, column=0, sticky="w")
        switch = ctk.CTkSwitch(line, text="", width=50, command=lambda s=setting: self._toggle(s))
        switch.grid(row=0, column=1, rowspan=3, padx=(12, 4))
        if self._locked(setting):
            switch.configure(state="disabled")
        self.switches[setting.id] = switch

    def on_show(self) -> None:
        self._refresh()

    def _refresh(self) -> None:
        protected = 0
        for setting in privacy.SETTINGS:
            switch = self.switches[setting.id]
            state = switch.cget("state")
            switch.configure(state="normal")
            if privacy.is_private(setting):
                switch.select()
                protected += 1
            else:
                switch.deselect()
            switch.configure(state=state)
        self.status.set_text(tr("{protected} réglage(s) protégé(s) sur {count}.", protected=protected,
                                count=len(privacy.SETTINGS)))

    def _toggle(self, setting: PrivacySetting) -> None:
        try:
            privacy.apply(setting, bool(self.switches[setting.id].get()))
        except OSError as exc:
            self.status.set_text(tr("« {title} » : modification impossible ({exc}).", title=setting.title, exc=exc))
        self._refresh()

    def _set_all(self, private: bool) -> None:
        failed = []
        for setting in privacy.SETTINGS:
            if self._locked(setting):
                continue
            try:
                privacy.apply(setting, private)
            except OSError:
                failed.append(setting.title)
        self._refresh()
        if failed:
            self.status.set_text(tr("Non modifiés : ") + ", ".join(failed) + ".")
        else:
            self.app.notify(tr("Confidentialité"), tr("Réglages protégés.") if private else tr("Réglages d'origine remis."),
                            "success")

    def _restart_explorer(self) -> None:
        self.dispatcher.run(restart_explorer, on_done=lambda _r: self.status.set_text(tr("Explorateur redémarré.")))
