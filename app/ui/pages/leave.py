"""Page « Je quitte le PC » : tout effacer et fermer en un clic avant de laisser l'ordinateur."""

from __future__ import annotations

import customtkinter as ctk

from app.core import leave
from app.core.leave import FINAL_ACTIONS, LeaveOptions, StepReport
from app.core.logout import build_targets, running_targets
from app.ui import theme
from app.ui.pages.base import Page
from app.ui.widgets import Card, PageHeader, ResultDialog, StatusLine, TipBox, ask_yes_no, neutral_button
from app.i18n import tr

DEFAULTS = {"logout": True, "history": True, "recent": True, "clipboard": True, "recycle_bin": False,
            "final": "lock"}


class LeavePage(Page):
    page_id = "leave"

    def __init__(self, master, app):
        super().__init__(master, app)
        self.busy = False
        self.installed: list = []
        saved = {**DEFAULTS, **(self.settings.get("leave_options", {}) or {})}
        self.vars = {key: ctk.BooleanVar(value=bool(saved[key]))
                     for key in ("logout", "history", "recent", "clipboard", "recycle_bin")}
        self.final = ctk.StringVar(value=saved["final"] if saved["final"] in FINAL_ACTIONS else "lock")

        self.grid_columnconfigure(0, weight=1)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        top.grid_columnconfigure(0, weight=1)
        PageHeader(top, tr("Je quitte le PC"),
                   tr("Avant de laisser un PC partagé (école, famille) ou de prêter le vôtre : déconnexion de vos "
                   "comptes, effacement de vos traces, puis verrouillage ou fermeture de session.")) \
            .grid(row=0, column=0, sticky="ew")
        neutral_button(top, tr("←  Outils"), lambda: self.app.show_page("tools"), width=100) \
            .grid(row=0, column=1, sticky="ne", padx=(12, 0))

        card = Card(self)
        card.grid(row=1, column=0, sticky="ew")
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text=tr("Ce qui sera fait"), font=theme.font(15, "bold"), anchor="w") \
            .grid(row=0, column=0, sticky="w", padx=16, pady=(14, 6))

        self.logout_text = ctk.StringVar(value=tr("Déconnecter mes comptes"))
        line = ctk.CTkFrame(card, fg_color="transparent")
        line.grid(row=1, column=0, sticky="ew", padx=16, pady=3)
        ctk.CTkCheckBox(line, textvariable=self.logout_text, variable=self.vars["logout"], font=theme.font(13),
                        command=self._save, checkbox_width=20, checkbox_height=20).pack(side="left")
        neutral_button(line, tr("Choisir les comptes…"), lambda: self.app.show_page("logout"), width=10) \
            .pack(side="left", padx=12)
        rows = [("history", tr("Effacer l'historique des navigateurs"),
                 tr("Sites visités, onglets ouverts et saisies récentes. Les favoris sont gardés.")),
                ("recent", tr("Effacer les fichiers récents"), tr("Liste « Récents » de l'Explorateur et de la barre des "
                                                           "tâches (Word, PDF…).")),
                ("clipboard", tr("Vider le presse-papiers"), tr("Y compris l'historique Windows+V (mots de passe copiés…).")),
                ("recycle_bin", tr("Vider la corbeille"), tr("Supprime définitivement les fichiers de la corbeille."))]
        for r, (key, title, desc) in enumerate(rows, start=2):
            box = ctk.CTkFrame(card, fg_color="transparent")
            box.grid(row=r, column=0, sticky="ew", padx=16, pady=3)
            ctk.CTkCheckBox(box, text=title, variable=self.vars[key], font=theme.font(13), command=self._save,
                            checkbox_width=20, checkbox_height=20).pack(anchor="w")
            ctk.CTkLabel(box, text=desc, font=theme.font(11), text_color=theme.MUTED, anchor="w") \
                .pack(anchor="w", padx=(30, 0))

        ctk.CTkLabel(card, text=tr("Pour finir"), font=theme.font(15, "bold"), anchor="w") \
            .grid(row=7, column=0, sticky="w", padx=16, pady=(12, 4))
        finals = ctk.CTkFrame(card, fg_color="transparent")
        finals.grid(row=8, column=0, sticky="w", padx=16, pady=(0, 14))
        for key, label in FINAL_ACTIONS.items():
            ctk.CTkRadioButton(finals, text=label, variable=self.final, value=key, font=theme.font(13),
                               command=self._save).pack(side="left", padx=(0, 18))

        TipBox(self, tr("Sur un PC d'école, choisissez « Fermer ma session Windows » : c'est la seule façon d'être "
                     "déconnecté aussi de Teams et d'Office, qui sont liés au compte de la session.")) \
            .grid(row=2, column=0, sticky="ew", pady=(10, 10))

        self.go_btn = ctk.CTkButton(self, text=tr("Je quitte le PC"), command=self.start, width=220, height=44,
                                    fg_color=theme.DANGER, hover_color=theme.DANGER_HOVER,
                                    font=theme.font(15, "bold"))
        self.go_btn.grid(row=3, column=0, sticky="w")

        self.status = StatusLine(self)
        self.status.grid(row=4, column=0, sticky="ew", pady=(12, 0))

    def on_show(self) -> None:
        self.dispatcher.run(lambda: [t for t in build_targets() if _safe(t.detect)], on_done=self._targets_loaded)

    def _targets_loaded(self, targets: list) -> None:
        self.installed = targets
        count = len(self._logout_ids())
        self.logout_text.set(tr("Déconnecter mes comptes ({count} application(s) choisie(s))", count=count))

    def _logout_ids(self) -> list[str]:
        selection = self.settings.get("logout_selection", {}) or {}
        return [t.id for t in self.installed if selection.get(t.id, True)]

    def _save(self) -> None:
        self.settings.set("leave_options", {**{k: v.get() for k, v in self.vars.items()}, "final": self.final.get()})

    def _leave_options(self) -> LeaveOptions:
        return LeaveOptions(logout_ids=self._logout_ids() if self.vars["logout"].get() else [],
                            keep_passwords=self.settings.get("logout_keep_passwords", True),
                            history=self.vars["history"].get(), recent=self.vars["recent"].get(),
                            clipboard=self.vars["clipboard"].get(), recycle_bin=self.vars["recycle_bin"].get())

    def start(self) -> None:
        if self.busy:
            return
        options = self._leave_options()
        chosen = [t for t in self.installed if t.id in options.logout_ids]
        self.busy = True
        self.go_btn.configure(state="disabled")
        self.status.busy(tr("Recherche des applications ouvertes…"))
        self.dispatcher.run(running_targets, chosen, on_done=lambda running: self._confirm(options, running),
                            on_error=self._on_error)

    def _confirm(self, options: LeaveOptions, running: list) -> None:
        self.busy = False
        self.go_btn.configure(state="normal")
        self.status.idle("")
        final = self.final.get()
        lines = []
        if options.logout_ids:
            lines.append(tr("• Déconnexion de {count} application(s)", count=len(options.logout_ids)))
        if options.history:
            lines.append(tr("• Effacement de l'historique des navigateurs"))
        if options.recent:
            lines.append(tr("• Effacement des fichiers récents"))
        if options.clipboard:
            lines.append(tr("• Vidage du presse-papiers"))
        if options.recycle_bin:
            lines.append(tr("• Vidage de la corbeille"))
        if final != "none":
            lines.append(tr("• Puis : {lower}", lower=FINAL_ACTIONS[final].lower()))
        if not lines:
            self.status.set_text(tr("Rien n'est coché."))
            return
        message = "\n".join(lines)
        if running or options.history:
            message += (tr("\n\nLes navigateurs et applications concernés vont être fermés : enregistrez votre travail "
                        "avant de continuer."))
        if not ask_yes_no(self, tr("Je quitte le PC"), message + tr("\n\nContinuer ?")):
            return
        self.busy = True
        self.go_btn.configure(state="disabled")
        progress = self.dispatcher.wrap(lambda text: self.status.busy(text))
        self.dispatcher.run(leave.run_leave, options, progress, on_done=lambda r: self._done(r, final),
                            on_error=self._on_error)

    def _done(self, reports: list[StepReport], final: str) -> None:
        self.busy = False
        self.go_btn.configure(state="normal")
        failed = [r for r in reports if not r.ok]
        self.status.idle(tr("Terminé.") + (tr(" {count} étape(s) incomplète(s).", count=len(failed)) if failed else ""))
        if final == "signout" and not failed:
            leave.finish("signout")
            return
        stats = [(r.name, "✓" if r.ok else tr("⚠ Incomplet")) for r in reports]
        tips = [f"{r.name} : {r.detail}" for r in failed][:5]
        actions = []
        if final == "signout":      # étape incomplète : on laisse lire le bilan avant de fermer la session
            actions.append((tr("Fermer ma session Windows maintenant"), lambda: leave.finish("signout")))
        ResultDialog(self, tr("Je quitte le PC"), tr("Tout est effacé !") if not failed else tr("Presque tout est effacé"),
                     stats, tips, actions=actions, level="success" if not failed else "warning")
        if final == "lock":
            self.after(1500, lambda: leave.finish("lock"))

    def _on_error(self, exc: BaseException) -> None:
        self.busy = False
        self.go_btn.configure(state="normal")
        self.status.idle(tr("Erreur : {exc}", exc=exc))


def _safe(fn) -> bool:
    try:
        return bool(fn())
    except Exception:
        return False
