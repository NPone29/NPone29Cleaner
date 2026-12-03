"""Test de débit Internet, comme speedtest.net : ping, gigue, téléchargement et envoi.

Serveurs : ceux du test de débit public de Cloudflare (speed.cloudflare.com), présents dans des centaines de
villes ; le plus proche répond automatiquement. Comme speedtest.net, le débit est mesuré sur plusieurs connexions
en parallèle (une seule ne remplit pas une fibre) et les premières secondes, pendant lesquelles les connexions
accélèrent, ne comptent pas.

Attention : sur une connexion très rapide, un test consomme beaucoup de données (≈ 1 Go sur une fibre 1 Gb/s),
comme speedtest.net.
"""

from __future__ import annotations

import http.client
import logging
import os
import socket
import ssl
import statistics
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from app.utils.download import USER_AGENT
from app.i18n import decimal, tr

log = logging.getLogger(__name__)

HOST = "speed.cloudflare.com"
DOWN_PATH = "/__down?bytes=25000000"     # 25 Mo par requête, redemandés tant que la mesure dure
UP_PATH = "/__up"
UP_BYTES = 4_000_000                    # par requête d'envoi
STREAMS = 6                             # connexions en parallèle
DURATION = 10.0                         # secondes de mesure, par sens
WARMUP = 1.5                            # secondes ignorées au début (montée en vitesse des connexions)
SAMPLE = 0.2                            # intervalle des mesures intermédiaires
PING_COUNT = 10
TIMEOUT = 10

# Codes des centres Cloudflare (codes d'aéroport) les plus probables pour nos utilisateurs.
CITIES = {
    "AMS": tr("Amsterdam"), "ARN": tr("Stockholm"), "ATH": tr("Athènes"), "BCN": tr("Barcelone"),
    "BRU": tr("Bruxelles"), "BUD": tr("Budapest"), "CDG": tr("Paris"), "CPH": tr("Copenhague"), "DUB": tr("Dublin"),
    "DUS": tr("Düsseldorf"), "FCO": tr("Rome"), "FRA": tr("Francfort"), "GVA": tr("Genève"), "HAM": tr("Hambourg"),
    "HEL": "Helsinki", "LHR": tr("Londres"), "LIS": tr("Lisbonne"), "LUX": tr("Luxembourg"), "LYS": tr("Lyon"),
    "MAD": "Madrid", "MAN": "Manchester", "MRS": tr("Marseille"), "MUC": tr("Munich"), "MXP": tr("Milan"),
    "OSL": "Oslo", "PRG": tr("Prague"), "TLS": "Toulouse", "VIE": tr("Vienne"), "WAW": tr("Varsovie"),
    "ZRH": tr("Zurich"), "YUL": tr("Montréal"), "YYZ": "Toronto", "BOD": tr("Bordeaux"), "NCE": tr("Nice"),
    "SXB": tr("Strasbourg"), "LIL": "Lille", "NTE": "Nantes", "RUN": tr("La Réunion"), "ALG": tr("Alger"),
    "CMN": "Casablanca", "TUN": tr("Tunis"), "DKR": "Dakar",
}

PHASES = ("ping", "download", "upload")


class Cancelled(Exception):
    """Test arrêté par l'utilisateur."""


@dataclass
class SpeedResult:
    internet: bool = False
    dns_ok: bool = True
    server: str = ""
    ping_ms: float | None = None
    jitter_ms: float | None = None
    loaded_ping_ms: float | None = None      # temps de réponse pendant le téléchargement (connexion chargée)
    download_mbps: float | None = None
    upload_mbps: float | None = None
    when: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("server", "ping_ms", "jitter_ms", "loaded_ping_ms", "download_mbps",
                                              "upload_mbps", "when")}


# `progress(phase, valeur, avancement)` : phase « server » (texte), « ping » (ms), « download » / « upload »
# (Mb/s en direct, avancement 0→1), « done_<phase> » (résultat de la phase).
Progress = Callable[[str, object, float], None]


