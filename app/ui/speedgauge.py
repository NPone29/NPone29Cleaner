"""Compteur de vitesse à aiguille (test de débit), dessiné sur un canevas."""

from __future__ import annotations

import math
import tkinter as tk

import customtkinter as ctk

from app.core.speedtest import format_speed
from app.ui import theme
from app.i18n import tr

# Graduations non linéaires, comme speedtest.net : on lit aussi bien 3 Mb/s que 800 Mb/s.
TICKS = (0, 5, 10, 50, 100, 250, 500, 1000)
START, SWEEP = 225.0, 270.0           # degrés : de bas-gauche à bas-droite, dans le sens horaire

PHASE_COLORS = {
    "download": ("#0891b2", "#22d3ee"),
    "upload": ("#7c3aed", "#a78bfa"),
    "ping": ("#ca8a04", "#facc15"),
}
TRACK = ("#e5e9f0", "#2e3340")


def fraction(mbps: float) -> float:
    """Position (0→1) d'un débit sur le cadran (interpolation entre deux graduations)."""
    if mbps <= 0:
        return 0.0
    if mbps >= TICKS[-1]:
        return 1.0
    step = 1 / (len(TICKS) - 1)
    for i in range(len(TICKS) - 1):
        low, high = TICKS[i], TICKS[i + 1]
        if mbps <= high:
            return (i + (mbps - low) / (high - low)) * step
    return 1.0


class SpeedGauge(tk.Canvas):
    VW, VH = 300, 250                 # taille de référence (avant mise à l'échelle Windows)
    CX, CY, R = 150, 130, 104
    FRAME_MS = 30

    def __init__(self, master):
        self.s = ctk.ScalingTracker.get_widget_scaling(master)
        super().__init__(master, width=int(self.VW * self.s), height=int(self.VH * self.s), highlightthickness=0,
                         bd=0)
        self.phase = "download"
        self.label = tr("Prêt")
        self.value = 0.0               # valeur affichée (suit la cible en douceur)
        self.target = 0.0
        self.show_number = False
        self._anim: str | None = None
        self.redraw()

    # ------------------------------------------------------------------ géométrie
    def _xy(self, angle_deg: float, radius: float) -> tuple[float, float]:
        a = math.radians(angle_deg)
        return (self.CX + radius * math.cos(a)) * self.s, (self.CY - radius * math.sin(a)) * self.s

    def _font(self, size: int, weight: str = "normal"):
        return (theme.FONT_FAMILY, -max(8, int(size * self.s)), weight)

    def _bbox(self, radius: float) -> tuple[float, float, float, float]:
        s = self.s
        return (self.CX - radius) * s, (self.CY - radius) * s, (self.CX + radius) * s, (self.CY + radius) * s

    # ------------------------------------------------------------------ dessin
    def redraw(self) -> None:
        """Dessin complet (création, changement de thème) ; l'animation ne déplace ensuite que l'aiguille."""
        self.delete("all")
        bg = theme.pick(theme.CARD)
        muted = theme.pick(("#6b7280", "#8b93a3"))
        self.configure(bg=bg)
        width = 14 * self.s
        self.create_arc(*self._bbox(self.R), start=START, extent=-SWEEP, style="arc", width=width,
                        outline=theme.pick(TRACK))
        self.create_arc(*self._bbox(self.R), start=START, extent=0, style="arc", width=width,
                        outline=theme.pick(PHASE_COLORS[self.phase]), tags="progress")
        for i, value in enumerate(TICKS):
            angle = START - SWEEP * i / (len(TICKS) - 1)
            x, y = self._xy(angle, self.R - 30)
            self.create_text(x, y, text=str(value), font=self._font(10), fill=muted)
        self.create_polygon(0, 0, 0, 0, 0, 0, fill=theme.pick(theme.NEUTRAL_TEXT), outline="", tags="needle")
        hub = 7 * self.s
        cx, cy = self.CX * self.s, self.CY * self.s
        self.create_oval(cx - hub, cy - hub, cx + hub, cy + hub, fill=theme.pick(theme.NEUTRAL_TEXT), outline="",
                         tags="hub")
        self.create_text(cx, (self.CY + 72) * self.s, text="", font=self._font(30, "bold"),
                         fill=theme.pick(theme.NEUTRAL_TEXT), tags="value")
        self.create_text(cx, (self.CY + 104) * self.s, text="", font=self._font(12), fill=muted, tags="label")
        self._update_dynamic()

    def _update_dynamic(self) -> None:
        frac = fraction(self.value)
        self.itemconfigure("progress", extent=-SWEEP * frac, outline=theme.pick(PHASE_COLORS[self.phase]))
        angle = START - SWEEP * frac
        tip = self._xy(angle, self.R - 12)
        left = self._xy(angle + 90, 5)
        right = self._xy(angle - 90, 5)
        self.coords("needle", *tip, *left, *right)
        self.itemconfigure("value", text=format_speed(self.value) if self.show_number else "")
        self.itemconfigure("label", text=self.label)

    # ------------------------------------------------------------------ utilisation
    def set_phase(self, phase: str, label: str) -> None:
        self.phase, self.label = phase, label
        self._update_dynamic()

    def set_label(self, label: str) -> None:
        self.label = label
        self.itemconfigure("label", text=label)

    def set_speed(self, mbps: float) -> None:
        """Nouvelle mesure : l'aiguille la rejoint en douceur."""
        self.target = max(0.0, mbps)
        self.show_number = True
        if self._anim is None:
            self._animate()

    def reset(self, label: str = tr("Prêt")) -> None:
        self.target = 0.0
        self.show_number = False
        self.label = label
        if self._anim is None:
            self._animate()

    def _animate(self) -> None:
        self._anim = None
        if not self.winfo_exists():
            return
        # Rapprochement exponentiel sur l'échelle du cadran (et non en Mb/s) : mouvement régulier partout.
        current, goal = fraction(self.value), fraction(self.target)
        if abs(goal - current) < 0.002:
            self.value = self.target
            self._update_dynamic()
            return
        self.value = self.value + (self.target - self.value) * 0.22
        self._update_dynamic()
        self._anim = self.after(self.FRAME_MS, self._animate)
