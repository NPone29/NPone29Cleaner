"""Tests de la déconnexion, sur de faux profils créés dans des dossiers temporaires.

Les vrais comptes du PC ne sont jamais touchés : les variables d'environnement pointent vers `tmp_path`,
et les identifiants Windows, le registre et le gestionnaire de comptes Microsoft sont remplacés.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core import logout
from app.core.logout import (LogoutOptions, LogoutResult, LogoutTarget, ProcessMatch, build_targets,
                             chromium_step, electron_step, firefox_step, logout_target, remove_path,
                             strip_steam_connect_cache)
from app.utils import credentials
from app.utils.credentials import StoredCredential


@pytest.fixture(autouse=True)
def fake_home(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setattr(logout, "_steam_dir", lambda: None)
    monkeypatch.setattr(credentials, "list_credentials", lambda: [])
    monkeypatch.setattr(logout, "wam_sign_out", lambda _ids: (0, ""))
    monkeypatch.setattr(logout, "steam_registry_logout", lambda: None)
    monkeypatch.setattr(logout, "find_processes", lambda _m: [])
    return tmp_path


def _touch(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def _web_data(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE token_service (service TEXT, encrypted_token BLOB)")
    con.execute("CREATE TABLE autofill (name TEXT)")
    con.execute("INSERT INTO token_service VALUES ('AccountId-1', x'00')")
    con.execute("INSERT INTO autofill VALUES ('garder')")
    con.commit()
    con.close()
    return path


def test_chromium_removes_session_keeps_history_and_passwords(fake_home):
    user_data = fake_home / "Local" / "Google" / "Chrome" / "User Data"
    for profile in ("Default", "Profile 1"):
        _touch(user_data / profile / "Network" / "Cookies")
        _touch(user_data / profile / "Local Storage" / "leveldb" / "000003.log")
        _touch(user_data / profile / "History")
        _touch(user_data / profile / "Bookmarks")
        _touch(user_data / profile / "Login Data")
        _web_data(user_data / profile / "Web Data")
    _touch(user_data / "Local State")

    result = LogoutResult("chrome")
    chromium_step(lambda: user_data, "Chrome")(LogoutOptions(), result)

    assert result.ok, result.errors
    for profile in ("Default", "Profile 1"):
        assert not (user_data / profile / "Network" / "Cookies").exists()
        assert not (user_data / profile / "Local Storage").exists()
        assert (user_data / profile / "History").exists()
        assert (user_data / profile / "Bookmarks").exists()
        assert (user_data / profile / "Login Data").exists()
        con = sqlite3.connect(user_data / profile / "Web Data")
        assert con.execute("SELECT COUNT(*) FROM token_service").fetchone() == (0,)
        assert con.execute("SELECT COUNT(*) FROM autofill").fetchone() == (1,)
        con.close()
    assert (user_data / "Local State").exists()


def test_chromium_can_remove_passwords(fake_home):
    user_data = fake_home / "chrome"
    _touch(user_data / "Default" / "Login Data")
    _touch(user_data / "Default" / "Login Data For Account")
    chromium_step(lambda: user_data, "Chrome")(LogoutOptions(keep_passwords=False), LogoutResult("chrome"))
    assert not (user_data / "Default" / "Login Data").exists()
    assert not (user_data / "Default" / "Login Data For Account").exists()


def test_firefox_keeps_passwords_by_default(fake_home):
    profile = fake_home / "Roaming" / "Mozilla" / "Firefox" / "Profiles" / "abc.default-release"
    _touch(profile / "cookies.sqlite")
    _touch(profile / "signedInUser.json")
    _touch(profile / "logins.json")
    _touch(profile / "places.sqlite")
    firefox_step(LogoutOptions(), LogoutResult("firefox"))
    assert not (profile / "cookies.sqlite").exists()
    assert not (profile / "signedInUser.json").exists()
    assert (profile / "logins.json").exists()
    assert (profile / "places.sqlite").exists()


def test_electron_app_session_removed(fake_home):
    discord = fake_home / "Roaming" / "discord"
    _touch(discord / "Local Storage" / "leveldb" / "CURRENT")
    _touch(discord / "settings.json")
    result = LogoutResult("discord")
    electron_step(lambda: [discord], "Discord")(LogoutOptions(), result)
    assert not (discord / "Local Storage").exists()
    assert (discord / "settings.json").exists()
    assert result.done


def test_vscode_secrets_removed_settings_kept(fake_home):
    storage = fake_home / "Roaming" / "Code" / "User" / "globalStorage"
    storage.mkdir(parents=True)
    con = sqlite3.connect(storage / "state.vscdb")
    con.execute("CREATE TABLE ItemTable (key TEXT, value BLOB)")
    con.executemany("INSERT INTO ItemTable VALUES (?, ?)",
                    [('secret://{"extensionId":"vscode.github-authentication","key":"github.auth"}', "jeton"),
                     ("workbench.colorTheme", "Dark")])
    con.commit()
    con.close()
    result = LogoutResult("vscode")
    logout.vscode_step(LogoutOptions(), result)
    con = sqlite3.connect(storage / "state.vscdb")
    assert [r[0] for r in con.execute("SELECT key FROM ItemTable")] == ["workbench.colorTheme"]
    con.close()
    assert result.ok


def test_steam_connect_cache_stripped(tmp_path):
    config = tmp_path / "config.vdf"
    config.write_text('"InstallConfigStore"\n{\n\t"Software"\n\t{\n\t\t"Valve"\n\t\t{\n\t\t\t"Steam"\n\t\t\t{\n'
                      '\t\t\t\t"ConnectCache"\n\t\t\t\t{\n\t\t\t\t\t"abc"\t\t"jeton"\n\t\t\t\t}\n'
                      '\t\t\t\t"AutoUpdateWindowEnabled"\t\t"0"\n\t\t\t}\n\t\t}\n\t}\n}\n')
    assert strip_steam_connect_cache(config)
    text = config.read_text()
    assert "ConnectCache" not in text and "jeton" not in text
    assert "AutoUpdateWindowEnabled" in text
    assert text.count("{") == text.count("}")
    assert not strip_steam_connect_cache(config)


def test_claude_code_credentials_removed(fake_home):
    creds = _touch(fake_home / "home" / ".claude" / ".credentials.json")
    settings = _touch(fake_home / "home" / ".claude" / "settings.json")
    result = LogoutResult("claude_code")
    logout.claude_code_step(LogoutOptions(), result)
    assert not creds.exists() and settings.exists()
    assert result.ok and result.done


def test_claude_code_forgets_account_keeps_settings(fake_home):
    import json

    config = fake_home / "home" / ".claude.json"
    _touch(config, json.dumps({"oauthAccount": {"emailAddress": "a@b.c"}, "projects": {"x": 1}}))
    result = LogoutResult("claude_code")
    logout.claude_code_step(LogoutOptions(), result)
    data = json.loads(config.read_text(encoding="utf-8"))
    assert "oauthAccount" not in data and data["projects"] == {"x": 1}
    assert result.ok and result.done


def test_claude_code_processes_are_closed():
    target = next(t for t in build_targets() if t.id == "claude_code")
    native, npm = target.processes
    assert logout._match("claude.exe", r"C:\Users\u\.local\bin\claude.exe", native)
    assert logout._match("claude.exe", r"C:\Users\u\AppData\Local\Microsoft\WinGet\Links\claude.exe", native)
    assert not logout._match("claude.exe", r"C:\Program Files\WindowsApps\Claude_1.0_x64__pzs8sxrjxfjjc\app\claude.exe",
                             native)
    assert logout._match("node.exe", r"C:\Program Files\nodejs\node.exe", npm,
                         ["node", r"C:\Users\u\AppData\Roaming\npm\node_modules\@anthropic-ai\claude-code\cli.js"])
    assert not logout._match("node.exe", r"C:\Program Files\nodejs\node.exe", npm, ["node", "server.js"])
    assert not logout._match("node.exe", r"C:\Program Files\nodejs\node.exe", npm, None)


def test_process_match_ignores_claude_code():
    desktop = ProcessMatch("claude.exe", ("\\windowsapps\\claude_", "\\anthropicclaude\\"))
    assert logout._match("claude.exe", r"C:\Program Files\WindowsApps\Claude_1.0_x64__pzs8sxrjxfjjc\app\claude.exe",
                         desktop)
    assert logout._match("Claude.exe", r"C:\Users\u\AppData\Local\AnthropicClaude\app-1.0\claude.exe", desktop)
    assert not logout._match("claude.exe", r"C:\Users\u\AppData\Local\Microsoft\WinGet\Links\claude.exe", desktop)
    assert not logout._match("claude.exe", None, desktop)      # emplacement inconnu : on ne ferme pas
    assert logout._match("CHROME.EXE", None, ProcessMatch("chrome.exe"))


def test_credential_patterns():
    creds = [StoredCredential(t, 1) for t in (
        "git:https://github.com", "git:https://NPone29@github.com", "LegacyGeneric:target=MicrosoftOffice16_Data:x",
        "Microsoft_OneDrive_Cookies_v2_Business1_https://x.sharepoint.com/", "git:https://gitlab.com")]
    github = credentials.matching(creds, ("git:https://github.com*", "git:https://*@github.com*"))
    assert [c.target for c in github] == ["git:https://github.com", "git:https://NPone29@github.com"]
    office = credentials.matching(creds, ("MicrosoftOffice1*",))
    assert [c.target for c in office] == ["LegacyGeneric:target=MicrosoftOffice16_Data:x"]


def test_failed_step_does_not_stop_the_others():
    calls = []

    def broken(_o, _r):
        raise RuntimeError("boum")

    target = LogoutTarget("t", "Test", "Applications", "", (), (broken, lambda o, r: calls.append(1)), lambda: True)
    result = logout_target(target, LogoutOptions())
    assert calls == [1]
    assert not result.ok and "boum" in result.errors[0]


def test_remove_path_does_not_follow_links(tmp_path):
    outside = _touch(tmp_path / "outside" / "important.txt")
    folder = tmp_path / "app" / "Local Storage"
    folder.mkdir(parents=True)
    link = folder / "lien"
    try:
        link.symlink_to(outside.parent, target_is_directory=True)
    except OSError:
        pytest.skip("création de lien symbolique non autorisée")
    assert remove_path(folder)
    assert outside.exists()


def test_build_targets_detects_only_installed(fake_home):
    _touch(fake_home / "Roaming" / "discord" / "settings.json")
    ids = {t.id for t in build_targets() if t.detect()}
    assert "discord" in ids
    assert "chrome" not in ids and "steam" not in ids and "claude_code" not in ids


def test_windows_accounts_tokens_erased_package_kept(fake_home):
    broker = fake_home / "Local" / "Packages" / "Microsoft.AAD.BrokerPlugin_cw5n1h2txyewy"
    _touch(broker / "AC" / "TokenBroker" / "Accounts" / "abc.tbacct")
    _touch(broker / "LocalState" / "u_123" / "account.dat")
    _touch(broker / "Settings" / "settings.dat")
    _touch(fake_home / "Local" / "Microsoft" / "TokenBroker" / "Cache" / "x.tbres")
    result = LogoutResult("windows_accounts")
    logout.windows_accounts_step(LogoutOptions(), result)
    assert result.ok and result.done
    assert not any((broker / "AC" / "TokenBroker" / "Accounts").iterdir())
    assert not any((broker / "LocalState").iterdir())
    assert not any((fake_home / "Local" / "Microsoft" / "TokenBroker" / "Cache").iterdir())
    assert (broker / "Settings" / "settings.dat").exists()


def test_windows_accounts_unchecked_and_confirmed():
    target = next(t for t in build_targets() if t.id == "windows_accounts")
    assert not target.default_checked and target.confirm
    assert all(t.default_checked and not t.confirm for t in build_targets() if t.id != "windows_accounts")
