"""Fenêtre principale : barre latérale de navigation + zone de contenu."""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import traceback

import customtkinter as ctk

from app import i18n
from app.config import APP_NAME, APP_VERSION
from app.core import app_update
from app.core.app_update import Release
from app.core.drivers import WindowsUpdateDriverService
from app.ui import theme
from app.ui.pages.assistant import AssistantPage
from app.ui.pages.backup import BackupPage
from app.ui.pages.base import Page
from app.ui.pages.bigfiles import BigFilesPage
from app.ui.pages.cleaner import CleanerPage
from app.ui.pages.dashboard import DashboardPage
from app.ui.pages.diagnostic import DiagnosticPage
from app.ui.pages.drivers import DriversPage
from app.ui.pages.duplicates import DuplicatesPage
from app.ui.pages.hardware import HardwarePage
from app.ui.pages.leave import LeavePage
from app.ui.pages.logout import LogoutPage
from app.ui.pages.network import NetworkPage
from app.ui.pages.privacy import PrivacyPage
from app.ui.pages.software import SoftwarePage
from app.ui.pages.startup import StartupPage
from app.ui.pages.tools import ToolsPage
from app.ui.pages.uninstall import UninstallPage
from app.ui.tasks import UiDispatcher
from app.ui.watchdog import FreezeWatchdog
from app.ui.widgets import (ResultDialog, Toast, ask_yes_no, install_fast_scrolling, install_render_speedups,
                            install_window_icon, neutral_button, show_error, show_info, show_warning,
                            success_button)
from app.utils import notify as winnotify
from app.utils.paths import resource_path
from app.utils.settings import Settings
from app.utils.system import is_admin, open_url, relaunch, relaunch_as_admin
from app.i18n import tr

log = logging.getLogger(__name__)

# (id, libellé, glyphe Segoe Fluent/MDL2, classe de page)
NAVIGATION: list[tuple[str, str, str, type[Page]]] = [
    ("dashboard", tr("Tableau de bord"), "", DashboardPage),
    ("assistant", tr("Entretien guidé"), "", AssistantPage),
    ("diagnostic", tr("Diagnostic"), "", DiagnosticPage),
    ("hardware", tr("Mon PC"), "", HardwarePage),
    ("backup", tr("Sauvegarde"), "", BackupPage),
    ("cleaner", tr("Nettoyage"), "", CleanerPage),
    ("drivers", tr("Pilotes"), "", DriversPage),
    ("software", tr("Logiciels"), "", SoftwarePage),
    ("startup", tr("Démarrage"), "", StartupPage),
    ("uninstall", tr("Désinstallation"), "", UninstallPage),
    ("bigfiles", tr("Gros fichiers"), "", BigFilesPage),
    ("tools", tr("Outils"), "", ToolsPage),
]

# Pages ouvertes depuis une autre page (pas d'onglet à elles) : (id, libellé, classe, onglet parent).
SUBPAGES: list[tuple[str, str, type[Page], str]] = [
    ("logout", tr("Déconnexion"), LogoutPage, "tools"),
    ("leave", tr("Je quitte le PC"), LeavePage, "tools"),
    ("network", tr("Réseau et Wi-Fi"), NetworkPage, "tools"),
    ("privacy", tr("Confidentialité"), PrivacyPage, "tools"),
    ("duplicates", tr("Fichiers en double"), DuplicatesPage, "bigfiles"),
]

BUSY_FLAGS = ("busy", "running", "busy_pending")


def page_is_busy(page) -> bool:
    """La page a une opération en cours. On compare à True : depuis Python 3.13, tout widget tkinter a une
    méthode `busy` (commande Tk « busy »), toujours « vraie », sur les pages qui ne définissent pas la leur."""
    return any(getattr(page, flag, False) is True for flag in BUSY_FLAGS)


def _remove_files(*paths) -> None:
    for path in paths:
        if path is None:
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


UAC_TIMEOUT = 5 * 60           # au-delà, la demande d'autorisation de l'installateur est abandonnée
LATE_START_WATCH = 10 * 60     # surveillance d'une autorisation donnée malgré tout après l'abandon

# Préparation des pages en arrière-plan (voir MainWindow._prebuild_next)
PREBUILD_START_MS = 6000     # après le démarrage (le PC est souvent encore très occupé juste après)
PREBUILD_IDLE = 2.0          # secondes sans clic ni touche avant de préparer une page
PREBUILD_RETRY_MS = 1000
PREBUILD_GAP_MS = 400        # entre deux pages : l'interface reste réactive
PREBUILD_TOO_SLOW = 2.5      # une page a demandé plus (PC lent ou occupé) : on arrête de préparer à l'avance

APPEARANCES = {tr("Sombre"): "dark", tr("Clair"): "light", tr("Système"): "system"}


