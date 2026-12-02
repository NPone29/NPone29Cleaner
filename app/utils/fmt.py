"""Petites fonctions de formatage (tailles, dates, durées) dans la langue de l'interface."""

from __future__ import annotations

from datetime import datetime, timedelta

from app.i18n import decimal, language, tr

_UNITS_FR = ["o", "Ko", "Mo", "Go", "To", "Po"]
_UNITS = ["B", "KB", "MB", "GB", "TB", "PB"]


def size_units() -> list[str]:
    return _UNITS_FR if language() == "fr" else _UNITS


def human_size(num_bytes: int | float | None) -> str:
    """1536 -> '1,5 Ko'. Utilise des puissances de 1024 comme l'Explorateur Windows."""
    if num_bytes is None:
        return "—"
    units = size_units()
    size = float(num_bytes)
    if size < 0:
        size = 0.0
    unit = 0
    while size >= 1024 and unit < len(units) - 1:
        size /= 1024
        unit += 1
    if unit == 0:
        return f"{int(size)} {units[0]}"
    text = f"{size:.1f}" if size < 100 else f"{size:.0f}"
    return f"{decimal(text)} {units[unit]}"


def format_date(value: datetime | None) -> str:
    return value.strftime("%d/%m/%Y") if value else "—"


def format_datetime(value: datetime | None, year: bool = True) -> str:
    """« 12/03/2026 à 14:05 » (date et heure, dans la langue de l'interface)."""
    if not value:
        return "—"
    return tr("{date} à {time}", date=value.strftime("%d/%m/%Y" if year else "%d/%m"), time=value.strftime("%H:%M"))


def format_duration(delta: timedelta) -> str:
    total = int(delta.total_seconds())
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return tr("{days} j {hours} h", days=days, hours=hours)
    if hours:
        return f"{hours} h {minutes:02d} min"
    return f"{minutes} min"


def parse_wmi_datetime(value: str | None) -> datetime | None:
    """'20230512000000.******+000' (format CIM/WMI) -> datetime(2023, 5, 12)."""
    if not value:
        return None
    text = str(value).strip()
    try:
        return datetime.strptime(text[:14], "%Y%m%d%H%M%S")
    except ValueError:
        try:
            return datetime.strptime(text[:8], "%Y%m%d")
        except ValueError:
            return None
