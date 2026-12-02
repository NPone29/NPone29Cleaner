"""Test de débit : calculs (sans réseau, avec un faux serveur), cadran et conseils."""

import threading
import time

import pytest

from app.core import speedtest
from app.core.speedtest import SpeedResult, format_speed, jitter, measure_throughput, verdict
from app.ui.speedgauge import fraction


def _fake_worker(rate_bytes_per_s: float):
    """Fournit des données à débit constant, comme une connexion réelle."""
    def worker(counter, stop: threading.Event):
        last = time.perf_counter()
        while not stop.wait(0.01):          # temps réellement écoulé (attente imprécise sous Windows)
            now = time.perf_counter()
            counter.add(int(rate_bytes_per_s * (now - last)))
            last = now
    return worker


def test_throughput_ignores_warmup_and_counts_all_streams():
    # 4 connexions × 2,5 Mo/s = 10 Mo/s = 80 Mb/s
    mbps = measure_throughput("download", duration=1.2, warmup=0.4, streams=4,
                              worker=_fake_worker(2_500_000))
    assert mbps == pytest.approx(80, rel=0.2)


def test_throughput_reports_live_speed():
    seen = []
    measure_throughput("upload", duration=0.8, warmup=0.2, streams=2, worker=_fake_worker(1_000_000),
                       progress=lambda phase, value, frac: seen.append((phase, value, frac)))
    assert seen and all(phase == "upload" for phase, _v, _f in seen)
    assert seen[-1][2] == pytest.approx(1.0)
    assert seen[-1][1] == pytest.approx(16, rel=0.3)


def test_no_data_gives_none():
    assert measure_throughput("download", duration=0.5, warmup=0.1, streams=2,
                              worker=lambda counter, stop: stop.wait()) is None


def test_cancel_stops_quickly():
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    start = time.monotonic()
    with pytest.raises(speedtest.Cancelled):
        measure_throughput("download", cancel=cancel, duration=10, worker=_fake_worker(1_000_000))
    assert time.monotonic() - start < 2


def test_jitter_is_mean_difference_between_pings():
    assert jitter([10, 14, 12, 12]) == pytest.approx(2.0)
    assert jitter([15]) == 0.0


def test_gauge_scale_is_monotonic_and_bounded():
    values = [0, 1, 5, 7, 10, 30, 50, 99, 100, 300, 500, 999, 1000, 5000]
    positions = [fraction(v) for v in values]
    assert positions == sorted(positions)
    assert fraction(0) == 0 and fraction(1000) == 1 and fraction(5000) == 1
    assert fraction(100) == pytest.approx(4 / 7)


def test_format_speed_uses_french_decimal_comma():
    assert format_speed(82.49) == "82,5"
    assert format_speed(131.5) == "132"     # arrondi
    assert format_speed(3.456) == "3,46"
    assert format_speed(None) == "—"


def test_verdicts():
    offline = SpeedResult(internet=False, dns_ok=False)
    assert verdict(offline)[0][0] == "warn"
    good = SpeedResult(internet=True, ping_ms=12, jitter_ms=2, loaded_ping_ms=30, download_mbps=300,
                       upload_mbps=50)
    assert all(level == "ok" for level, _t in verdict(good))
    slow = SpeedResult(internet=True, ping_ms=180, jitter_ms=45, loaded_ping_ms=400, download_mbps=2,
                       upload_mbps=1)
    assert [lv for lv, _t in verdict(slow)] == ["warn"] * 5