class UpdateBanner(ctk.CTkFrame):
    """Bandeau « Nouvelle version disponible » en haut de la fenêtre."""

    TEXT_COLOR = ("#1e3a8a", "#bfdbfe")

    def __init__(self, master, window: "MainWindow", release: Release):
        super().__init__(master, fg_color=("#e8f0fe", "#1c2a45"), corner_radius=10)
        self.window = window
        self.release = release
        self.label = ctk.CTkLabel(self, text="", font=theme.font(12), text_color=self.TEXT_COLOR, anchor="w",
                                  justify="left", wraplength=560)
        self.label.pack(side="left", padx=14, pady=10, fill="x", expand=True)
        self.buttons = ctk.CTkFrame(self, fg_color="transparent")
        self.buttons.pack(side="right", padx=10, pady=8)
        self.bar = ctk.CTkProgressBar(self, width=160, height=8)
        self._downloading = False
        self.show_available()

    def _set_buttons(self, *buttons: tuple[str, object, str]) -> None:
        for child in self.buttons.winfo_children():
            child.destroy()
        for text, command, kind in buttons:
            make = success_button if kind == "primary" else neutral_button
            make(self.buttons, text, command, width=10).pack(side="left", padx=4)

    def show_available(self) -> None:
        r = self.release
        installable = app_update.can_install(r)
        beta = tr(" (bêta)") if r.prerelease else ""
        self._downloading = False
        self.bar.pack_forget()
        self.label.configure(text=tr("Nouvelle version disponible : {version}{beta} (vous avez la {app_version}).",
                                     version=r.version, beta=beta,
                                     app_version=APP_VERSION))
        main = (tr("Installer maintenant"), lambda: self.window.install_update(r), "primary") if installable else \
            (tr("Télécharger"), lambda: self.window.install_update(r), "primary")
        self._set_buttons(main, (tr("Nouveautés"), lambda: open_url(r.page_url), ""),
                          (tr("Ignorer cette version"), self.window.skip_update, ""))

    def show_progress(self, done: int, total: int) -> None:
        pct = f" {done * 100 // total} %" if total else ""
        self.label.configure(text=tr("Téléchargement de la version {version}…{pct}", version=self.release.version,
                                     pct=pct))
        if not self._downloading:
            self._downloading = True
            self.bar.pack(side="right", padx=(6, 4))     # à gauche des boutons
            self._set_buttons((tr("Annuler"), self.window.cancel_update, ""))
        self.bar.set(done / total if total else 0)

    def show_ready(self, busy: list[str]) -> None:
        """Téléchargée pendant une opération : l'installation attend un clic (jamais de fermeture surprise)."""
        self._downloading = False
        self.bar.pack_forget()
        self.label.configure(text=tr("Version {version} prête : installez-la quand l'opération en cours sera "
                                     "terminée ({items}). L'application se fermera puis se rouvrira.",
                                     version=self.release.version,
                                     items=', '.join(busy)))
        self._set_buttons((tr("Installer maintenant"), self.window.install_ready_update, "primary"),
                          (tr("Annuler"), self.window.discard_ready_update, ""))

    def show_installing(self) -> None:
        self._downloading = False
        self.bar.pack_forget()
        self._set_buttons()
        self.label.configure(text=tr("Installation de la version {version} : autorisez-la dans la fenêtre de "
                                     "Windows, puis l'application se fermera et se rouvrira toute seule…",
                                     version=self.release.version))


