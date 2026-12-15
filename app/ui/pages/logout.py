"""Page Déconnexion : se déconnecter d'un coup des comptes choisis parmi ceux enregistrés sur ce PC."""

from __future__ import annotations

import customtkinter as ctk

from app.core.logout import (CATEGORY_ORDER, LogoutOptions, LogoutResult, LogoutTarget, build_targets,
                             logout_target, running_targets)
from app.ui import theme
from app.ui.pages.base import Page
from app.ui.widgets import (PageHeader, ResultDialog, StatusLine, TipBox, ask_yes_no, danger_button,
                            neutral_button)
from app.i18n import tr


class LogoutPage(Page):
    page_id = "logout"

    def __init__(self, master, app):
        super().__init__(master, app)
        self.targets: list[LogoutTarget] = []
        self.vars: dict[str, ctk.BooleanVar] = {}
        self.state_labels: dict[str, ctk.CTkLabel] = {}
        self.busy = False

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        top.grid_columnconfigure(0, weight=1)
        PageHeader(top, tr("Déconnexion"),
                   tr("Choisissez les comptes à déconnecter de ce PC, puis déconnectez-les en un clic : navigateurs, "
                   "Teams, Office, Discord, Steam, VS Code, GitHub…")).grid(row=0, column=0, sticky="ew")
        neutral_button(top, tr("←  Outils"), lambda: self.app.show_page("tools"), width=100) \
            .grid(row=0, column=1, sticky="ne", padx=(12, 0))
        TipBox(self, tr("Les applications cochées seront fermées, puis leurs connexions effacées. Vos documents, "
                     "historiques, favoris, jeux et réglages ne sont pas touchés. Seul ce PC est concerné : vos "
                     "sessions sur votre téléphone ou un autre ordinateur restent ouvertes.")) \
            .grid(row=1, column=0, sticky="ew", pady=(0, 10))

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.run_btn = danger_button(bar, tr("Déconnecter la sélection"), self.start, width=230)
        self.run_btn.pack(side="left")
        neutral_button(bar, tr("Tout cocher"), lambda: self._select(True), width=110).pack(side="left", padx=(16, 4))
        neutral_button(bar, tr("Aucun"), lambda: self._select(False), width=80).pack(side="left", padx=4)
        self.keep_passwords = ctk.BooleanVar(value=self.settings.get("logout_keep_passwords", True))
        ctk.CTkCheckBox(bar, text=tr("Garder les mots de passe enregistrés dans les navigateurs"),
                        variable=self.keep_passwords, font=theme.font(12), checkbox_width=20, checkbox_height=20,
                        command=lambda: self.settings.set("logout_keep_passwords", self.keep_passwords.get())) \
            .pack(side="right")

        self.list_frame = ctk.CTkScrollableFrame(self, fg_color=theme.CARD, corner_radius=12,
                                                 border_width=1, border_color=theme.CARD_BORDER)
        self.list_frame.grid(row=3, column=0, sticky="nsew")
        self.list_frame.grid_columnconfigure(0, weight=1)

        self.status = StatusLine(self)
        self.status.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        self._loaded = False

    def on_show(self) -> None:
        if not self._loaded:
            self._loaded = True
            self.status.busy(tr("Recherche des applications installées…"))
            self.dispatcher.run(lambda: [t for t in build_targets() if _safe_detect(t)],
                                on_done=self._build_list, on_error=self._on_error)

    # ------------------------------------------------------------------ liste
    def _build_list(self, targets: list[LogoutTarget]) -> None:
        self.targets = targets
        saved: dict = self.settings.get("logout_selection", {}) or {}
        row = 0
        for category in CATEGORY_ORDER:
            items = [t for t in targets if t.category == category]
            if not items:
                continue
            ctk.CTkLabel(self.list_frame, text=tr(category).upper(), font=theme.font(12, "bold"),
                         text_color=theme.ACCENT, anchor="w") \
                .grid(row=row, column=0, columnspan=2, sticky="w", padx=14, pady=(14 if row else 8, 4))
            row += 1
            for target in items:
                var = ctk.BooleanVar(value=bool(saved.get(target.id, target.default_checked)))
                self.vars[target.id] = var
                line = ctk.CTkFrame(self.list_frame, fg_color="transparent")
                line.grid(row=row, column=0, sticky="ew", padx=10, pady=3)
                line.grid_columnconfigure(0, weight=1)
                ctk.CTkCheckBox(line, text=target.name, variable=var, font=theme.font(13),
                                command=self._save_selection, checkbox_width=20, checkbox_height=20) \
                    .grid(row=0, column=0, sticky="w")
                ctk.CTkLabel(line, text=target.description, font=theme.font(11), text_color=theme.MUTED,
                             anchor="w", justify="left", wraplength=640) \
                    .grid(row=1, column=0, sticky="w", padx=(30, 0))
                if target.note:
                    ctk.CTkLabel(line, text=f"⚠ {target.note}", font=theme.font(11), text_color=theme.WARNING,
                                 anchor="w", justify="left", wraplength=640) \
                        .grid(row=2, column=0, sticky="w", padx=(30, 0))
                state = ctk.CTkLabel(line, text="", font=theme.font(13, "bold"), width=170, anchor="e")
                state.grid(row=0, column=1, rowspan=3, sticky="e", padx=(8, 6))
                self.state_labels[target.id] = state
                row += 1
        self._update_run_label()
        self.status.idle(tr("Cochez les comptes à déconnecter, puis cliquez sur « Déconnecter la sélection »."))

    def _save_selection(self) -> None:
        self.settings.set("logout_selection", {k: v.get() for k, v in self.vars.items()})
        self._update_run_label()

    def _update_run_label(self) -> None:
        """Le bouton dit combien de comptes seront déconnectés : seulement ceux qui sont cochés."""
        count = sum(1 for var in self.vars.values() if var.get())
        text = tr("Déconnecter la sélection ({count})", count=count) if count else tr("Déconnecter la sélection")
        self.run_btn.configure(text=text, state="disabled" if self.busy or not count else "normal")

    def _select(self, value: bool) -> None:
        for var in self.vars.values():
            var.set(value)
        self._save_selection()

    def _checked(self) -> list[LogoutTarget]:
        return [t for t in self.targets if self.vars[t.id].get()]

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self._update_run_label()

    # ------------------------------------------------------------------ déconnexion
    def start(self) -> None:
        if self.busy:
            return
        targets = self._checked()
        if not targets:
            self.status.set_text(tr("Aucun compte coché."))
            return
        self._set_busy(True)
        self.status.busy(tr("Recherche des applications ouvertes…"))
        self.dispatcher.run(running_targets, targets, on_done=lambda running: self._confirm(targets, running),
                            on_error=self._on_error)

    def _confirm(self, targets: list[LogoutTarget], running: list[LogoutTarget]) -> None:
        self._set_busy(False)
        self.status.idle("")
        names = "\n".join(f"• {t.name}" for t in targets)
        message = tr("Vous allez être déconnecté de :\n\n{names}\n\n", names=names)
        if running:
            message += (tr("Ces applications sont ouvertes et vont être fermées :\n")
                        + "\n".join(f"• {t.name}" for t in running)
                        + tr("\n\nEnregistrez votre travail avant de continuer (documents, fichiers VS Code…).\n\n"))
        if not self.keep_passwords.get():
            message += tr("Les mots de passe enregistrés dans les navigateurs seront aussi supprimés.\n\n")
        message += tr("Continuer ?")
        if not ask_yes_no(self, tr("Déconnecter la sélection"), message):
            self.status.set_text(tr("Déconnexion annulée."))
            return
        # Actions plus lourdes (comptes Windows…) : confirmées une par une ; un refus retire seulement celle-ci.
        for target in [t for t in targets if t.confirm]:
            if not ask_yes_no(self, target.name, target.confirm):
                targets = [t for t in targets if t is not target]
        if not targets:
            self.status.set_text(tr("Déconnexion annulée."))
            return

        options = LogoutOptions(keep_passwords=self.keep_passwords.get())
        self._set_busy(True)
        for t in targets:
            self.state_labels[t.id].configure(text=tr("En attente…"), text_color=theme.MUTED)
        progress = self.dispatcher.wrap(self._on_progress)

        def work() -> list[LogoutResult]:
            results = []
            for index, target in enumerate(targets):
                progress(index, len(targets), target, None)
                result = logout_target(target, options)
                results.append(result)
                progress(index + 1, len(targets), target, result)
            return results

        self.dispatcher.run(work, on_done=self._done, on_error=self._on_error,
                            on_finally=lambda: self._set_busy(False))

    def _on_progress(self, done: int, total: int, target: LogoutTarget, result: LogoutResult | None) -> None:
        label = self.state_labels[target.id]
        if result is None:
            self.status.progress(done / total, tr("Déconnexion : {name}…", name=target.name))
            label.configure(text=tr("Déconnexion…"), text_color=theme.MUTED)
        elif result.ok:
            label.configure(text=tr("✓ Déconnecté"), text_color=theme.SUCCESS)
        else:
            label.configure(text=tr("⚠ Incomplet"), text_color=theme.WARNING)

    def _done(self, results: list[LogoutResult]) -> None:
        names = {t.id: t.name for t in self.targets}
        ok = [r for r in results if r.ok]
        partial = [r for r in results if not r.ok]
        self.status.idle(tr("Terminé : {count} application(s) déconnectée(s)", count=len(ok))
                         + (tr(", {count} incomplète(s).", count=len(partial)) if partial else "."))
        level = "success" if not partial else "warning"
        self.app.notify(tr("Déconnexion terminée"), tr("{count} sur {count2} application(s) déconnectée(s).",
                                                     count=len(ok),
                                                     count2=len(results)),
                        level)
        stats = [(names.get(r.target_id, r.target_id), tr("✓ Déconnecté") if r.ok else tr("⚠ Incomplet")) for r in results]
        tips = [e for r in partial for e in r.errors][:6]
        if not any(r.target_id == "windows_accounts" for r in results):
            tips.append(tr("Si Teams ou Office se reconnectent tout seuls, relancez la déconnexion en cochant "
                           "« Comptes Microsoft enregistrés dans Windows »."))
        tips.append(tr("Pour fermer aussi vos sessions sur d'autres appareils, utilisez « Se déconnecter partout » "
                    "dans les paramètres de sécurité de chaque compte."))
        ResultDialog(self, tr("Déconnexion terminée"),
                     tr("Vous êtes déconnecté !") if not partial else tr("Déconnexion presque complète"),
                     stats, tips, level=level)

    def _on_error(self, exc: BaseException) -> None:
        self._set_busy(False)
        self.status.idle(tr("Erreur : {exc}", exc=exc))
        self.app.notify(tr("Erreur pendant la déconnexion"), str(exc), "error")


def _safe_detect(target: LogoutTarget) -> bool:
    try:
        return bool(target.detect())
    except Exception:
        return False
