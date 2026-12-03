"""Page Gros fichiers : trouver ce qui prend de la place sur le disque."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from app.core.bigfiles import FoundFile, find_large_files
from app.ui import theme
from app.ui.pages.base import Page
from app.ui.widgets import (PageHeader, StatusLine, Table, ask_yes_no, danger_button, neutral_button,
                            primary_button)
from app.utils import winapi
from app.utils.fmt import format_date, human_size
from app.utils.system import reveal_in_explorer
from app.i18n import tr

SIZES_MB = ["50", "100", "250", "500", "1000"]


class BigFilesPage(Page):
    page_id = "bigfiles"

    def __init__(self, master, app):
        super().__init__(master, app)
        self.files: list[FoundFile] = []
        self.cancel = threading.Event()
        self.busy = False
        self.folder = ctk.StringVar(value=str(Path.home()))

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        head.grid_columnconfigure(0, weight=1)
        PageHeader(head, tr("Gros fichiers"),
                   tr("Repérez les fichiers les plus volumineux. Ceux que vous supprimez partent dans la corbeille "
                   "(récupérables).")).grid(row=0, column=0, sticky="ew")
        neutral_button(head, tr("Fichiers en double  →"), lambda: self.app.show_page("duplicates"), width=10)             .grid(row=0, column=1, sticky="ne", padx=(12, 0))

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(top, text=tr("Dossier :"), font=theme.font(13)).pack(side="left")
        ctk.CTkEntry(top, textvariable=self.folder, height=34).pack(side="left", fill="x", expand=True, padx=8)
        neutral_button(top, tr("Parcourir…"), self._browse, width=100).pack(side="left")
        neutral_button(top, tr("Disque C:"), lambda: self.folder.set("C:\\"), width=90).pack(side="left", padx=(6, 0))

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(bar, text=tr("Taille minimale (Mo) :"), font=theme.font(13)).pack(side="left")
        self.min_size = ctk.CTkOptionMenu(bar, values=SIZES_MB, width=90, height=32)
        self.min_size.set(str(self.settings.get("bigfiles_min_mb", 100)))
        self.min_size.pack(side="left", padx=8)
        self.scan_btn = primary_button(bar, tr("Rechercher"), self._scan, width=120)
        self.scan_btn.pack(side="left", padx=8)
        self.cancel_btn = neutral_button(bar, tr("Arrêter"), self.cancel.set, width=90)
        danger_button(bar, tr("Mettre à la corbeille"), self._delete, width=10).pack(side="right")
        neutral_button(bar, tr("Ouvrir l'emplacement"), self._reveal, width=10).pack(side="right", padx=8)

        self.table = Table(self, [
            ("name", tr("Fichier"), 260, "w", True),
            ("size", tr("Taille"), 100, "e", False),
            ("date", tr("Modifié le"), 100, "center", False),
            ("folder", tr("Dossier"), 420, "w", True),
        ], on_double_click=lambda _iid: self._reveal())
        self.table.grid(row=3, column=0, sticky="nsew")

        self.status = StatusLine(self)
        self.status.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        self.status.set_text(tr("Choisissez un dossier puis lancez la recherche."))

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
            self.status.set_text(tr("Ce dossier n'existe pas."))
            return
        min_mb = int(self.min_size.get())
        self.settings.set("bigfiles_min_mb", min_mb)
        self.cancel.clear()
        self._set_busy(True)
        self.table.clear()
        self.status.busy(tr("Recherche en cours…"))
        progress = self.dispatcher.wrap(
            lambda n, path: self.status.set_text(tr("{n} dossiers analysés… {path}", n=n, path=path[-70:])) if path else None)
        self.dispatcher.run(find_large_files, root, min_mb * 1024 * 1024, 300, self.cancel, progress,
                            on_done=self._scan_done, on_error=lambda e: self.status.idle(tr("Erreur : {e}", e=e)),
                            on_finally=lambda: self._set_busy(False))

    def _scan_done(self, files: list[FoundFile]) -> None:
        self.files = files
        self._render()
        total = sum(f.size for f in files)
        self.status.idle(tr("{count} fichier(s) trouvé(s), {size} au total.", count=len(files),
                            size=human_size(total)))

    def _render(self) -> None:
        rows = [(str(i), [f.name, human_size(f.size), format_date(f.modified), f.folder],
                 [f.name, f.size, f.modified, f.folder], ()) for i, f in enumerate(self.files)]
        self.table.set_rows(rows)

    def _selected_files(self) -> list[FoundFile]:
        return [self.files[int(i)] for i in self.table.selected()]

    def _reveal(self) -> None:
        files = self._selected_files()
        if files:
            reveal_in_explorer(files[0].path)

    def _delete(self) -> None:
        if self.busy:
            return
        files = self._selected_files()
        if not files:
            self.status.set_text(tr("Sélectionnez un ou plusieurs fichiers."))
            return
        total = sum(f.size for f in files)
        names = "\n".join(f"• {f.name} ({human_size(f.size)})" for f in files[:10])
        if len(files) > 10:
            names += "\n• …"
        if not ask_yes_no(self, tr("Mettre à la corbeille"),
                          tr("Envoyer {count} fichier(s) à la corbeille ({size}) ?\n\n{names}", count=len(files),
                             size=human_size(total), names=names)):
            return
        # Hors de l'interface : envoyer de gros fichiers à la corbeille peut prendre longtemps (la fenêtre se
        # figeait jusqu'à la fin, parfois « ne répond plus »).
        self.busy = True
        self.scan_btn.configure(state="disabled")
        self.status.busy(tr("Envoi de {count} fichier(s) à la corbeille…", count=len(files)))
        candidates = list(self.files)

        def work() -> tuple[int, list[FoundFile]]:
            removed = sum(1 for f in files if winapi.send_to_recycle_bin(f.path))
            return removed, [f for f in candidates if os.path.exists(f.path)]

        def done(out: tuple[int, list[FoundFile]]) -> None:
            removed, self.files = out
            self._render()
            self.status.idle(tr("{removed} fichier(s) envoyé(s) à la corbeille. Videz la corbeille (page "
                                "Nettoyage) pour libérer l'espace.", removed=removed))

        self.dispatcher.run(work, on_done=done, on_error=lambda e: self.status.idle(tr("Erreur : {e}", e=e)),
                            on_finally=lambda: self._set_busy(False))