class InstallerWaitDialog(ctk.CTkToplevel):
    """Fenêtre modale pendant la demande d'autorisation (UAC) de l'installateur.

    Elle capture le clavier et la souris de toute l'application (y compris les fenêtres ouvertes par les pages) :
    aucune opération ne peut démarrer, puisque l'application se ferme dès que l'autorisation est donnée.
    """

    def __init__(self, window: "MainWindow", version: str, on_cancel):
        super().__init__(window)
        self._previous_grab = window.grab_current()    # dialogue de page modal, rendu modal à la fermeture
        self._grab_tries = 0
        self.withdraw()
        self.title(tr("Mise à jour de NPone29 Cleaner"))
        self.configure(fg_color=theme.WINDOW_BG)
        self.resizable(False, False)
        self.transient(window)
        self.protocol("WM_DELETE_WINDOW", on_cancel)
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=20)
        ctk.CTkLabel(body, text=tr("Installation de la version {version}", version=version), font=theme.font(15, "bold"),
                     anchor="w").pack(fill="x")
        ctk.CTkLabel(body, text=tr("Autorisez l'installation dans la fenêtre de Windows qui vient de s'ouvrir (elle "
                                "est peut-être derrière cette fenêtre, ou clignote dans la barre des tâches).\n\n"
                                "L'application se fermera ensuite et se rouvrira toute seule."),
                     font=theme.font(12), justify="left", anchor="w", wraplength=420).pack(fill="x", pady=(8, 0))
        neutral_button(body, tr("Annuler"), on_cancel, width=110).pack(anchor="e", pady=(16, 0))
        self.update_idletasks()
        x = window.winfo_rootx() + (window.winfo_width() - self.winfo_reqwidth()) // 2
        y = window.winfo_rooty() + (window.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.deiconify()
        self._grab()

    def destroy(self) -> None:
        previous = self._previous_grab
        super().destroy()
        if previous is not None:
            try:
                if previous.winfo_exists():
                    previous.grab_set()
            except tk.TclError:
                pass

    def _grab(self) -> None:
        if not self.winfo_exists():
            return
        try:
            self.lift()
            self.grab_set()         # remplace la capture d'un éventuel dialogue de page
            self.focus_force()
        except tk.TclError:         # fenêtre pas encore affichée : on réessaie (pas indéfiniment)
            self._grab_tries += 1
            if self._grab_tries < 50:
                self.after(100, self._grab)


class NavItem(ctk.CTkFrame):
    """Entrée de la barre latérale : icône (police Windows) + libellé, survol et état actif."""

    def __init__(self, master, glyph: str, label: str, icon_family: str, command):
        super().__init__(master, height=38, corner_radius=8, fg_color="transparent")
        self.pack_propagate(False)
        self._command = command
        self._active = False
        self._styled = False
        self.marker = ctk.CTkFrame(self, width=4, height=20, corner_radius=2, fg_color="transparent")
        self.marker.pack(side="left", padx=(4, 0))
        self.icon = ctk.CTkLabel(self, text=glyph, width=24, text_color=theme.MUTED,
                                 font=(icon_family, 16) if icon_family else theme.font(14))
        self.icon.pack(side="left", padx=(10, 10))
        self.text = ctk.CTkLabel(self, text=label, font=theme.font(14), anchor="w", text_color=theme.NEUTRAL_TEXT)
        self.text.pack(side="left", fill="x", expand=True)
        for widget in (self, self.icon, self.text):
            widget.bind("<Button-1>", lambda _e: self._command())
            widget.bind("<Enter>", lambda _e: self._hover(True))
            widget.bind("<Leave>", lambda _e: self._hover(False))
        self.configure(cursor="hand2")

    def _hover(self, inside: bool) -> None:
        if not self._active:
            self.configure(fg_color=theme.SIDEBAR_HOVER if inside else "transparent")

    def set_active(self, active: bool) -> None:
        if active == self._active and self._styled:
            return      # rien ne change : pas de redessin (seules deux entrées changent à chaque clic)
        self._styled = True
        self._active = active
        self.configure(fg_color=theme.SIDEBAR_ACTIVE if active else "transparent")
        self.marker.configure(fg_color=theme.ACCENT if active else "transparent")
        self.icon.configure(text_color=theme.ACCENT if active else theme.MUTED)
        self.text.configure(font=theme.font(14, "bold" if active else "normal"))


class MainWindow(ctk.CTk):
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        ctk.set_appearance_mode(self.settings.get("appearance", "dark"))
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=theme.WINDOW_BG)
        # Dès le début : un blocage pendant la construction de la fenêtre est aussi enregistré dans le journal.
        self.watchdog = FreezeWatchdog(self)

        self.title(f"{APP_NAME} {APP_VERSION}")
        self.geometry("1200x780")
        self.minsize(1000, 680)
        icon = resource_path("assets/icon.ico")
        if icon.exists():
            try:
                self.iconbitmap(default=str(icon))
                install_window_icon(str(icon))
            except Exception:
                log.debug("Icône non chargée", exc_info=True)

        self.admin = is_admin()
        self.dispatcher = UiDispatcher(self)
        self.driver_service = WindowsUpdateDriverService()
        self.icon_family = self._icon_font_family()

        theme.apply_treeview_style(self)
        install_fast_scrolling()
        install_render_speedups()

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()

        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(1, weight=1)
        # Bandeaux en haut de la page (mode limité, nouvelle version), affichés seulement s'il y en a.
        self.banner_area = ctk.CTkFrame(self.content, fg_color="transparent")
        self.update_banner: UpdateBanner | None = None
        self._update_cancel: threading.Event | None = None
        self._ready_installer = None      # installateur téléchargé, en attente d'un clic (opération en cours)
        self._installer = None            # installateur lancé : (processus, fichier « prêt », fenêtre, échéance)
        if not self.admin:
            self._build_admin_banner()

        self.page_host = ctk.CTkFrame(self.content, fg_color="transparent")
        self.page_host.grid(row=1, column=0, sticky="nsew", padx=28, pady=(18, 20))
        self.page_host.grid_columnconfigure(0, weight=1)
        self.page_host.grid_rowconfigure(0, weight=1)

        self.pages: dict[str, Page] = {}
        self.current: str | None = None
        self.toasts: list[Toast] = []
        self.notifier: winnotify.WindowsNotifier | None = None
        self.show_page("dashboard")
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self._last_input = time.monotonic()
        for sequence in ("<ButtonPress>", "<KeyPress>"):
            self.bind_all(sequence, self._note_input, add="+")
        self.after(PREBUILD_START_MS, self._prebuild_next)
        self._window_size = (0, 0)
        self.bind("<Configure>", self._on_window_configure, add="+")
        if not self.settings.get("welcome_done", False):
            self.after(700, self._show_welcome)
        if "--selftest" not in sys.argv:
            self.after(4000, self.check_update)

    # ------------------------------------------------------------------ construction
    def _icon_font_family(self) -> str:
        families = set(tkfont.families(self))
        for name in ("Segoe Fluent Icons", "Segoe MDL2 Assets"):
            if name in families:
                return name
        return ""

    def _build_sidebar(self) -> None:
        bar = ctk.CTkFrame(self, width=232, corner_radius=0, fg_color=theme.SIDEBAR_BG)
        bar.grid(row=0, column=0, sticky="nsw")
        bar.grid_propagate(False)
        bar.grid_columnconfigure(0, weight=1)

        brand = ctk.CTkFrame(bar, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="ew", padx=20, pady=(20, 16))
        ctk.CTkLabel(brand, text="NPone29", font=theme.font(22, "bold"), anchor="w").pack(anchor="w")
        ctk.CTkLabel(brand, text="Cleaner", font=theme.font(15), text_color=theme.ACCENT,
                     anchor="w").pack(anchor="w", pady=(0, 0))

        self.nav_buttons: dict[str, NavItem] = {}
        for row, (page_id, label, glyph, _cls) in enumerate(NAVIGATION, start=1):
            item = NavItem(bar, glyph if self.icon_family else "", label, self.icon_family,
                           command=lambda p=page_id: self.show_page(p))
            item.grid(row=row, column=0, sticky="ew", padx=12, pady=1)
            self.nav_buttons[page_id] = item

        bar.grid_rowconfigure(len(NAVIGATION) + 1, weight=1)

        bottom = ctk.CTkFrame(bar, fg_color="transparent")
        bottom.grid(row=len(NAVIGATION) + 2, column=0, sticky="ew", padx=16, pady=(0, 18))
        status = tr("Administrateur") if self.admin else tr("Utilisateur standard")
        color = theme.SUCCESS if self.admin else theme.WARNING
        ctk.CTkLabel(bottom, text=f"● {status}", font=theme.font(12), text_color=color,
                     anchor="w").pack(anchor="w", pady=(0, 8))
        ctk.CTkLabel(bottom, text=tr("Thème"), font=theme.font(12), text_color=theme.MUTED,
                     anchor="w").pack(anchor="w")
        current = {v: k for k, v in APPEARANCES.items()}.get(self.settings.get("appearance"), tr("Sombre"))
        seg = ctk.CTkSegmentedButton(bottom, values=list(APPEARANCES), command=self._change_appearance,
                                     font=theme.font(12))
        seg.set(current)
        seg.pack(fill="x", pady=(4, 10))
        ctk.CTkLabel(bottom, text=tr("Langue"), font=theme.font(12), text_color=theme.MUTED,
                     anchor="w").pack(anchor="w")
        self.language_menu = ctk.CTkOptionMenu(bottom, values=list(i18n.LANGUAGES.values()), height=28,
                                               font=theme.font(12), dropdown_font=theme.font(12),
                                               command=self._change_language)
        self.language_menu.set(i18n.LANGUAGES[i18n.language()])
        self.language_menu.pack(fill="x", pady=(4, 10))
        ctk.CTkLabel(bottom, text=tr("Version {app_version} • gratuit", app_version=APP_VERSION), font=theme.font(11),
                     text_color=theme.MUTED, anchor="w").pack(anchor="w")

    def _show_banner_area(self) -> None:
        self.banner_area.grid(row=0, column=0, sticky="ew", padx=28, pady=(18, 0))

    def _build_admin_banner(self) -> None:
        self._show_banner_area()
        banner = ctk.CTkFrame(self.banner_area, fg_color=("#fff4e5", "#3a2e17"), corner_radius=10)
        banner.pack(fill="x", pady=(0, 6))
        # Bouton placé en premier : sur une fenêtre étroite, c'est le texte qui passe à la ligne, pas le bouton
        # qui est écrasé.
        button = ctk.CTkButton(banner, text=tr("Relancer en administrateur"), width=200, height=32,
                               fg_color=theme.WARNING, hover_color=("#9a3412", "#d97706"), text_color="#ffffff",
                               font=theme.font(12, "bold"), command=self.restart_as_admin)
        button.pack(side="right", padx=12, pady=8)
        label = ctk.CTkLabel(
            banner, text=tr("Mode limité : certaines fonctions (pilotes, fichiers système, démarrage global) "
                         "nécessitent les droits administrateur."),
            font=theme.font(12), text_color=("#7c4a03", "#fcd9a0"), anchor="w", justify="left", wraplength=640,
        )
        label.pack(side="left", padx=14, pady=10, fill="x", expand=True)

        def wrap(event) -> None:
            # 200 (bouton) + marges : la largeur réelle du bouton n'est pas encore connue au premier affichage.
            width = int(event.width / banner._get_widget_scaling()) - 200 - 60
            if width > 150 and label.cget("wraplength") != width:
                label.configure(wraplength=width)

        banner.bind("<Configure>", wrap, add="+")

    # ------------------------------------------------------------------ navigation
    def get_page(self, page_id: str) -> Page:
        """Renvoie la page (en la créant au besoin) sans l'afficher."""
        page = self.pages.get(page_id)
        if page is None:
            classes = {pid: c for pid, _l, _g, c in NAVIGATION} | {pid: c for pid, _l, c, _p in SUBPAGES}
            cls = classes[page_id]
            page = cls(self.page_host, self)
            self.pages[page_id] = page
        return page

    def _on_window_configure(self, event) -> None:
        """La fenêtre change de taille : on retire les pages cachées.

        Restées en place sous la page affichée, leurs centaines de sous-fenêtres (même invisibles) ralentissent
        beaucoup le redimensionnement côté Windows. Elles reviennent au premier clic (un peu plus lent, une fois).
        """
        if event.widget is not self:
            return
        size = (event.width, event.height)
        if size == self._window_size:
            return
        first = self._window_size == (0, 0)
        self._window_size = size
        if first:
            return
        for pid, page in self.pages.items():
            if pid != self.current and page.winfo_manager():
                page.place_forget()

    def _note_input(self, _event=None) -> None:
        self._last_input = time.monotonic()

    def _prebuild_next(self) -> None:
        """Prépare en avance, une par une, les pages pas encore ouvertes, pendant que l'utilisateur ne fait rien.

        La construction d'une page CustomTkinter prend de 0,2 à plus de 2 secondes (des centaines de widgets
        dessinés) : faite à l'avance, sous la page affichée, le premier clic dans le menu est immédiat.
        """
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        pending = [pid for pid, _l, _g, _c in NAVIGATION if pid not in self.pages]
        if not pending:
            return
        if (time.monotonic() - self._last_input < PREBUILD_IDLE or self._installer is not None
                or self.grab_current() is not None):      # une fenêtre de dialogue est ouverte
            self.after(PREBUILD_RETRY_MS, self._prebuild_next)
            return
        start = time.monotonic()
        try:
            page = self.get_page(pending[0])
            if not page.winfo_manager():
                self._place_page(page, visible=False)
                page.lower()        # sous la page affichée : invisible
        except Exception:
            log.exception("Préparation de la page %s impossible", pending[0])
            self.pages.pop(pending[0], None)
            return
        # Durée mesurée une fois la page dessinée (le dessin, fait quand Tk est libre, est le plus long) ; la
        # pause commence ensuite.
        self.after_idle(lambda: self._prebuilt(pending[0], start))

    def _prebuilt(self, page_id: str, start: float) -> None:
        elapsed = time.monotonic() - start
        if elapsed > PREBUILD_TOO_SLOW:
            # Sur un PC lent, chaque page préparée gèlerait la fenêtre plusieurs secondes (« ne répond plus ») :
            # les autres pages seront construites à leur premier affichage, comme avant.
            log.info("Préparation des pages arrêtée : « %s » a demandé %.1f s", page_id, elapsed)
            return
        self.after(PREBUILD_GAP_MS, self._prebuild_next)

    def _place_page(self, page: Page, visible: bool) -> None:
        """Les pages sont empilées dans `page_host` ; seule la page affichée suit la taille de la fenêtre.

        Les autres gardent une taille figée : un changement de taille ne recalcule pas les centaines de widgets
        de chaque page cachée. On passe par `tk.Place` car CustomTkinter refuse `width`/`height` dans
        `place()` (ce sont ici des pixels réels, sans mise à l'échelle : voulu).
        """
        if visible:
            tk.Place.place_configure(page, x=0, y=0, relwidth=1, relheight=1, width=0, height=0)
        else:
            source = page if page.winfo_manager() else self.page_host
            tk.Place.place_configure(page, x=0, y=0, relwidth=0, relheight=0,
                                     width=max(1, source.winfo_width()), height=max(1, source.winfo_height()))

    def show_page(self, page_id: str) -> Page:
        if self.current == page_id:
            return self.pages[page_id]
        previous = self.pages.get(self.current) if self.current else None
        if previous is not None:
            previous.on_hide()
        page = self.get_page(page_id)
        # Les pages restent placées les unes sur les autres : on met simplement la bonne au premier plan.
        # Retirer puis replacer une page (grid_remove/grid) obligeait Windows à réafficher chacune de ses
        # centaines de sous-fenêtres : plusieurs centaines de millisecondes à chaque clic dans le menu.
        self._place_page(page, visible=True)
        page.tkraise()
        if previous is not None:
            self._place_page(previous, visible=False)
        self.current = page_id
        tab = next((parent for pid, _l, _c, parent in SUBPAGES if pid == page_id), page_id)
        for pid, item in self.nav_buttons.items():
            item.set_active(pid == tab)
        page.on_show()
        return page

    def _change_language(self, name: str) -> None:
        code = next((c for c, n in i18n.LANGUAGES.items() if n == name), i18n.language())
        if code == i18n.language():
            return
        self.settings.set("language", code)
        # Les libellés sont traduits au démarrage : la nouvelle langue demande de relancer l'application.
        # Message dans la langue choisie : c'est elle que l'utilisateur sait lire.
        busy = self._busy_pages()
        if busy:
            show_info(self, i18n.translate(code, "Langue"),
                      i18n.translate(code, "La nouvelle langue sera utilisée au prochain démarrage de "
                                           "l'application."))
            return
        if ask_yes_no(self, i18n.translate(code, "Langue"),
                      i18n.translate(code, "Redémarrer l'application maintenant pour changer de langue ?")):
            if relaunch():
                self.on_close()
            else:
                show_error(self, tr("Erreur"), tr("Impossible de relancer l'application."))

    def _change_appearance(self, label: str) -> None:
        mode = APPEARANCES.get(label, "dark")
        ctk.set_appearance_mode(mode)
        self.settings.set("appearance", mode)
        # Laisse CustomTkinter appliquer le mode avant de recolorer les tableaux ttk et les dessins.
        self.after(50, self._after_theme_change)

    def _after_theme_change(self) -> None:
        theme.apply_treeview_style(self)
        for page in self.pages.values():
            callback = getattr(page, "on_theme_change", None)
            if callback:
                callback()

    # ------------------------------------------------------------------ notifications
    def _hwnd(self) -> int:
        try:
            return int(self.wm_frame(), 16)
        except (ValueError, TypeError):
            return 0

    def notify(self, title: str, message: str, level: str = "success",
               action: tuple[str, object] | None = None) -> None:
        """Prévient l'utilisateur qu'une tâche est terminée.

        Toujours : une bannière dans l'application + un son.
        Si la fenêtre n'est pas au premier plan : notification Windows + clignotement de la barre des tâches.
        """
        log.info("Notification : %s — %s", title, message)
        toast = Toast(self.content, title, message, level, action=action, on_close=self._toast_closed)
        self.toasts.append(toast)
        self._layout_toasts()
        winnotify.play_sound(level)
        hwnd = self._hwnd()
        if hwnd and not winnotify.is_foreground(hwnd):
            if self.notifier is None:
                self.notifier = winnotify.WindowsNotifier(hwnd, resource_path("assets/icon.ico"), APP_NAME)
            self.notifier.show(title, message, level)
            winnotify.flash_taskbar(hwnd)

    def _toast_closed(self, toast: Toast) -> None:
        if toast in self.toasts:
            self.toasts.remove(toast)
        self.after(10, self._layout_toasts)

    def _layout_toasts(self) -> None:
        y = 16
        for toast in self.toasts[-3:]:
            try:
                toast.place(relx=1.0, x=-24, y=y, anchor="ne")
                toast.lift()
                toast.update_idletasks()
                y += toast.winfo_reqheight() / ctk.ScalingTracker.get_widget_scaling(toast) + 10
            except Exception:
                continue

    def _show_welcome(self) -> None:
        self.settings.set("welcome_done", True)
        ResultDialog(
            self, tr("Bienvenue"), tr("Bienvenue dans NPone29 Cleaner !"),
            stats=[(tr("1. Entretien guidé"), tr("tout vérifier en quelques clics")),
                   (tr("2. Mon PC"), tr("comprendre votre matériel")),
                   (tr("3. Pilotes et logiciels"), tr("à jour, depuis les sources officielles"))],
            tips=[tr("Rien n'est jamais supprimé ni installé sans votre accord."),
                  tr("Chaque page explique ce qu'elle fait : laissez-vous guider par les étapes en haut.")],
            actions=[(tr("▶  Lancer l'entretien guidé (recommandé)"), lambda: self.show_page("assistant").start()),
                     (tr("Découvrir la carte de mon PC"), lambda: self.show_page("hardware"))],
            level="info", close_text=tr("Explorer par moi-même"), actions_title=tr("Par où commencer ?"))

    # ------------------------------------------------------------------ mises à jour de l'application
    def check_update(self, manual: bool = False) -> None:
        """Cherche une nouvelle version (au démarrage, ou depuis la page Outils avec `manual`)."""
        if not manual and not self.settings.get("update_check", True):
            return

        def done(release: Release | None) -> None:
            if release is None:
                if manual:
                    show_info(self, tr("Mises à jour"), tr("Vous avez la dernière version de {app_name} "
                                                        "({app_version}).",
                                                        app_name=APP_NAME,
                                                        app_version=APP_VERSION))
                return
            if not manual and release.version == self.settings.get("update_skip", ""):
                return
            self._show_update_banner(release)

        def failed(exc: BaseException) -> None:
            log.info("Recherche de mise à jour impossible : %s", exc)
            if manual:
                show_warning(self, tr("Mises à jour"), str(exc))

        self.dispatcher.run(app_update.check_for_update, on_done=done, on_error=failed)

    def _show_update_banner(self, release: Release) -> None:
        if self.update_banner is not None:
            if self._update_cancel is not None or self._ready_installer is not None or self._installer is not None:
                return     # téléchargement ou installation en cours
            self.update_banner.destroy()
        self._show_banner_area()
        self.update_banner = UpdateBanner(self.banner_area, self, release)
        self.update_banner.pack(fill="x", pady=(0, 6))

    def _hide_update_banner(self) -> None:
        if self.update_banner is not None:
            self.update_banner.destroy()
            self.update_banner = None
        if not self.banner_area.winfo_children():
            self.banner_area.grid_forget()

    def skip_update(self) -> None:
        if self.update_banner is not None:
            self.settings.set("update_skip", self.update_banner.release.version)
            self.settings.save()
        self._hide_update_banner()
        self.notify(tr("Version ignorée"), tr("Elle ne sera plus proposée au démarrage. Vous pourrez toujours l'installer "
                                       "depuis la page Outils."), "info")

    def _busy_pages(self) -> list[str]:
        """Pages occupées. `busy_pending` : la page va enchaîner une autre étape (elle n'est pas « libre » entre
        les deux, même si `busy` repasse brièvement à False)."""
        labels = {pid: label for pid, label, _g, _c in NAVIGATION} | {pid: label for pid, label, _c, _p in SUBPAGES}
        return [labels.get(pid, pid) for pid, page in self.pages.items() if page_is_busy(page)]

    def install_update(self, release: Release) -> None:
        kind = app_update.install_kind()
        if not app_update.can_install(release, kind):
            if kind == "portable":
                show_info(self, tr("Nouvelle version"),
                          tr("La page de la version {version} va s'ouvrir.\n\nTéléchargez « {name} » : "
                             "l'installateur permet ensuite les mises à jour automatiques.",
                             version=release.version,
                             name=release.setup.name if release.setup else app_update.PORTABLE_NAME))
            open_url(release.page_url)
            return
        busy = self._busy_pages()
        if busy:
            show_warning(self, tr("Opération en cours"),
                         tr("Attendez la fin de l'opération en cours ({items}) avant de mettre à jour "
                            "l'application.", items=', '.join(busy)))
            return
        notes = app_update.short_notes(release.notes)
        if not ask_yes_no(self, tr("Mettre à jour NPone29 Cleaner"),
                          tr("Installer la version {version} (vous avez la {app_version}) ?\n\n",
                             version=release.version, app_version=APP_VERSION)
                          + (tr("Nouveautés :\n{notes}\n\n", notes=notes) if notes else "")
                          + tr("L'application va se fermer, s'installer puis se rouvrir toute seule. "
                            "Vos réglages et vos sauvegardes sont conservés.")):
            return
        self._update_cancel = cancel = threading.Event()
        progress = self.dispatcher.wrap(self._update_progress)
        if self.update_banner is None:
            self._show_update_banner(release)
        self.update_banner.show_progress(0, 0)
        self.dispatcher.run(app_update.download_installer, release, progress, cancel,
                            on_done=self._launch_update, on_error=self._update_failed)

    def _update_progress(self, done: int, total: int) -> None:
        if self.update_banner is not None and self._update_cancel is not None:
            self.update_banner.show_progress(done, total)

    def cancel_update(self) -> None:
        if self._update_cancel is not None:
            self._update_cancel.set()

    def _launch_update(self, path) -> None:
        """Téléchargement terminé. Si une opération a démarré entre-temps (sauvegarde, pilotes…), on ne la coupe
        pas : le bandeau propose d'installer quand elle sera finie, sur un clic de l'utilisateur."""
        from app.utils.download import DownloadCancelled

        cancel, self._update_cancel = self._update_cancel, None
        if cancel is not None and cancel.is_set():     # « Annuler » cliqué juste à la fin du téléchargement
            path.unlink(missing_ok=True)
            self._update_failed(DownloadCancelled())
            return
        busy = self._busy_pages()
        if busy:
            self._ready_installer = path
            if self.update_banner is not None:
                self.update_banner.show_ready(busy)
            return
        self._start_installer(path)

    def install_ready_update(self) -> None:
        path = self._ready_installer
        if path is None:
            return
        busy = self._busy_pages()
        if busy:
            show_warning(self, tr("Opération en cours"),
                         tr("Attendez la fin de l'opération en cours ({items}) avant d'installer la mise à jour : "
                            "l'application va se fermer.", items=', '.join(busy)))
            return
        self._ready_installer = None
        self._start_installer(path)

    def discard_ready_update(self) -> None:
        path, self._ready_installer = self._ready_installer, None
        if path is not None:
            path.unlink(missing_ok=True)
        if self.update_banner is not None:
            self.update_banner.show_available()

    def _start_installer(self, path) -> None:
        if self.update_banner is not None:
            self.update_banner.show_installing()
        try:
            process, ready = app_update.launch_installer(path)
        except OSError as exc:
            self._update_failed(exc)
            return
        version = self.update_banner.release.version if self.update_banner is not None else ""
        dialog = InstallerWaitDialog(self, version, lambda: self._abandon_installer(timeout=False))
        self._installer = (process, ready, dialog, time.monotonic() + UAC_TIMEOUT, path)
        self._poll_installer()

    def _poll_installer(self) -> None:
        """Ne ferme l'application qu'une fois l'installateur passé administrateur : en cas de refus de l'UAC,
        rien ne la rouvrirait."""
        if self._installer is None:
            return
        process, ready, dialog, deadline, path = self._installer
        if ready.exists():
            self._exit_for_update()
            return
        if process.poll() is not None:
            log.warning("Installateur terminé sans avoir démarré (code %s)", process.returncode)
            self._installer = None
            dialog.destroy()
            _remove_files(path, ready)      # rien ne tourne : l'installateur téléchargé ne sert plus
            self._update_failed(app_update.UpdateError(
                tr("L'installation n'a pas démarré : l'autorisation administrateur a peut-être été refusée.")))
            return
        if time.monotonic() > deadline:
            self._abandon_installer(timeout=True)
            return
        self.after(300, self._poll_installer)

    def _abandon_installer(self, timeout: bool) -> None:
        """« Annuler », ou autorisation jamais donnée : l'application redevient utilisable."""
        from app.utils.download import DownloadCancelled

        if self._installer is None:
            return
        process, ready, dialog, _deadline, path = self._installer
        self._installer = None
        dialog.destroy()
        try:
            process.kill()
        except OSError:
            pass
        log.warning("Installation de la mise à jour abandonnée (%s)", "délai dépassé" if timeout else "annulée")
        self._watch_late_start(ready, time.monotonic() + LATE_START_WATCH, path)
        self._update_failed(app_update.UpdateError(tr("L'autorisation n'a pas été donnée à temps : installation "
                                                   "annulée.")) if timeout else DownloadCancelled())

    def _watch_late_start(self, ready, until: float, path=None) -> None:
        """Si l'autorisation est finalement donnée (demande restée ouverte), l'installateur tourne quand même et
        fermerait l'application de force au bout de 90 s : mieux vaut la fermer proprement tout de suite."""
        if ready.exists():
            busy = self._busy_pages()
            if busy:
                # Jamais de fermeture surprise au milieu d'une opération : l'installateur attend lui-même la
                # fermeture de l'application (puis la demande à Windows).
                log.warning("Installateur démarré malgré l'annulation, opération en cours (%s) : pas de fermeture "
                            "forcée", ", ".join(busy))
                self.notify(tr("Mise à jour en attente"), tr("L'installation a été autorisée : fermez l'application à la "
                            "fin de l'opération en cours pour la terminer."), "warning")
                return
            log.warning("Installateur démarré malgré l'annulation : fermeture pour la mise à jour")
            self._exit_for_update()
        elif time.monotonic() < until and self._installer is None:
            self.after(1000, lambda: self._watch_late_start(ready, until, path))
        else:
            # L'installateur n'a jamais démarré : le fichier téléchargé (quelques dizaines de Mo) ne sert plus.
            # Il est gardé pendant la surveillance, car un installateur autorisé tardivement le lit encore.
            _remove_files(path, ready)

    def _exit_for_update(self) -> None:
        """Ferme l'application tout de suite : l'installateur attend sa fin pour remplacer le .exe."""
        self.on_close()
        logging.shutdown()
        os._exit(0)     # sans attendre un éventuel appel Windows Update bloqué en arrière-plan

    def _update_failed(self, exc: BaseException) -> None:
        from app.utils.download import DownloadCancelled

        self._update_cancel = None
        if self.update_banner is not None:
            self.update_banner.show_available()
        if isinstance(exc, DownloadCancelled):
            return
        log.warning("Mise à jour de l'application impossible : %s", exc)
        show_warning(self, tr("Mise à jour impossible"), tr("{exc}\n\nRien n'a été modifié : vous pouvez réessayer "
                                                         "plus tard.",
                                                         exc=exc))

    # ------------------------------------------------------------------ divers
    def restart_as_admin(self) -> None:
        if relaunch_as_admin():
            self.on_close()
        else:
            show_error(self, tr("Élévation refusée"), tr("Impossible d'obtenir les droits administrateur."))

    def report_callback_exception(self, exc, val, tb) -> None:  # noqa: N802 - API Tkinter
        if issubclass(exc, KeyboardInterrupt):
            # Ctrl+C dans la console de lancement (mode développement), souvent pour copier du texte : ce n'est
            # pas une erreur de l'application, et l'afficher donnait une « Erreur inattendue » sans message.
            log.info("Ctrl+C reçu de la console : ignoré")
            return
        log.error("Erreur non gérée :\n%s", "".join(traceback.format_exception(exc, val, tb)))
        try:
            show_error(self, tr("Erreur inattendue"), tr("{val}\n\nLes détails ont été enregistrés dans le journal.",
                                                     val=val))
        except Exception:
            pass

    def on_close(self) -> None:
        self.watchdog.stop()
        self.cancel_update()
        for page in self.pages.values():
            try:
                page.on_hide()
            except Exception:
                pass
        self.driver_service.shutdown()
        if self.notifier:
            self.notifier.remove()
        self.settings.save()
        self.destroy()
