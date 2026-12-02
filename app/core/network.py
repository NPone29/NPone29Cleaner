"""Réseau : réseaux Wi-Fi enregistrés (mot de passe, partage, oubli) et test de la connexion Internet.

Les profils Wi-Fi sont lus via `netsh wlan export profile`, qui produit des fichiers XML indépendants de la
langue de Windows (la sortie texte de `netsh wlan show` est traduite, donc fragile à analyser).
"""

from __future__ import annotations

import logging
import re
import shutil
import socket
import statistics
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from app.utils.download import USER_AGENT
from app.utils.system import run_command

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
    "open": "Ouvert (sans mot de passe)", "wpa2psk": "WPA2", "wpa3sae": "WPA3", "wpapsk": "WPA",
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


# --------------------------------------------------------------------------- test de connexion

SPEED_URL = "https://speed.cloudflare.com/__down?bytes=50000000"
LATENCY_HOSTS = [("1.1.1.1", 443), ("8.8.8.8", 443)]


@dataclass
class ConnectionReport:
    internet: bool
    dns_ok: bool
    latency_ms: float | None = None
    jitter_ms: float | None = None
    download_mbps: float | None = None


def measure_latency(attempts: int = 5) -> tuple[float | None, float | None]:
    """Temps d'ouverture d'une connexion TCP vers des serveurs publics (≈ ping, sans droits admin)."""
    times = []
    for i in range(attempts):
        host, port = LATENCY_HOSTS[i % len(LATENCY_HOSTS)]
        start = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=3):
                times.append((time.perf_counter() - start) * 1000)
        except OSError:
            continue
    if not times:
        return None, None
    jitter = statistics.pstdev(times) if len(times) > 1 else 0.0
    return statistics.median(times), jitter


def check_dns() -> bool:
    try:
        socket.getaddrinfo("www.microsoft.com", 443)
        return True
    except OSError:
        return False


def measure_download(max_seconds: float = 8.0, progress=None) -> float | None:
    """Débit descendant en Mb/s (téléchargement d'un fichier de test, arrêté après `max_seconds`)."""
    request = urllib.request.Request(SPEED_URL, headers={"User-Agent": USER_AGENT})
    received = 0
    try:
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - adresse fixe
            start = time.perf_counter()
            while True:
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                received += len(chunk)
                elapsed = time.perf_counter() - start
                if progress:
                    progress(received * 8 / max(elapsed, 0.001) / 1e6)
                if elapsed >= max_seconds:
                    break
            elapsed = time.perf_counter() - start
    except OSError:
        log.debug("Test de débit impossible", exc_info=True)
        return None
    return received * 8 / max(elapsed, 0.001) / 1e6 if received else None


def test_connection(progress=None) -> ConnectionReport:
    def step(text):
        if progress:
            progress(text)

    step("Mesure du temps de réponse…")
    latency, jitter = measure_latency()
    dns = check_dns()
    report = ConnectionReport(internet=latency is not None, dns_ok=dns, latency_ms=latency, jitter_ms=jitter)
    if report.internet:
        step("Mesure du débit (8 secondes)…")
        report.download_mbps = measure_download(progress=lambda mbps: step(f"Mesure du débit… {mbps:.0f} Mb/s"))
    return report


def connection_verdict(report: ConnectionReport) -> list[tuple[str, str]]:
    """(niveau, texte) en français simple."""
    if not report.internet:
        if not report.dns_ok:
            return [("warn", "Pas d'accès à Internet. Vérifiez le Wi-Fi ou le câble, puis redémarrez la box. Si le "
                             "problème continue, essayez « Réinitialiser le réseau » dans Outils.")]
        return [("warn", "Les serveurs Internet ne répondent pas. Un pare-feu ou le réseau de l'école bloque "
                         "peut-être la connexion.")]
    verdict = []
    if not report.dns_ok:
        verdict.append(("warn", "Internet répond mais les noms de sites ne sont pas trouvés (DNS). Essayez « Vider "
                                "le cache DNS » dans Outils."))
    lat = report.latency_ms or 0
    if lat < 40:
        verdict.append(("ok", f"Temps de réponse excellent ({lat:.0f} ms) : parfait pour les jeux et les appels vidéo."))
    elif lat < 100:
        verdict.append(("ok", f"Temps de réponse correct ({lat:.0f} ms)."))
    else:
        verdict.append(("warn", f"Temps de réponse élevé ({lat:.0f} ms) : les jeux en ligne et les appels vidéo "
                                "risquent de saccader. Rapprochez-vous de la box ou utilisez un câble."))
    if report.download_mbps is not None:
        mbps = report.download_mbps
        if mbps < 5:
            verdict.append(("warn", f"Débit faible ({mbps:.1f} Mb/s) : les vidéos HD et les téléchargements seront "
                                    "lents."))
        elif mbps < 30:
            verdict.append(("ok", f"Débit correct ({mbps:.0f} Mb/s) : suffisant pour les vidéos HD et les appels."))
        else:
            verdict.append(("ok", f"Bon débit ({mbps:.0f} Mb/s) : vidéos 4K et gros téléchargements sans souci."))
    else:
        verdict.append(("info", "Débit non mesuré (serveur de test injoignable)."))
    return verdict
