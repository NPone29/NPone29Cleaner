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

SIZES = {"Tous (≥ 100 Ko)": 100 * 1024, "≥ 1 Mo": 1024 ** 2, "≥ 10 Mo": 10 * 1024 ** 2, "≥ 100 Mo": 100 * 1024 ** 2}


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
        PageHeader(top, "Fichiers en double",
                   "Retrouvez les copies identiques (photos, vidéos, téléchargements…), comparées octet par "
                   "octet.") \
            .grid(row=0, column=0, sticky="ew")
        neutral_button(top, "←  Gros fichiers", lambda: self.app.show_page("bigfiles"), width=130) \
            .grid(row=0, column=1, sticky="ne", padx=(12, 0))

        line = ctk.CTkFrame(self, fg_color="transparent")
        line.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(line, text="Dossier :", font=theme.font(13)).pack(side="left")
        ctk.CTkEntry(line, textvariable=self.folder, height=34).pack(side="left", fill="x", expand=True, padx=8)
        neutral_button(line, "Parcourir…", self._browse, width=100).pack(side="left")

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(bar, text="Taille :", font=theme.font(13)).pack(side="left")
        self.min_size = ctk.CTkOptionMenu(bar, values=list(SIZES), width=150, height=32)
        self.min_size.set(self.settings.get("duplicates_min", "≥ 1 Mo"))
        self.min_size.pack(side="left", padx=8)
        self.scan_btn = primary_button(bar, "Rechercher", self._scan, width=120)
        self.scan_btn.pack(side="left", padx=8)
        self.cancel_btn = neutral_button(bar, "Arrêter", self.cancel.set, width=90)
        danger_button(bar, "Mettre les copies cochées à la corbeille", self._delete, width=10).pack(side="right")
        neutral_button(bar, "Ouvrir l'emplacement", self._reveal, width=10).pack(side="right", padx=8)

        TipBox(self, "Dans chaque groupe, le plus ancien exemplaire (souvent l'original) est gardé et les copies "
                     "sont cochées. Modifiez les cases si besoin : au moins un exemplaire est toujours conservé. "
                     "Les fichiers partent dans la corbeille (récupérables).") \
            .grid(row=3, column=0, sticky="ew", pady=(0, 8))

        self.table = Table(self, [
            ("group", "Groupe", 70, "center", False),
            ("name", "Fichier", 240, "w", True),
            ("size", "Taille", 90, "e", False),
            ("date", "Modifié le", 100, "center", False),
            ("folder", "Dossier", 380, "w", True),
        ], checkable=True, on_double_click=lambda _iid: self._reveal())
        self.table.grid(row=4, column=0, sticky="nsew")
        self.table.on_check_change(self._update_total)

        self.status = StatusLine(self)
        self.status.grid(row=5, column=0, sticky="ew", pady=(10, 0))
        self.status.set_text("Choisissez un dossier (Images, Téléchargements…) puis lancez la recherche.")

    def _browse(self) -> None:
        folder = filedialog.askdirectory(parent=self.winfo_toplevel(), initialdir=self.folder.get())
        if folder:
            self.folder.set(os.path.normpath(folder))

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.scan_btn.configure(state="disabled" if busy else "normal")
        if busy:
            self.cancel_btn.pack(side="left")
        else:
            self.cancel_btn.pack_forget()

    def _scan(self) -> None:
        root = self.folder.get().strip()
        if self.busy or not root:
            return
        if not os.path.isdir(root):
            self.status.set_text("Ce dossier n'existe pas.")
            return
        self.settings.set("duplicates_min", self.min_size.get())
        self.cancel.clear()
        self._set_busy(True)
        self.table.clear()
        self.status.busy("Recherche en cours…")
        progress = self.dispatcher.wrap(lambda text: self.status.set_text(text))
        self.dispatcher.run(find_duplicates, root, SIZES.get(self.min_size.get(), 1024 ** 2), self.cancel, progress,
                            on_done=self._scan_done, on_error=lambda e: self.status.idle(f"Erreur : {e}"),
                            on_finally=lambda: self._set_busy(False))

    def _scan_done(self, groups: list[DuplicateGroup]) -> None:
        self.groups = groups
        self._render()
        wasted = sum(g.wasted for g in groups)
        stopped = " (recherche arrêtée avant la fin)" if self.cancel.is_set() else ""
        if groups:
            self.status.idle(f"{len(groups)} groupe(s) de fichiers identiques : {human_size(wasted)} récupérables"
                             f"{stopped}.")
        else:
            self.status.idle(f"Aucun fichier en double trouvé{stopped}.")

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
        self.status.set_text(f"{len(self.table.checked())} copie(s) cochée(s) : {human_size(total)} à libérer.")

    def _reveal(self) -> None:
        selected = self.table.selected()
        if selected:
            reveal_in_explorer(self._file(selected[0])[1].path)

    def _delete(self) -> None:
        checked = self.table.checked()
        if not checked:
            self.status.set_text("Cochez les copies à supprimer.")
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
        total = sum(os.path.getsize(f.path) for f in to_remove if os.path.exists(f.path))
        message = f"Envoyer {len(to_remove)} copie(s) à la corbeille ({human_size(total)}) ?"
        if kept_all:
            message += (f"\n\nDans {kept_all} groupe(s), tous les exemplaires étaient cochés : un exemplaire sera "
                        "quand même gardé.")
        if not to_remove or not ask_yes_no(self, "Supprimer les copies", message):
            return
        removed = sum(1 for f in to_remove if winapi.send_to_recycle_bin(f.path))
        for group in self.groups:
            group.files = [f for f in group.files if os.path.exists(f.path)]
        self.groups = [g for g in self.groups if len(g.files) > 1]
        self._render()
        self.status.set_text(f"{removed} copie(s) envoyée(s) à la corbeille. Videz la corbeille (page Nettoyage) "
                             "pour libérer l'espace.")
