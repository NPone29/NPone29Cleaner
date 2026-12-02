"""Réseau : réseaux Wi-Fi enregistrés (mot de passe, partage, oubli).

Le test de débit est dans app/core/speedtest.py.

Les profils Wi-Fi sont lus via `netsh wlan export profile`, qui produit des fichiers XML indépendants de la
langue de Windows (la sortie texte de `netsh wlan show` est traduite, donc fragile à analyser).
"""

from __future__ import annotations

import logging
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from app.utils.system import run_command
from app.i18n import tr

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- Wi-Fi

@dataclass
class WifiProfile:
    name: str
    ssid: str
    security: str              # ex. « WPA2-Personal », « open »
    password: str | None       # None : non lisible (droits admin requis) ou réseau sans mot de passe

    @property
    def is_open(self) -> bool:
        return self.security.lower() == "open"


SECURITY_LABELS = {
    "open": tr("Ouvert (sans mot de passe)"), "wpa2psk": "WPA2", "wpa3sae": "WPA3", "wpapsk": "WPA",
    "wpa2": "WPA2 Entreprise", "wpa": "WPA Entreprise", "wpa3enterprise": "WPA3 Entreprise",
    "wpa3entreprise192": "WPA3 Entreprise", "shared": "WEP",
}


def security_label(auth: str) -> str:
    return SECURITY_LABELS.get(auth.lower(), auth or "—")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _find(node: ET.Element, *path: str) -> ET.Element | None:
    current = node
    for name in path:
        current = next((c for c in current if _local(c.tag) == name), None)
        if current is None:
            return None
    return current


def parse_profile_xml(text: str) -> WifiProfile | None:
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return None
    name_node = _find(root, "name")
    if name_node is None or not name_node.text:
        return None
    ssid_node = _find(root, "SSIDConfig", "SSID", "name")
    auth_node = _find(root, "MSM", "security", "authEncryption", "authentication")
    key_node = _find(root, "MSM", "security", "sharedKey", "keyMaterial")
    protected = _find(root, "MSM", "security", "sharedKey", "protected")
    password = None
    if key_node is not None and key_node.text and not (protected is not None and protected.text == "true"):
        password = key_node.text
    return WifiProfile(name_node.text, ssid_node.text if ssid_node is not None and ssid_node.text
                       else name_node.text, auth_node.text if auth_node is not None and auth_node.text else "",
                       password)


def list_wifi_profiles() -> list[WifiProfile]:
    folder = Path(tempfile.mkdtemp(prefix="npone29_wifi_"))
    try:
        run_command(["netsh", "wlan", "export", "profile", "key=clear", f"folder={folder}"], timeout=60)
        profiles = []
        for file in sorted(folder.glob("*.xml")):
            try:
                profile = parse_profile_xml(file.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if profile:
                profiles.append(profile)
        return sorted(profiles, key=lambda p: p.name.lower())
    finally:
        # Les fichiers contiennent les mots de passe en clair : ils ne restent jamais sur le disque.
        shutil.rmtree(folder, ignore_errors=True)


def connected_ssids() -> set[str]:
    """Réseaux Wi-Fi auxquels le PC est connecté en ce moment."""
    out = run_command(["netsh", "wlan", "show", "interfaces"], timeout=20)
    return {m.group(1).strip() for m in re.finditer(r"^\s*SSID\s*:\s*(.+)$", out.stdout, re.MULTILINE)}


def forget_wifi(name: str) -> bool:
    return run_command(["netsh", "wlan", "delete", "profile", f"name={name}"], timeout=30).ok


def _qr_escape(value: str) -> str:
    return re.sub(r'([\\;,:"])', r"\\\1", value)


def wifi_qr_payload(profile: WifiProfile) -> str:
    """Texte du QR code « rejoindre ce Wi-Fi », reconnu par l'appareil photo des téléphones."""
    if profile.is_open or not profile.password:
        return f"WIFI:T:nopass;S:{_qr_escape(profile.ssid)};;"
    kind = "WEP" if profile.security.lower() == "shared" else "WPA"
    return f"WIFI:T:{kind};S:{_qr_escape(profile.ssid)};P:{_qr_escape(profile.password)};;"


def qr_matrix(text: str) -> list[list[bool]] | None:
    """Matrice du QR code, ou None si la bibliothèque `qrcode` n'est pas installée."""
    try:
        import qrcode  # type: ignore
    except ImportError:
        return None
    qr = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(text)
    qr.make(fit=True)
    return qr.get_matrix()