def _context() -> ssl.SSLContext:
    return ssl.create_default_context()


def _check(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise Cancelled


def check_dns() -> bool:
    try:
        socket.getaddrinfo("www.microsoft.com", 443)
        return True
    except OSError:
        return False


def server_name() -> str:
    """« Zurich (ZRH) » : centre Cloudflare qui répond au test."""
    try:
        conn = http.client.HTTPSConnection(HOST, timeout=TIMEOUT, context=_context())
        try:
            conn.request("GET", "/cdn-cgi/trace", headers={"User-Agent": USER_AGENT})
            text = conn.getresponse().read().decode("ascii", "replace")
        finally:
            conn.close()
    except OSError:
        return "Cloudflare"
    colo = next((line[5:].strip() for line in text.splitlines() if line.startswith("colo=")), "")
    if not colo:
        return "Cloudflare"
    city = CITIES.get(colo.upper())
    return f"{city} ({colo})" if city else f"Cloudflare {colo}"


def jitter(samples: list[float]) -> float:
    """Gigue comme speedtest.net : écart moyen entre deux mesures successives du ping."""
    if len(samples) < 2:
        return 0.0
    return statistics.fmean(abs(b - a) for a, b in zip(samples, samples[1:]))


def _connect_ms(address: tuple[str, int]) -> float | None:
    start = time.perf_counter()
    try:
        with socket.create_connection(address, timeout=3):
            return (time.perf_counter() - start) * 1000
    except OSError:
        return None


def measure_ping(count: int = PING_COUNT, cancel: threading.Event | None = None,
                 progress: Progress | None = None) -> tuple[float | None, float | None, tuple[str, int] | None]:
    """(ping médian, gigue, adresse du serveur) : temps d'ouverture d'une connexion TCP (≈ ping, sans droits
    administrateur et jamais bloqué par un pare-feu qui refuse le ping ICMP)."""
    try:
        address = socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM)[0][4][:2]
    except OSError:
        return None, None, None
    samples = []
    for i in range(count):
        _check(cancel)
        ms = _connect_ms(address)
        if ms is not None:
            samples.append(ms)
            if progress:
                progress("ping", ms, (i + 1) / count)
    if not samples:
        return None, None, address
    return statistics.median(samples), jitter(samples), address


class _Counter:
    def __init__(self) -> None:
        self.bytes = 0
        self.errors = 0
        self._lock = threading.Lock()

    def add(self, n: int) -> None:
        with self._lock:
            self.bytes += n

    def error(self) -> None:
        with self._lock:
            self.errors += 1


def _download_worker(counter: _Counter, stop: threading.Event) -> None:
    while not stop.is_set():
        conn = http.client.HTTPSConnection(HOST, timeout=TIMEOUT, context=_context())
        try:
            while not stop.is_set():
                conn.request("GET", DOWN_PATH, headers={"User-Agent": USER_AGENT})
                response = conn.getresponse()
                while True:
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    counter.add(len(chunk))
                    if stop.is_set():
                        return
        except (OSError, http.client.HTTPException):
            if stop.is_set():
                return
            counter.error()
            stop.wait(0.3)
        finally:
            conn.close()


_UP_BLOCK = os.urandom(64 * 1024)        # données aléatoires : rien de compressible en chemin


def _upload_worker(counter: _Counter, stop: threading.Event) -> None:
    while not stop.is_set():
        conn = http.client.HTTPSConnection(HOST, timeout=TIMEOUT, context=_context())
        try:
            while not stop.is_set():
                conn.putrequest("POST", UP_PATH)
                conn.putheader("User-Agent", USER_AGENT)
                conn.putheader("Content-Type", "application/octet-stream")
                conn.putheader("Content-Length", str(UP_BYTES))
                conn.endheaders()
                sent = 0
                while sent < UP_BYTES:
                    block = _UP_BLOCK[:min(len(_UP_BLOCK), UP_BYTES - sent)]
                    conn.send(block)          # rend la main une fois les données confiées au réseau
                    sent += len(block)
                    counter.add(len(block))
                    if stop.is_set():
                        return
                conn.getresponse().read()
        except (OSError, http.client.HTTPException):
            if stop.is_set():
                return
            counter.error()
            stop.wait(0.3)
        finally:
            conn.close()


