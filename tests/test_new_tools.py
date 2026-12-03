"""Tests des nouveaux outils : santé du matériel, diagnostic, doublons, réseau, confidentialité, « Je quitte le PC »."""

from __future__ import annotations

import os
import sqlite3
import time
from datetime import timedelta
from pathlib import Path

import pytest

from app.core import diagnostic, duplicates, health, leave, network, privacy
from app.core.diagnostic import ProcessUsage


# --------------------------------------------------------------------------- santé du matériel

BATTERY_XML = """<?xml version="1.0" encoding="utf-8"?>
<BatteryReport xmlns="http://schemas.microsoft.com/battery/2012">
  <Batteries>
    <Battery>
      <Id>DELL 1234</Id>
      <DesignCapacity>54000</DesignCapacity>
      <FullChargeCapacity>41580</FullChargeCapacity>
      <CycleCount>312</CycleCount>
    </Battery>
  </Batteries>
</BatteryReport>"""


def test_battery_report_parsed():
    [battery] = health.parse_battery_report(BATTERY_XML)
    assert battery.design_mwh == 54000 and battery.full_mwh == 41580 and battery.cycles == 312
    assert round(battery.percent) == 77
    assert health.battery_verdict(battery)[0] == "info"


def test_battery_verdict_levels():
    assert health.battery_verdict(health.BatteryHealth(50000, 48000))[0] == "ok"
    assert health.battery_verdict(health.BatteryHealth(50000, 20000))[0] == "warn"
    assert health.parse_battery_report("pas du xml") == []


def test_disk_reliability_parsed():
    rel = health.parse_reliability('{"DeviceId":"0","Wear":93,"Temperature":31,"PowerOnHours":12000,'
                                   '"ReadErrorsUncorrected":0,"WriteErrorsUncorrected":null}')
    disk = rel["0"]
    assert disk.wear == 93 and disk.power_on_hours == 12000
    advice = health.reliability_advice(disk, "SSD NVMe")
    assert advice[0][0] == "warn"
    assert any("Usure" in label for label, _v in health.reliability_specs(disk, "SSD NVMe"))
    assert health.parse_reliability("") == {}


# --------------------------------------------------------------------------- diagnostic

def test_processes_grouped_by_friendly_name():
    groups = diagnostic.group_processes([("chrome.exe", 5, 100), ("chrome.exe", 3, 50), ("steam.exe", 1, 10),
                                         ("steamwebhelper.exe", 1, 20), ("System Idle Process", 90, 0)])
    by_name = {g.name: g for g in groups}
    assert by_name["Google Chrome"].cpu == 8 and by_name["Google Chrome"].count == 2
    assert by_name["Steam"].memory == 30
    assert "System Idle Process" not in by_name


def test_diagnostic_checks():
    procs = [ProcessUsage("Google Chrome", 60, 3 * 1024 ** 3)]
    assert diagnostic.check_cpu(92, procs).level == "warn"
    assert "Google Chrome" in diagnostic.check_cpu(92, procs).detail
    assert diagnostic.check_cpu(10, procs).level == "ok"
    assert diagnostic.check_memory(90, 4 * 1024 ** 3, procs).level == "warn"
    assert diagnostic.check_disk_space(5, 100).action == ("Nettoyer", "page:cleaner")
    assert diagnostic.check_startup(12).level == "warn"
    assert diagnostic.check_power_plan(diagnostic.POWER_SAVER).action[1] == "power_balanced"
    assert diagnostic.check_power_plan(diagnostic.BALANCED).level == "ok"
    assert diagnostic.check_uptime(timedelta(days=9)).level == "warn"
    assert diagnostic.check_disks([("WD", "SSD", 0, 95)]).level == "warn"
    assert diagnostic.check_disks([("Seagate", "Disque dur (HDD)", 0, None)]).level == "info"
    assert diagnostic.check_disks([("WD", "SSD", 0, 3)]).level == "ok"


# --------------------------------------------------------------------------- doublons

def _write(path: Path, data: bytes, age: float = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if age:
        t = time.time() - age
        os.utime(path, (t, t))
    return path


def test_duplicates_found_by_content(tmp_path):
    big = os.urandom(200 * 1024)
    original = _write(tmp_path / "photos" / "vacances.jpg", big, age=1000)
    copy = _write(tmp_path / "Téléchargements" / "vacances (1).jpg", big)
    # Même taille, même début, fin différente : pas un doublon.
    _write(tmp_path / "autre.jpg", big[:-1] + bytes([big[-1] ^ 1]))
    _write(tmp_path / "petit.txt", b"x")
    _write(tmp_path / "petit2.txt", b"x")

    groups = duplicates.find_duplicates(str(tmp_path), min_size=1024)
    assert len(groups) == 1
    group = groups[0]
    assert [f.path for f in group.files] == [str(original), str(copy)]
    assert group.wasted == len(big)
    assert [f.path for f in duplicates.copies_to_remove(group)] == [str(copy)]


def test_small_duplicates_compared_entirely(tmp_path):
    _write(tmp_path / "a.bin", b"abc" * 1000)
    _write(tmp_path / "b.bin", b"abc" * 1000)
    groups = duplicates.find_duplicates(str(tmp_path), min_size=1)
    assert len(groups) == 1 and len(groups[0].files) == 2


def test_online_only_files_are_never_opened(tmp_path, monkeypatch):
    # Régression : lire un fichier OneDrive « en ligne uniquement » forçait son téléchargement, et la lecture
    # bloquée empêchait d'arrêter la recherche.
    import ctypes

    data = os.urandom(4096)
    local_a = _write(tmp_path / "a.bin", data)
    local_b = _write(tmp_path / "b.bin", data)
    cloud_a = _write(tmp_path / "cloud" / "a.bin", data)
    cloud_b = _write(tmp_path / "cloud" / "b.bin", data)
    for path in (cloud_a, cloud_b):
        assert ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x1000)   # FILE_ATTRIBUTE_OFFLINE
    opened = []
    real_open = open
    monkeypatch.setattr("builtins.open", lambda p, *a, **k: opened.append(str(p)) or real_open(p, *a, **k))

    counters: dict[str, int] = {}
    groups = duplicates.find_duplicates(str(tmp_path), min_size=1, counters=counters)

    assert counters == {"cloud": 2}
    assert [sorted(f.path for f in g.files) for g in groups] == [sorted([str(local_a), str(local_b)])]
    assert str(cloud_a) not in opened and str(cloud_b) not in opened


