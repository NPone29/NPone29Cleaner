"""Page Fichiers en double : retrouver les copies identiques et n'en garder qu'une."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from app.core.duplicates import DuplicateGroup, copies_to_remove, find_duplicates
from app.ui import theme
from app.ui.pages.base import Page
from app.ui.widgets import (PageHeader, StatusLine, Table, TipBox, ask_yes_no, danger_button, neutral_button,
                            primary_button)
from app.utils import winapi
from app.utils.fmt import format_date, human_size
from app.utils.system import reveal_in_explorer
from app.i18n import tr

SIZES = {tr("Tous (≥ 100 Ko)"): 100 * 1024, tr("≥ 1 Mo"): 1024 ** 2, tr("≥ 10 Mo"): 10 * 1024 ** 2,
         tr("≥ 100 Mo"): 100 * 1024 ** 2}
# Ancien réglage (libellé français) -> taille, pour les réglages enregistrés avant la traduction.
_OLD_LABELS = {"Tous (≥ 100 Ko)": 100 * 1024, "≥ 1 Mo": 1024 ** 2, "≥ 10 Mo": 10 * 1024 ** 2,
               "≥ 100 Mo": 100 * 1024 ** 2}


class DuplicatesPage(Page):
    page_id = "duplicates"

    def __init__(self, master, app):
        super().__init__(master, app)
        self.groups: list[DuplicateGroup] = []
        self.cancel = threading.Event()
        self.busy = False
        self.folder = ctk.StringVar(value=str(Path.home()))

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        top.grid_columnconfigure(0, weight=1)
        PageHeader(top, tr("Fichiers en double"),
                   tr("Retrouvez les copies identiques (photos, vidéos, téléchargements…), comparées octet par "
                   "octet.")) \
            .grid(row=0, column=0, sticky="ew")
        neutral_button(top, tr("←  Gros fichiers"), lambda: self.app.show_page("bigfiles"), width=130) \
            .grid(row=0, column=1, sticky="ne", padx=(12, 0))

        line = ctk.CTkFrame(self, fg_color="transparent")
        line.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(line, text=tr("Dossier :"), font=theme.font(13)).pack(side="left")
        ctk.CTkEntry(line, textvariable=self.folder, height=34).pack(side="left", fill="x", expand=True, padx=8)
        neutral_button(line, tr("Parcourir…"), self._browse, width=100).pack(side="left")

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(bar, text=tr("Taille :"), font=theme.font(13)).pack(side="left")
        self.min_size = ctk.CTkOptionMenu(bar, values=list(SIZES), width=150, height=32)
        saved = self.settings.get("duplicates_min_bytes") or _OLD_LABELS.get(self.settings.get("duplicates_min"))
        self.min_size.set(next((k for k, v in SIZES.items() if v == saved), tr("≥ 1 Mo")))
        self.min_size.pack(side="left", padx=8)
        self.scan_btn = primary_button(bar, tr("Rechercher"), self._scan, width=120)
        self.scan_btn.pack(side="left", padx=8)
        self.cancel_btn = neutral_button(bar, tr("Arrêter"), self._stop, width=90)
        self.counters: dict[str, int] = {}
        danger_button(bar, tr("Mettre les copies cochées à la corbeille"), self._delete, width=10).pack(side="right")
        neutral_button(bar, tr("Ouvrir l'emplacement"), self._reveal, width=10).pack(side="right", padx=8)

        TipBox(self, tr("Dans chaque groupe, le plus ancien exemplaire (souvent l'original) est gardé et les copies "
                     "sont cochées. Modifiez les cases si besoin : au moins un exemplaire est toujours conservé. "
                     "Les fichiers partent dans la corbeille (récupérables).")) \
            .grid(row=3, column=0, sticky="ew", pady=(0, 8))

        self.table = Table(self, [
            ("group", tr("Groupe"), 70, "center", False),
            ("name", tr("Fichier"), 240, "w", True),
            ("size", tr("Taille"), 90, "e", False),
            ("date", tr("Modifié le"), 100, "center", False),
            ("folder", tr("Dossier"), 380, "w", True),
        ], checkable=True, on_double_click=lambda _iid: self._reveal())
        self.table.grid(row=4, column=0, sticky="nsew")
        self.table.on_check_change(self._update_total)

        self.status = StatusLine(self)
        self.status.grid(row=5, column=0, sticky="ew", pady=(10, 0))
        self.status.set_text(tr("Choisissez un dossier (Images, Téléchargements…) puis lancez la recherche."))

    def _browse(self) -> None:
        folder = filedialog.askdirectory(parent=self.winfo_toplevel(), initialdir=self.folder.get())
        if folder:
            self.folder.set(os.path.normpath(folder))

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.scan_btn.configure(state="disabled" if busy else "normal")
        if busy:
            self.cancel_btn.configure(state="normal")
            self.cancel_btn.pack(side="left")
        else:
            self.cancel_btn.pack_forget()

    def _stop(self) -> None:
        # Réponse immédiate : la recherche s'arrête au prochain point de contrôle (fichier ou dossier suivant).
        self.cancel.set()
        self.cancel_btn.configure(state="disabled")
        self.status.busy(tr("Arrêt en cours…"))

    def _scan(self) -> None:
        root = self.folder.get().strip()
        if self.busy or not root:
            return
        if not os.path.isdir(root):
            self.status.set_text(tr("Ce dossier n'existe pas."))
            return
        self.settings.set("duplicates_min_bytes", SIZES.get(self.min_size.get(), 1024 ** 2))
        self.cancel.clear()
        self.counters = {}
        self._set_busy(True)
        self.table.clear()
        self.status.busy(tr("Recherche en cours…"))

        def progress_text(text: str) -> None:
            if not self.cancel.is_set():   # ne pas écraser « Arrêt en cours… »
                self.status.set_text(text)

        progress = self.dispatcher.wrap(progress_text)
        self.dispatcher.run(find_duplicates, root, SIZES.get(self.min_size.get(), 1024 ** 2), self.cancel, progress,
                            self.counters,
                            on_done=self._scan_done, on_error=lambda e: self.status.idle(tr("Erreur : {e}", e=e)),
                            on_finally=lambda: self._set_busy(False))

    def _scan_done(self, groups: list[DuplicateGroup]) -> None:
        self.groups = groups
        self._render()
        wasted = sum(g.wasted for g in groups)
        stopped = tr(" (recherche arrêtée avant la fin)") if self.cancel.is_set() else ""
        if groups:
            text = tr("{count} groupe(s) de fichiers identiques : {size} récupérables{stopped}.",
                      count=len(groups), size=human_size(wasted), stopped=stopped)
        else:
            text = tr("Aucun fichier en double trouvé{stopped}.", stopped=stopped)
        cloud = self.counters.get("cloud", 0)
        if cloud:
            text += " " + tr("{count} fichier(s) OneDrive disponibles en ligne uniquement ignorés (non téléchargés).",
                             count=cloud)
        self.status.idle(text)

    def _render(self) -> None:
        rows, checked = [], []
        for gi, group in enumerate(self.groups):
            remove = {f.path for f in copies_to_remove(group)}
            for fi, f in enumerate(group.files):
                iid = f"{gi}:{fi}"
                rows.append((iid, [gi + 1, f.name, human_size(group.size), format_date(f.modified), f.folder],
                             [gi * 10000 + fi, f.name.lower(), group.size, f.modified, f.folder.lower()], ()))
                if f.path in remove:
                    checked.append(iid)
        self.table.set_rows(rows)
        self.table.set_checked(checked, True)
        self._update_total()

    def _file(self, iid: str):
        gi, fi = (int(x) for x in iid.split(":"))
        return self.groups[gi], self.groups[gi].files[fi]

    def _update_total(self) -> None:
        if not self.groups or self.busy:
            return
        total = sum(self._file(iid)[0].size for iid in self.table.checked())
        self.status.set_text(tr("{count} copie(s) cochée(s) : {size} à libérer.", count=len(self.table.checked()),
                                size=human_size(total)))

    def _reveal(self) -> None:
        selected = self.table.selected()
        if selected:
            reveal_in_explorer(self._file(selected[0])[1].path)

    def _delete(self) -> None:
        if self.busy:
            return
        checked = self.table.checked()
        if not checked:
            self.status.set_text(tr("Cochez les copies à supprimer."))
            return
        by_group: dict[int, list[str]] = {}
        for iid in checked:
            by_group.setdefault(int(iid.split(":")[0]), []).append(iid)
        to_remove, kept_all = [], 0
        for gi, iids in by_group.items():
            if len(iids) >= len(self.groups[gi].files):
                kept_all += 1          # tout est coché : on garde le premier exemplaire coché
                iids = iids[1:]
            to_remove += [self._file(i)[1] for i in iids]
        sizes = {id(f): g.size for g in self.groups for f in g.files}
        total = sum(sizes.get(id(f), 0) for f in to_remove)
        message = tr("Envoyer {count} copie(s) à la corbeille ({size}) ?", count=len(to_remove),
                     size=human_size(total))
        if kept_all:
            message += (tr("\n\nDans {kept_all} groupe(s), tous les exemplaires étaient cochés : un exemplaire "
                           "sera quand même gardé.", kept_all=kept_all))
        if not to_remove or not ask_yes_no(self, tr("Supprimer les copies"), message):
            return
        # Hors de l'interface : l'envoi à la corbeille peut être long (la fenêtre se figeait jusqu'à la fin).
        self.busy = True
        self.scan_btn.configure(state="disabled")
        self.status.busy(tr("Envoi de {count} copie(s) à la corbeille…", count=len(to_remove)))
        groups = [(g, list(g.files)) for g in self.groups]

        def work() -> tuple[int, list[tuple[DuplicateGroup, list]]]:
            removed = sum(1 for f in to_remove if winapi.send_to_recycle_bin(f.path))
            return removed, [(g, [f for f in files if os.path.exists(f.path)]) for g, files in groups]

        def done(out: tuple[int, list[tuple[DuplicateGroup, list]]]) -> None:
            removed, remaining = out
            for group, files in remaining:
                group.files = files
            self.groups = [g for g, _f in remaining if len(g.files) > 1]
            self._render()
            self.status.idle(tr("{removed} copie(s) envoyée(s) à la corbeille. Videz la corbeille (page Nettoyage) "
                                "pour libérer l'espace.", removed=removed))

        self.dispatcher.run(work, on_done=done, on_error=lambda e: self.status.idle(tr("Erreur : {e}", e=e)),
                            on_finally=lambda: self._set_busy(False))