def measure_throughput(direction: str, cancel: threading.Event | None = None, progress: Progress | None = None,
                       duration: float = DURATION, warmup: float = WARMUP, streams: int = STREAMS,
                       worker: Callable[[_Counter, threading.Event], None] | None = None,
                       on_tick: Callable[[], None] | None = None) -> float | None:
    """Débit en Mb/s dans le sens `direction` (« download » ou « upload »)."""
    worker = worker or (_download_worker if direction == "download" else _upload_worker)
    counter, stop = _Counter(), threading.Event()
    threads = [threading.Thread(target=worker, args=(counter, stop), daemon=True, name=f"speedtest-{direction}")
               for _ in range(streams)]
    for thread in threads:
        thread.start()
    start = time.perf_counter()
    base: tuple[float, int] | None = None
    window: list[tuple[float, int]] = [(start, 0)]
    try:
        while True:
            time.sleep(SAMPLE)
            _check(cancel)
            now, total = time.perf_counter(), counter.bytes
            elapsed = now - start
            if base is None and elapsed >= warmup:
                base = (now, total)
            window.append((now, total))
            while len(window) > 2 and now - window[0][0] > 1.0:    # vitesse instantanée : dernière seconde
                window.pop(0)
            t0, b0 = window[0]
            live = (total - b0) * 8 / max(now - t0, 1e-3) / 1e6
            if progress:
                progress(direction, live, min(1.0, elapsed / duration))
            if on_tick:
                on_tick()
            if elapsed >= duration:
                break
    finally:
        stop.set()
    if base is None or now <= base[0] or total <= base[1]:
        log.info("Test de débit (%s) : aucune donnée (%d erreur(s))", direction, counter.errors)
        return None
    return (total - base[1]) * 8 / (now - base[0]) / 1e6


def run_speedtest(progress: Progress | None = None, cancel: threading.Event | None = None) -> SpeedResult:
    def report(phase: str, value: object, fraction: float = 1.0) -> None:
        if progress:
            progress(phase, value, fraction)

    result = SpeedResult()
    report("server", tr("Recherche du serveur le plus proche…"))
    ping, jit, address = measure_ping(cancel=cancel, progress=progress)
    if ping is None:
        result.dns_ok = check_dns()
        return result
    result.internet, result.ping_ms, result.jitter_ms = True, ping, jit
    result.server = server_name()
    report("server", result.server)
    report("done_ping", ping)
    report("done_jitter", jit)

    # Temps de réponse pendant le téléchargement : une connexion qui « s'effondre » quand elle est chargée
    # (box saturée, bufferbloat) fait saccader les appels vidéo et les jeux même avec un bon débit.
    loaded: list[float] = []
    last_probe = [0.0]

    def probe() -> None:
        now = time.monotonic()
        if address and now - last_probe[0] >= 1.0 and now - started >= WARMUP:
            last_probe[0] = now
            threading.Thread(target=lambda: _append(loaded, _connect_ms(address)), daemon=True).start()

    started = time.monotonic()
    result.download_mbps = measure_throughput("download", cancel, progress, on_tick=probe)
    result.loaded_ping_ms = statistics.median(loaded) if loaded else None
    report("done_download", result.download_mbps)
    result.upload_mbps = measure_throughput("upload", cancel, progress)
    report("done_upload", result.upload_mbps)
    log.info("Test de débit : ping %.0f ms, ↓ %s Mb/s, ↑ %s Mb/s (%s)", ping,
             _fmt(result.download_mbps), _fmt(result.upload_mbps), result.server)
    return result


