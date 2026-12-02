"""Santé du matériel : usure de la batterie et état SMART des disques."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from app.utils.system import run_command, run_powershell
from app.i18n import tr

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- batterie

@dataclass
class BatteryHealth:
    design_mwh: int          # capacité d'origine
    full_mwh: int            # capacité réelle aujourd'hui (charge complète)
    cycles: int | None = None

    @property
    def percent(self) -> float:
        return self.full_mwh / self.design_mwh * 100 if self.design_mwh else 0.0


def battery_verdict(health: BatteryHealth) -> tuple[str, str]:
    """(niveau, texte) pour l'utilisateur. Niveau : ok | info | warn."""
    pct = health.percent
    if pct >= 80:
        return "ok", tr("Capacité à {pct:.0f} % de l'origine : usure normale, la batterie est en bonne santé.",
                        pct=pct)
    if pct >= 60:
        return "info", (tr("Capacité à {pct:.0f} % de l'origine : la batterie s'use, l'autonomie a baissé. Rien "
                           "d'urgent.", pct=pct))
    return "warn", (tr("Capacité à {pct:.0f} % de l'origine : la batterie est très usée. La faire remplacer "
                       "rendrait son autonomie au portable.", pct=pct))


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_battery_report(xml_text: str) -> list[BatteryHealth]:
    """Lit le rapport XML de `powercfg /batteryreport /xml` (une entrée par batterie)."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    found = []
    for node in root.iter():
        if _local_name(node.tag) != "Battery":
            continue
        values = {_local_name(child.tag): (child.text or "").strip() for child in node}
        try:
            design = int(values.get("DesignCapacity") or 0)
            full = int(values.get("FullChargeCapacity") or 0)
        except ValueError:
            continue
        if design <= 0 or full <= 0:
            continue
        cycles = values.get("CycleCount")
        found.append(BatteryHealth(design, full, int(cycles) if cycles and cycles.isdigit() else None))
    return found


def battery_health() -> BatteryHealth | None:
    """Santé de la première batterie, ou None (PC fixe, information indisponible)."""
    folder = Path(tempfile.mkdtemp(prefix="npone29_battery_"))
    out = folder / "battery.xml"
    try:
        result = run_command(["powercfg", "/batteryreport", "/xml", "/output", str(out)], timeout=60)
        if not result.ok or not out.is_file():
            return None
        batteries = parse_battery_report(out.read_text(encoding="utf-8", errors="replace"))
        return batteries[0] if batteries else None
    except OSError:
        return None
    finally:
        try:
            out.unlink(missing_ok=True)
            os.rmdir(folder)
        except OSError:
            pass


# --------------------------------------------------------------------------- disques (SMART)

@dataclass
class DiskReliability:
    device_id: str
    wear: int | None = None              # % de durée de vie consommée (SSD)
    temperature: int | None = None       # °C
    power_on_hours: int | None = None
    read_errors: int | None = None       # erreurs de lecture non corrigées
    write_errors: int | None = None


def _int(value) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def parse_reliability(json_text: str) -> dict[str, DiskReliability]:
    try:
        data = json.loads(json_text) if json_text.strip() else []
    except json.JSONDecodeError:
        return {}
    if isinstance(data, dict):
        data = [data]
    result = {}
    for row in data:
        device = str(row.get("DeviceId", ""))
        if not device:
            continue
        result[device] = DiskReliability(
            device, wear=_int(row.get("Wear")), temperature=_int(row.get("Temperature")),
            power_on_hours=_int(row.get("PowerOnHours")), read_errors=_int(row.get("ReadErrorsUncorrected")),
            write_errors=_int(row.get("WriteErrorsUncorrected")))
    return result


def disk_reliability() -> dict[str, DiskReliability]:
    """Compteurs SMART par disque (clé : DeviceId de MSFT_PhysicalDisk). Souvent vide sans droits admin."""
    out = run_powershell(
        "Get-PhysicalDisk | ForEach-Object { $c = $_ | Get-StorageReliabilityCounter -ErrorAction SilentlyContinue; "
        "if ($c) { $c } } | Select-Object DeviceId, Wear, Temperature, PowerOnHours, ReadErrorsUncorrected, "
        "WriteErrorsUncorrected | ConvertTo-Json -Compress", timeout=60)
    return parse_reliability(out.stdout) if out.ok else {}


def reliability_specs(rel: DiskReliability, media: str) -> list[tuple[str, str]]:
    specs = []
    if rel.wear is not None and "SSD" in media:
        specs.append((tr("Usure (SSD)"), tr("{wear} % de la durée de vie utilisée", wear=rel.wear)))
    if rel.temperature:
        specs.append((tr("Température"), f"{rel.temperature} °C"))
    if rel.power_on_hours:
        days = rel.power_on_hours / 24
        specs.append((tr("Temps d'utilisation"), f"{rel.power_on_hours:,} h (≈ {days / 365:.1f} ans)".replace(",", " ")
                      if days >= 365 else f"{rel.power_on_hours:,} h".replace(",", " ")))
    errors = (rel.read_errors or 0) + (rel.write_errors or 0)
    if rel.read_errors is not None or rel.write_errors is not None:
        specs.append((tr("Erreurs non corrigées"), str(errors)))
    return specs


def reliability_advice(rel: DiskReliability, media: str) -> list[tuple[str, str]]:
    """(niveau, texte) : alertes à afficher en plus des conseils habituels."""
    advice = []
    if rel.wear is not None and "SSD" in media:
        if rel.wear >= 90:
            advice.append(("warn", tr("SSD usé à {wear} % : il arrive en fin de vie. Sauvegardez vos fichiers et "
                                      "prévoyez de le remplacer.", wear=rel.wear)))
        elif rel.wear >= 70:
            advice.append(("info", tr("SSD usé à {wear} % : encore utilisable, mais pensez à vos sauvegardes.",
                                      wear=rel.wear)))
        else:
            advice.append(("ok", tr("SSD usé à {wear} % seulement : il a encore une longue vie devant lui.",
                                    wear=rel.wear)))
    if (rel.read_errors or 0) + (rel.write_errors or 0) > 0:
        advice.append(("warn", tr("Le disque signale des erreurs de lecture/écriture : sauvegardez vos fichiers "
                               "importants dès que possible.")))
    if rel.temperature and rel.temperature >= 70:
        advice.append(("warn", tr("Disque très chaud ({temperature} °C) : vérifiez la ventilation du PC.",
                                  temperature=rel.temperature)))
    return advice
