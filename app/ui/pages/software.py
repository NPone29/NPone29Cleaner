"""Page Logiciels : mise à jour des applications installées via winget."""

from __future__ import annotations

import logging
import threading

import customtkinter as ctk

from app.core import software
from app.core.software import LiveStatus, SoftwareUpdate
from app.utils.system import RC_CANCELLED, RC_TIMEOUT, CommandResult
from app.ui import theme
from app.ui.pages.base import Page
from app.ui.widgets import (PageHeader, ResultDialog, StatusLine, Stepper, Table, ask_yes_no, neutral_button,
                            primary_button, success_button)
from app.utils.system import open_url
from app.i18n import tr

STEPS = [tr("Rechercher"), tr("Choisir"), tr("Mettre à jour"), tr("Terminé")]
log = logging.getLogger(__name__)


class SoftwarePage(Page):
    page_id = "software"

    def __init__(self, master, app):
        super().__init__(master, app)
        self.updates: dict[str, SoftwareUpdate] = {}
        self.busy = False
        self.cancel = threading.Event()     # tout arrêter
        self.skip = threading.Event()       # passer la mise à jour en cours
        self._current: SoftwareUpdate | None = None   # mise à jour suivie en direct
        self._position = (0, 0)                       # (index, total) de la mise à jour en cours
        self._logged = 0                              # messages winget déjà écrits dans le journal
        self._window: int | None = None               # fenêtre de l'installateur à afficher
        self._summary = ""                            # bilan des mises à jour, repris après l'actualisation

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=3)
        self.grid_rowconfigure(5, weight=1)

        PageHeader(self, tr("Logiciels"),
                   tr("Mettez à jour vos applications en un clic grâce à winget, le gestionnaire de paquets "
                   "officiel de Windows (sources vérifiées).")).grid(row=0, column=0, sticky="ew", pady=(0, 10))

        self.stepper = Stepper(self, STEPS)
        self.stepper.grid(row=1, column=0, sticky="w", pady=(0, 12))

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.search_btn = primary_button(bar, tr("Rechercher"), self.start_search, width=130)
        self.search_btn.pack(side="left")
        self.update_btn = success_button(bar, tr("Mettre à jour la sélection"), self.start_upgrade, width=210)
        self.update_btn.pack(side="left", padx=8)
        self.skip_btn = neutral_button(bar, tr("Passer celui-ci"), self._skip_current, width=10)
        self.cancel_btn = neutral_button(bar, tr("Tout arrêter"), self._cancel, width=10)

        self.table = Table(self, [
            ("name", tr("Logiciel"), 300, "w", True),
            ("id", tr("Identifiant"), 230, "w", True),
            ("version", tr("Version installée"), 140, "w", False),
            ("available", tr("Nouvelle version"), 140, "w", False),
            ("status", tr("État"), 150, "w", False),
        ], checkable=True)
        self.table.grid(row=4, column=0, sticky="nsew")

        self._build_live_card()

        self.log = ctk.CTkTextbox(self, height=110, font=("Consolas", 11), fg_color=theme.CARD,
                                  border_width=1, border_color=theme.CARD_BORDER, corner_radius=10)
        self.log.grid(row=5, column=0, sticky="nsew", pady=(10, 0))
        self.log.insert("end", tr("Le journal des mises à jour s'affichera ici.\n"))
        self.log.configure(state="disabled")

        self.status = StatusLine(self)
        self.status.grid(row=6, column=0, sticky="ew", pady=(10, 0))

        if software.winget_path():
            self.status.set_text(tr("Cliquez sur « Rechercher » pour lister les logiciels à mettre à jour."))
        else:
            self.status.set_text(tr("winget est introuvable : installez « Programme d'installation d'application » "
                                 "depuis le Microsoft Store."))
            neutral_button(bar, tr("Installer winget ↗"),
                           lambda: open_url("https://apps.microsoft.com/detail/9NBLGGH4NNS1"), width=10) \
                .pack(side="right")

    # ------------------------------------------------------------------ suivi en direct
    def _build_live_card(self) -> None:
        """Carte affichée pendant une mise à jour : étape, téléchargement, activité de l'installateur."""
        card = self.live = ctk.CTkFrame(self, fg_color=theme.CARD, border_width=1, border_color=theme.CARD_BORDER,
                                        corner_radius=10)
        card.grid_columnconfigure(0, weight=1)
        self.live_title = ctk.CTkLabel(card, text="", font=theme.font(14, "bold"), anchor="w")
        self.live_title.grid(row=0, column=0, sticky="w", padx=14, pady=(10, 0))
        self.live_clock = ctk.CTkLabel(card, text="", font=theme.font(12), text_color=theme.MUTED, anchor="e")
        self.live_clock.grid(row=0, column=1, sticky="e", padx=14, pady=(10, 0))
        self.live_bar = ctk.CTkProgressBar(card, height=8)
        self.live_bar.grid(row=1, column=0, columnspan=2, sticky="ew", padx=14, pady=(8, 6))
        self.live_bar.set(0)
        self._bar_mode = ""
        self.live_step = ctk.CTkLabel(card, text="", font=theme.font(12), anchor="w", justify="left",
                                      wraplength=900)
        self.live_step.grid(row=2, column=0, columnspan=2, sticky="w", padx=14)
        self.live_activity = ctk.CTkLabel(card, text="", font=theme.font(12), anchor="w", justify="left",
                                          wraplength=760)
        self.live_activity.grid(row=3, column=0, sticky="w", padx=14, pady=(2, 10))
        self.window_btn = neutral_button(card, tr("Afficher la fenêtre"), self._show_window, width=10)

    def _live_bar(self, fraction: float | None) -> None:
        """Barre de la mise à jour en cours : avancement réel si connu, sinon animation « en cours »."""
        if fraction is None:
            if self._bar_mode != "indeterminate":
                self.live_bar.configure(mode="indeterminate")
                self.live_bar.start()
                self._bar_mode = "indeterminate"
            return
        if self._bar_mode != "determinate":
            self.live_bar.stop()
            self.live_bar.configure(mode="determinate")
            self._bar_mode = "determinate"
        self.live_bar.set(fraction)

    def _show_live(self, item: SoftwareUpdate, index: int, total: int) -> None:
        self._current, self._position, self._logged, self._window = item, (index, total), 0, None
        self.live_title.configure(text=f"{item.name}  ·  {item.version} → {item.available}  ({index + 1}/{total})")
        self.live_clock.configure(text="0 s")
        self.live_step.configure(text=tr("Démarrage de winget…"))
        self.live_activity.configure(text="", text_color=theme.MUTED)
        self.window_btn.grid_forget()
        self._live_bar(None)
        self.live.grid(row=3, column=0, sticky="ew", pady=(0, 10))

    def _hide_live(self) -> None:
        self._current = None
        self.live_bar.stop()
        self._bar_mode = ""
        self.live.grid_forget()

    def _on_live(self, item: SoftwareUpdate, status: LiveStatus) -> None:
        if self._current is None or item.id != self._current.id:
            return     # état arrivé après la fin de cette mise à jour
        step, activity, level = software.describe(status)
        self.live_clock.configure(text=software.clock_text(status.elapsed))
        self.live_step.configure(text=step)
        color = {"ok": theme.SUCCESS, "warning": theme.WARNING}.get(level, theme.MUTED)
        icon = {"ok": "● ", "warning": "⚠ "}.get(level, "◌ ")
        self.live_activity.configure(text=icon + activity, text_color=color)
        self._live_bar(status.fraction if status.downloading else None)

        self._window = status.windows[0][0] if status.windows else None
        if self._window:
            self.window_btn.grid(row=3, column=1, sticky="e", padx=14, pady=(2, 10))
        else:
            self.window_btn.grid_forget()

        if status.downloading:
            state = (tr("Téléchargement {fraction:.0f} %", fraction=status.fraction * 100) if status.fraction is not None
                     else tr("Téléchargement…"))
        elif status.stalled:
            state = tr("⚠ Sans activité")
        elif status.downloaded:
            state = tr("Installation…")
        else:
            state = "En cours…"
        self.table.update_row(item.id, [item.name, item.id, item.version, item.available, state])

        index, total = self._position
        part = (status.fraction or 0) * 0.5 if status.downloading else (0.5 if status.downloaded else 0)
        self.status.progress((index + part) / total,
                             tr("Mise à jour {index}/{total} : {name} — {clock_text}", index=index + 1, total=total,
                                name=item.name,
                                clock_text=software.clock_text(status.elapsed)))
        for message in status.messages[self._logged:]:
            self._write_log(f"   {message}")
        self._logged = max(self._logged, len(status.messages))

    def _show_window(self) -> None:
        if not (self._window and software.bring_to_front(self._window)):
            self.status.set_text(tr("Impossible d'afficher la fenêtre : cherchez-la dans la barre des tâches."))

    def _write_log(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text.rstrip() + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _set_busy(self, busy: bool, upgrading: bool = False) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        self.search_btn.configure(state=state)
        self.update_btn.configure(state=state)
        if busy and upgrading:
            self.skip_btn.configure(state="normal")
            self.cancel_btn.configure(state="normal")
            self.skip_btn.pack(side="left")
            self.cancel_btn.pack(side="left", padx=8)
        else:
            self.skip_btn.pack_forget()
            self.cancel_btn.pack_forget()

    def _skip_current(self) -> None:
        """Interrompt la mise à jour en cours (installateur bloqué) et passe à la suivante."""
        self.skip.set()
        self.status.set_text(tr("Interruption de la mise à jour en cours, passage à la suivante…"))

    def _cancel(self) -> None:
        """Interrompt la mise à jour en cours et n'en lance pas d'autre."""
        self.cancel.set()
        self.skip.set()
        self.skip_btn.configure(state="disabled")
        self.cancel_btn.configure(state="disabled")
        self.status.set_text(tr("Arrêt des mises à jour…"))

    # ------------------------------------------------------------------ recherche
    def start_search(self) -> None:
        if self.busy:
            return
        self._set_busy(True)
        self.stepper.set(0)
        self.table.clear()
        self.status.busy(tr("Recherche des mises à jour avec winget…"))
        self.dispatcher.run(software.list_upgrades, on_done=self.show_updates,
                            on_error=lambda e: self.status.idle(tr("Recherche impossible : {e}", e=e)),
                            on_finally=lambda: self._set_busy(False))

    def show_updates(self, updates: list[SoftwareUpdate], notify: bool = True) -> None:
        """Affiche la liste (aussi appelée par l'entretien guidé)."""
        self.updates = {u.id: u for u in updates}
        rows = [(u.id, [u.name, u.id, u.version, u.available, tr("Disponible")], None, ()) for u in updates]
        self.table.set_rows(rows, checked=[u.id for u in updates])
        if updates:
            self.stepper.set(1)
            self.status.idle(tr("Étape 2 : {count} mise(s) à jour disponible(s). Décochez celles que vous ne "
                                "voulez pas, puis cliquez sur « Mettre à jour la sélection ».",
                                count=len(updates)))
        else:
            self.stepper.set(len(STEPS))
            self.status.idle(tr("✓ Tous vos logiciels sont à jour."))
        if notify:
            self.app.notify(tr("Recherche terminée"),
                            tr("{count} logiciel(s) à mettre à jour.", count=len(updates)) if updates else tr("Tous vos logiciels sont à jour."),
                            "warning" if updates else "success",
                            action=(tr("Voir"), lambda: self.app.show_page("software")) if updates else None)

    # ------------------------------------------------------------------ mise à jour
    def start_upgrade(self) -> None:
        if self.busy:
            return
        ids = self.table.checked()
        if not ids:
            self.status.set_text(tr("Cochez au moins un logiciel."))
            return
        if not ask_yes_no(self, tr("Mettre à jour"),
                          tr("Mettre à jour {count} logiciel(s) ?\n\nFermez les applications concernées avant de "
                             "continuer. Certaines installations peuvent demander une confirmation Windows (UAC).",
                             count=len(ids))):
            return
        self.cancel.clear()
        self.skip.clear()
        self._set_busy(True, upgrading=True)
        self.stepper.set(2)
        items = [self.updates[i] for i in ids if i in self.updates]
        progress = self.dispatcher.wrap(self._on_progress)
        live = self.dispatcher.wrap(self._on_live)
        cancel, skip = self.cancel, self.skip

        def work() -> tuple[int, int, int]:
            ok = fail = skipped = 0
            for index, item in enumerate(items):
                if cancel.is_set():
                    break
                skip.clear()
                progress(index, len(items), item, None)
                # Une mise à jour en erreur ne doit jamais bloquer les suivantes.
                try:
                    result = software.upgrade(item, cancel=skip,
                                              on_status=lambda status, it=item: live(it, status))
                except Exception as exc:
                    log.exception("Mise à jour de %s impossible", item.id)
                    result = CommandResult(-1, "", str(exc) or exc.__class__.__name__)
                progress(index + 1, len(items), item, result)
                if result.ok:
                    ok += 1
                elif result.returncode == RC_CANCELLED:
                    skipped += 1
                else:
                    fail += 1
            return ok, fail, skipped

        self.dispatcher.run(work, on_done=self._upgrade_done, on_error=self._upgrade_error,
                            on_finally=self._upgrade_finished)

    def _on_progress(self, done: int, total: int, item: SoftwareUpdate, result) -> None:
        row = [item.name, item.id, item.version, item.available]
        if result is None:
            self.status.progress(done / total, tr("Mise à jour {done}/{total} : {name}", done=done + 1, total=total,
                                                  name=item.name))
            self.table.update_row(item.id, row + ["En cours…"])
            self._write_log(f"▶ {item.name} ({item.version} → {item.available})")
            self._show_live(item, done, total)
            return
        # Messages de winget arrivés depuis le dernier rafraîchissement (ou commande trop courte pour un suivi).
        if self._current is not None and self._current.id == item.id:
            for message in software.output_messages(result.output)[self._logged:]:
                self._write_log(f"   {message}")
            self._current = None
        if result.ok:
            self.table.update_row(item.id, row + [tr("✓ À jour")], tags=("ok",))
            self.table.set_checked([item.id], False)
            self._write_log(tr("   ✓ Terminé"))
            return
        if result.returncode == RC_CANCELLED:
            self.table.update_row(item.id, row + [tr("⏭ Passé")], tags=("muted",))
            self._write_log(tr("   ⏭ Interrompu : mise à jour passée"))
            return
        label = tr("✗ Délai dépassé") if result.returncode == RC_TIMEOUT else tr("✗ Échec ({returncode})",
                                                                                  returncode=result.returncode)
        self.table.update_row(item.id, row + [label], tags=("error",))
        self._write_log(f"   {label}")

    def _reset_pending_rows(self) -> None:
        """Masque le suivi et remet « Disponible » sur les lignes restées en cours (arrêt ou erreur inattendue)."""
        self._hide_live()
        finished = ("✓", "✗", "⏭", tr("Disponible"))
        for item in self.updates.values():
            values = self.table.row_values(item.id)
            if values and not str(values[-1]).startswith(finished):
                self.table.update_row(item.id, [item.name, item.id, item.version, item.available, tr("Disponible")])

    def _upgrade_error(self, exc: BaseException) -> None:
        self._reset_pending_rows()
        self.stepper.set(1)
        self._summary = tr("Erreur : {exc}.", exc=exc)
        self.status.idle(tr("{summary} Vous pouvez relancer la mise à jour de la sélection.", summary=self._summary))

    def _upgrade_finished(self) -> None:
        self._set_busy(False)
        self._refresh_after_upgrade()   # aussi après une erreur : une partie a peut-être été mise à jour

    def _refresh_after_upgrade(self) -> None:
        """Relance la recherche winget après les mises à jour : la liste n'affiche plus que les logiciels
        qui ont réellement encore une mise à jour (réussies retirées, échecs et passées toujours proposés)."""
        if self.busy:
            return
        summary = self._summary
        self._set_busy(True)
        self.status.busy(tr("{summary} Actualisation de la liste des logiciels…", summary=summary))

        def done(updates: list[SoftwareUpdate]) -> None:
            self.show_updates(updates, notify=False)
            remaining = (tr("Il reste {count} logiciel(s) à mettre à jour (cochés ci-dessus).", count=len(updates)) if updates
                         else tr("✓ Tous vos logiciels sont à jour."))
            self.status.idle(f"{summary} {remaining}")

        self.dispatcher.run(software.list_upgrades, on_done=done,
                            on_error=lambda e: self.status.idle(tr("{summary} Actualisation de la liste impossible "
                                                                   ": {e}. Cliquez sur « Rechercher » pour "
                                                                   "réessayer.",
                                                                   summary=summary,
                                                                   e=e)),
                            on_finally=lambda: self._set_busy(False))

    def _upgrade_done(self, counts: tuple[int, int, int]) -> None:
        ok, fail, skipped = counts
        self._reset_pending_rows()
        stopped = tr(" Arrêt demandé : les logiciels restants n'ont pas été mis à jour.") if self.cancel.is_set() else ""
        self._summary = tr("Terminé : {ok} mis à jour, {fail} échec(s), {skipped} passé(s).{stopped}", ok=ok,
                           fail=fail, skipped=skipped, stopped=stopped)
        self.status.idle(self._summary)
        self.stepper.set(len(STEPS))
        self.app.notify(tr("Mises à jour terminées"), tr("{ok} logiciel(s) mis à jour, {fail} échec(s).", ok=ok,
                                                       fail=fail),
                        "success" if not fail else "warning")
        tips = []
        if fail:
            tips.append(tr("Un échec vient souvent d'un logiciel ouvert pendant la mise à jour : fermez-le et réessayez."))
            tips.append(tr("Certains logiciels (ex. Microsoft Store, jeux) se mettent à jour par eux-mêmes."))
        if skipped:
            tips.append(tr("Les mises à jour passées restent proposées : vous pourrez les relancer plus tard."))
        tips.append(tr("La liste s'actualise automatiquement pour n'afficher que les logiciels encore à mettre à jour."))
        stats = [(tr("Réussies"), str(ok)), (tr("Échecs"), str(fail))] + ([(tr("Passées"), str(skipped))] if skipped else [])
        ResultDialog(self, tr("Mises à jour terminées"), tr("{ok} logiciel(s) mis à jour", ok=ok), stats, tips,
                     actions=[(tr("Vérifier les pilotes"), lambda: self.app.show_page("drivers").start_analysis())],
                     level="success" if not fail else "warning")