def _append(values: list[float], value: float | None) -> None:
    if value is not None:
        values.append(value)


def _fmt(mbps: float | None) -> str:
    return "?" if mbps is None else f"{mbps:.1f}"


def format_speed(mbps: float | None) -> str:
    if mbps is None:
        return "—"
    if mbps >= 100:
        text = f"{mbps:.0f}"
    elif mbps >= 10:
        text = f"{mbps:.1f}"
    else:
        text = f"{mbps:.2f}"
    return decimal(text)


def verdict(result: SpeedResult) -> list[tuple[str, str]]:
    """(niveau, texte) en français simple."""
    if not result.internet:
        if not result.dns_ok:
            return [("warn", tr("Pas d'accès à Internet. Vérifiez le Wi-Fi ou le câble, puis redémarrez la box. Si le "
                             "problème continue, essayez « Réinitialiser le réseau » dans Outils."))]
        return [("warn", tr("Le serveur de test ne répond pas. Un pare-feu ou le réseau (école, entreprise) bloque "
                         "peut-être la connexion."))]
    lines = []
    ping = result.ping_ms or 0
    if ping < 30:
        lines.append(("ok", tr("Ping excellent ({ping:.0f} ms) : parfait pour les jeux en ligne et les appels "
                               "vidéo.", ping=ping)))
    elif ping < 80:
        lines.append(("ok", tr("Ping correct ({ping:.0f} ms).", ping=ping)))
    else:
        lines.append(("warn", tr("Ping élevé ({ping:.0f} ms) : les jeux en ligne et les appels vidéo risquent de "
                                 "saccader. Rapprochez-vous de la box ou utilisez un câble.",
                                 ping=ping)))
    if result.jitter_ms is not None and result.jitter_ms > 30:
        lines.append(("warn", tr("Connexion instable (gigue de {jitter_ms:.0f} ms) : souvent un Wi-Fi faible ou "
                                 "encombré.", jitter_ms=result.jitter_ms)))
    if result.loaded_ping_ms is not None and result.loaded_ping_ms - ping > 100:
        lines.append(("warn", tr("Le ping monte à {loaded_ping_ms:.0f} ms quand la connexion est utilisée : un "
                                 "téléchargement en cours fera saccader les appels et les jeux.",
                                 loaded_ping_ms=result.loaded_ping_ms)))
    down = result.download_mbps
    if down is None:
        lines.append(("info", tr("Téléchargement non mesuré (serveur de test injoignable).")))
    elif down < 5:
        lines.append(("warn", tr("Téléchargement lent ({speed} Mb/s) : les vidéos HD et les téléchargements seront "
                                 "lents.", speed=format_speed(down))))
    elif down < 30:
        lines.append(("ok", tr("Téléchargement correct ({speed} Mb/s) : suffisant pour les vidéos HD et les appels.",
                               speed=format_speed(down))))
    else:
        lines.append(("ok", tr("Bon téléchargement ({speed} Mb/s) : vidéos 4K et gros téléchargements sans souci.",
                               speed=format_speed(down))))
    up = result.upload_mbps
    if up is None:
        lines.append(("info", tr("Envoi non mesuré (serveur de test injoignable).")))
    elif up < 3:
        lines.append(("warn", tr("Envoi lent ({speed} Mb/s) : les appels vidéo et l'envoi de photos ou de "
                                 "sauvegardes en ligne seront lents.",
                                 speed=format_speed(up))))
    else:
        text = (tr("Envoi correct ({speed} Mb/s) : appels vidéo et envoi de fichiers sans souci.") if up < 20
                else tr("Envoi rapide ({speed} Mb/s) : appels vidéo et envoi de fichiers sans souci."))
        lines.append(("ok", text.format(speed=format_speed(up))))
    return lines