def test_cancel_stops_the_search(tmp_path):
    import threading

    for i in range(3):
        _write(tmp_path / f"{i}.bin", b"same" * 1000)
    cancel = threading.Event()
    cancel.set()
    assert duplicates.find_duplicates(str(tmp_path), min_size=1, cancel=cancel) == []


# --------------------------------------------------------------------------- réseau

WIFI_XML = """<?xml version="1.0"?>
<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">
  <name>Maison</name>
  <SSIDConfig><SSID><name>Maison_5G</name></SSID></SSIDConfig>
  <MSM><security>
    <authEncryption><authentication>WPA2PSK</authentication><encryption>AES</encryption></authEncryption>
    <sharedKey><keyType>passPhrase</keyType><protected>false</protected><keyMaterial>mot;de:passe</keyMaterial></sharedKey>
  </security></MSM>
</WLANProfile>"""


def test_wifi_profile_parsed_and_qr_payload_escaped():
    profile = network.parse_profile_xml(WIFI_XML)
    assert profile.name == "Maison" and profile.ssid == "Maison_5G" and profile.password == "mot;de:passe"
    assert network.security_label(profile.security) == "WPA2"
    assert network.wifi_qr_payload(profile) == r"WIFI:T:WPA;S:Maison_5G;P:mot\;de\:passe;;"


def test_wifi_protected_key_not_shown():
    xml = WIFI_XML.replace("<protected>false</protected>", "<protected>true</protected>")
    assert network.parse_profile_xml(xml).password is None




# --------------------------------------------------------------------------- confidentialité

def test_privacy_state_and_apply_with_fake_registry():
    registry: dict = {}
    reader = lambda v: registry.get((v.path, v.name))          # noqa: E731
    writer = lambda v, data: registry.__setitem__((v.path, v.name), data)  # noqa: E731
    setting = next(s for s in privacy.SETTINGS if s.id == "web_search")
    assert not privacy.is_private(setting, reader)              # valeurs absentes = réglage d'origine
    privacy.apply(setting, True, writer)
    assert privacy.is_private(setting, reader)
    privacy.apply(setting, False, writer)
    assert all(v is None for v in registry.values())            # retour à l'origine : valeurs retirées
    assert not privacy.is_private(setting, reader)


def test_every_privacy_setting_has_distinct_private_value():
    for setting in privacy.SETTINGS:
        assert setting.values
        for value in setting.values:
            assert value.private != value.default, setting.id


# --------------------------------------------------------------------------- « Je quitte le PC »

def test_leave_clears_history_keeps_bookmarks(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setattr(leave.logout, "close_processes", lambda _m: [])
    profile = tmp_path / "Local" / "Google" / "Chrome" / "User Data" / "Default"
    for name in ("History", "Visited Links", "Bookmarks"):
        _write(profile / name, b"x")
    ff = tmp_path / "Roaming" / "Mozilla" / "Firefox" / "Profiles" / "p.default"
    ff.mkdir(parents=True)
    con = sqlite3.connect(ff / "places.sqlite")
    con.execute("CREATE TABLE moz_historyvisits (id INTEGER)")
    con.execute("CREATE TABLE moz_bookmarks (id INTEGER)")
    con.execute("INSERT INTO moz_historyvisits VALUES (1)")
    con.execute("INSERT INTO moz_bookmarks VALUES (1)")
    con.commit()
    con.close()

    report = leave.clear_browser_history()
    assert report.ok, report.detail
    assert not (profile / "History").exists() and not (profile / "Visited Links").exists()
    assert (profile / "Bookmarks").exists()
    con = sqlite3.connect(ff / "places.sqlite")
    assert con.execute("SELECT COUNT(*) FROM moz_historyvisits").fetchone() == (0,)
    assert con.execute("SELECT COUNT(*) FROM moz_bookmarks").fetchone() == (1,)
    con.close()


def test_run_leave_runs_only_checked_steps(monkeypatch):
    calls = []
    for name in ("clear_browser_history", "clear_recent_files", "clear_clipboard", "empty_recycle_bin"):
        monkeypatch.setattr(leave, name, lambda n=name: calls.append(n) or leave.StepReport(n, True))
    reports = leave.run_leave(leave.LeaveOptions(history=True, recent=False, clipboard=True, recycle_bin=False))
    assert calls == ["clear_browser_history", "clear_clipboard"]
    assert all(r.ok for r in reports)


def test_finish_none_does_nothing(monkeypatch):
    monkeypatch.setattr(leave, "lock_pc", lambda: pytest.fail("ne doit pas verrouiller"))
    monkeypatch.setattr(leave, "sign_out_windows", lambda: pytest.fail("ne doit pas fermer la session"))
    assert leave.finish("none")
