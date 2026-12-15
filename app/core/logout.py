"""Déconnexion des comptes choisis parmi ceux enregistrés sur ce PC (navigateurs, Microsoft 365, Discord, Steam…).

Chaque application est décrite par une `LogoutTarget` : les programmes à fermer, puis les étapes qui
effacent ce qui garde la session ouverte (cookies, jetons, identifiants Windows). Tout se passe sur ce PC :
les sessions ouvertes sur d'autres appareils ne sont pas touchées.

Ce qui n'est jamais effacé : historique, favoris, documents, paramètres, jeux, extensions. Les mots de passe
enregistrés dans les navigateurs sont gardés, sauf si l'utilisateur demande le contraire.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from app.utils import credentials
from app.utils.system import CREATE_NO_WINDOW, run_powershell
from app.i18n import tr

log = logging.getLogger(__name__)

# Client Microsoft 365 (Office) et Microsoft Teams, auprès du gestionnaire de comptes de Windows (WAM).
OFFICE_CLIENT_ID = "d3590ed6-52b3-4102-aeff-aad2292ab01c"
TEAMS_CLIENT_ID = "1fec8e78-bce4-4aaf-ab1b-5451cc387264"


@dataclass
class LogoutOptions:
    keep_passwords: bool = True      # garder les mots de passe enregistrés dans les navigateurs


@dataclass
class LogoutResult:
    target_id: str
    done: list[str] = field(default_factory=list)       # ce qui a été fait
    errors: list[str] = field(default_factory=list)     # ce qui n'a pas pu l'être

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass(frozen=True)
class ProcessMatch:
    """Programme à fermer : nom de l'exécutable, éventuellement limité à certains dossiers d'installation."""
    name: str
    path_contains: tuple[str, ...] = ()     # vide : n'importe quel emplacement
    cmdline_contains: tuple[str, ...] = ()  # sinon, la ligne de commande doit contenir l'un de ces textes


Step = Callable[[LogoutOptions, LogoutResult], None]


@dataclass
class LogoutTarget:
    id: str
    name: str
    category: str
    description: str
    processes: tuple[ProcessMatch, ...]
    steps: tuple[Step, ...]
    detect: Callable[[], bool]
    note: str = ""          # limite à connaître, affichée sous la description
    default_checked: bool = True
    confirm: str = ""       # si non vide : confirmation supplémentaire, demandée à part, avant de continuer


# --------------------------------------------------------------------------- emplacements

def _local() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")


def _roaming() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")


def _home() -> Path:
    return Path(os.environ.get("USERPROFILE") or Path.home())


def _packages(prefix: str) -> list[Path]:
    """Dossiers de données des applications du Microsoft Store dont le nom commence par `prefix`."""
    root = _local() / "Packages"
    try:
        return sorted(p for p in root.iterdir() if p.is_dir() and p.name.lower().startswith(prefix.lower()))
    except OSError:
        return []


def _chromium_profiles(user_data: Path) -> list[Path]:
    if not user_data.is_dir():
        return []
    try:
        return sorted(p for p in user_data.iterdir() if p.is_dir() and (
            p.name == "Default" or p.name.startswith("Profile ") or p.name == "Guest Profile"))
    except OSError:
        return []


def _firefox_profiles() -> list[Path]:
    root = _roaming() / "Mozilla" / "Firefox" / "Profiles"
    try:
        return sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        return []


def _steam_dir() -> Path | None:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            return Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        return None


def _claude_desktop_dirs() -> list[Path]:
    dirs = [_roaming() / "Claude"]
    dirs += [p / "LocalCache" / "Roaming" / "Claude" for p in _packages("Claude_")]
    return dirs


def _broker_dir() -> Path:
    """Données du gestionnaire de comptes Microsoft de Windows (WAM, « AAD Broker »)."""
    return _local() / "Packages" / "Microsoft.AAD.BrokerPlugin_cw5n1h2txyewy"


def _teams_dirs() -> list[Path]:
    dirs = [p / "LocalCache" / "Microsoft" / "MSTeams" for p in _packages("MSTeams_")]
    return dirs + [_roaming() / "Microsoft" / "Teams"]


# --------------------------------------------------------------------------- suppression de fichiers

def _clear_readonly(func, path, _exc) -> None:
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def remove_path(path: Path) -> bool:
    """Supprime un fichier ou un dossier entier. Ne suit jamais un lien : le lien seul est retiré.

    Renvoie True si le chemin n'existe plus.
    """
    try:
        if path.is_symlink() or (os.name == "nt" and path.is_junction()):
            path.unlink() if path.is_symlink() else os.rmdir(path)
        elif path.is_dir():
            shutil.rmtree(path, onexc=_clear_readonly)
        elif path.exists():
            try:
                path.unlink()
            except PermissionError:
                os.chmod(path, stat.S_IWRITE)
                path.unlink()
    except OSError:
        log.debug("Suppression impossible : %s", path, exc_info=True)
    return not os.path.lexists(path)


def _remove_all(paths: list[Path], result: LogoutResult, what: str) -> int:
    """Supprime les chemins existants ; note un échec dans `result`. Renvoie le nombre de chemins supprimés."""
    present = [p for p in paths if os.path.lexists(p)]
    failed = [p for p in present if not remove_path(p)]
    if failed:
        result.errors.append(tr("{what} : {count} élément(s) en cours d'utilisation, non supprimé(s).", what=what,
                                count=len(failed)))
        log.warning("%s : non supprimés %s", what, failed)
    return len(present) - len(failed)


def _clear_dir_contents(folder: Path, result: LogoutResult, what: str) -> int:
    try:
        children = list(folder.iterdir())
    except OSError:
        return 0
    return _remove_all(children, result, what)


def _sqlite_delete(db: Path, table: str, where: str = "") -> int | None:
    """Supprime des lignes d'une base SQLite si la table existe. None si la base est illisible ou verrouillée."""
    if not db.is_file():
        return 0
    try:
        con = sqlite3.connect(f"file:{db}?mode=rw", uri=True, timeout=5)
    except sqlite3.Error:
        return None
    try:
        exists = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if not exists:
            return 0
        count = con.execute(f"DELETE FROM {table} {where}").rowcount
        con.commit()
        return count
    except sqlite3.Error:
        log.warning("Base %s non modifiée", db, exc_info=True)
        return None
    finally:
        con.close()


# --------------------------------------------------------------------------- étapes

# Ce qui garde une session ouverte dans un navigateur Chromium ou une application Electron.
SESSION_ITEMS = ("Cookies", "Cookies-journal", "Network/Cookies", "Network/Cookies-journal",
                 "Local Storage", "Session Storage", "IndexedDB", "Service Worker")
CHROMIUM_PASSWORDS = ("Login Data", "Login Data-journal", "Login Data For Account", "Login Data For Account-journal")


def chromium_step(user_data: Callable[[], Path], label: str) -> Step:
    """Navigateur Chromium : cookies et stockage des sites de tous les profils, puis compte du navigateur."""

    def step(options: LogoutOptions, result: LogoutResult) -> None:
        profiles = _chromium_profiles(user_data())
        removed = 0
        for profile in profiles:
            items = list(SESSION_ITEMS) + ([] if options.keep_passwords else list(CHROMIUM_PASSWORDS))
            removed += _remove_all([profile / i for i in items], result, f"{label} ({profile.name})")
            # Jetons du compte Google/Microsoft connecté au navigateur lui-même (synchronisation).
            for db in ("Web Data", "Account Web Data"):
                if _sqlite_delete(profile / db, "token_service") is None:
                    result.errors.append(tr("{label} ({name}) : jetons du compte non effacés.", label=label,
                                            name=profile.name))
        if profiles:
            result.done.append(tr("{label} : sites déconnectés ({count} profil(s)).", label=label,
                                  count=len(profiles)))
            if not options.keep_passwords:
                result.done.append(tr("{label} : mots de passe enregistrés supprimés.", label=label))
    return step


def firefox_step(options: LogoutOptions, result: LogoutResult) -> None:
    profiles = _firefox_profiles()
    items = ["cookies.sqlite", "cookies.sqlite-wal", "cookies.sqlite-shm", "webappsstore.sqlite",
             "webappsstore.sqlite-wal", "sessionstore.jsonlz4", "sessionstore-backups", "storage/default",
             "signedInUser.json"]
    if not options.keep_passwords:
        items += ["logins.json", "logins-backup.json", "key4.db"]
    for profile in profiles:
        _remove_all([profile / i for i in items], result, f"Firefox ({profile.name})")
    if profiles:
        result.done.append(tr("Firefox : sites et compte Firefox déconnectés ({count} profil(s)).",
                              count=len(profiles)))


def electron_step(dirs: Callable[[], list[Path]], label: str) -> Step:
    """Application Electron (Discord, Claude, GitHub Desktop…) : cookies et stockage local."""

    def step(_options: LogoutOptions, result: LogoutResult) -> None:
        found = [d for d in dirs() if d.is_dir()]
        for folder in found:
            _remove_all([folder / i for i in SESSION_ITEMS], result, label)
        if found:
            result.done.append(tr("{label} : session effacée.", label=label))
    return step


def credentials_step(patterns: tuple[str, ...], label: str) -> Step:
    def step(_options: LogoutOptions, result: LogoutResult) -> None:
        deleted, failed = credentials.delete_matching(patterns)
        if deleted:
            result.done.append(tr("{label} : {deleted} identifiant(s) Windows supprimé(s).", label=label,
                                  deleted=deleted))
        if failed:
            result.errors.append(tr("{label} : {failed} identifiant(s) Windows non supprimé(s).", label=label,
                                    failed=failed))
    return step


def files_step(paths: Callable[[], list[Path]], label: str, done_text: str) -> Step:
    def step(_options: LogoutOptions, result: LogoutResult) -> None:
        if _remove_all(paths(), result, label):
            result.done.append(done_text)
    return step


WAM_SCRIPT = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$methods = [System.WindowsRuntimeSystemExtensions].GetMethods()
$asTask = $methods | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$asActionTask = $methods | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
function Await($op, [Type]$type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
function AwaitAction($op) { $t = $asActionTask.Invoke($null, @($op)); $t.Wait(-1) | Out-Null }
$null = [Windows.Security.Authentication.Web.Core.WebAuthenticationCoreManager, Windows.Security.Authentication.Web.Core, ContentType = WindowsRuntime]
$null = [Windows.Security.Credentials.WebAccountProvider, Windows.Security.Credentials, ContentType = WindowsRuntime]
$null = [Windows.Security.Authentication.Web.Core.FindAllAccountsResult, Windows.Security.Authentication.Web.Core, ContentType = WindowsRuntime]
$count = 0
foreach ($authority in 'organizations', 'consumers') {
  foreach ($client in @(__CLIENTS__)) {
    try {
      $provider = Await ([Windows.Security.Authentication.Web.Core.WebAuthenticationCoreManager]::FindAccountProviderAsync('https://login.microsoft.com', $authority)) ([Windows.Security.Credentials.WebAccountProvider])
      if (-not $provider) { continue }
      $found = Await ([Windows.Security.Authentication.Web.Core.WebAuthenticationCoreManager]::FindAllAccountsAsync($provider, $client)) ([Windows.Security.Authentication.Web.Core.FindAllAccountsResult])
      foreach ($account in @($found.Accounts)) {
        try { AwaitAction ($account.SignOutAsync($client)); $count++ } catch { Write-Output "ERR $($_.Exception.Message)" }
      }
    } catch { }
  }
}
Write-Output "SIGNED_OUT=$count"
"""


def wam_sign_out(client_ids: tuple[str, ...]) -> tuple[int, str]:
    """Déconnecte les comptes Microsoft utilisés par ces applications auprès de Windows (méthode du script
    officiel de Microsoft « signoutofwamaccounts.ps1 »). Renvoie (nombre de comptes, message d'erreur)."""
    clients = ", ".join(f"'{c}'" for c in client_ids)
    out = run_powershell(WAM_SCRIPT.replace("__CLIENTS__", clients), timeout=90)
    match = re.search(r"SIGNED_OUT=(\d+)", out.stdout)
    if not match:
        return 0, out.output or tr("réponse inattendue de Windows")
    errors = [line[4:] for line in out.stdout.splitlines() if line.startswith("ERR ")]
    return int(match.group(1)), "; ".join(errors)


def wam_step(client_ids: tuple[str, ...], label: str) -> Step:
    def step(_options: LogoutOptions, result: LogoutResult) -> None:
        count, error = wam_sign_out(client_ids)
        if count:
            result.done.append(tr("{label} : {count} compte(s) Microsoft déconnecté(s) de Windows pour cette "
                                  "application.", label=label, count=count))
        if error:
            result.errors.append(tr("{label} : déconnexion auprès de Windows incomplète ({error}).", label=label,
                                    error=error))
    return step


def office_identity_step(_options: LogoutOptions, result: LogoutResult) -> None:
    """Comptes mémorisés par Word, Excel, Outlook… (registre Office\\16.0\\Common\\Identity)."""
    import winreg

    removed = False
    for version in ("16.0", "15.0"):
        path = rf"Software\Microsoft\Office\{version}\Common\Identity"
        try:
            _delete_reg_tree(winreg.HKEY_CURRENT_USER, path)
            removed = True
        except FileNotFoundError:
            continue
        except OSError:
            result.errors.append(tr("Comptes Office {version} : clé du registre non supprimée.", version=version))
    if removed:
        result.done.append(tr("Office : comptes mémorisés effacés."))


def _delete_reg_tree(root, path: str) -> None:
    import winreg

    with winreg.OpenKey(root, path, 0, winreg.KEY_ALL_ACCESS) as key:
        while True:
            try:
                child = winreg.EnumKey(key, 0)
            except OSError:
                break
            _delete_reg_tree(root, rf"{path}\{child}")
    winreg.DeleteKey(root, path)


def steam_registry_logout() -> None:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "AutoLoginUser", 0, winreg.REG_SZ, "")
        winreg.SetValueEx(key, "RememberPassword", 0, winreg.REG_DWORD, 0)


CONNECT_CACHE = re.compile(r'\s*"ConnectCache"\s*\{[^{}]*\}', re.IGNORECASE)


def strip_steam_connect_cache(config: Path) -> bool:
    """Retire de config.vdf le bloc « ConnectCache » (jetons « Se souvenir de moi »). True si modifié."""
    try:
        text = config.read_text(encoding="utf-8", errors="surrogateescape")
    except OSError:
        return False
    new = CONNECT_CACHE.sub("", text)
    if new == text:
        return False
    config.write_text(new, encoding="utf-8", errors="surrogateescape")
    return True


def steam_step(_options: LogoutOptions, result: LogoutResult) -> None:
    steam = _steam_dir()
    try:
        steam_registry_logout()
    except OSError:
        result.errors.append(tr("Steam : connexion automatique non désactivée (registre)."))
    paths = [_local() / "Steam" / "local.vdf", _local() / "Steam" / "htmlcache"]
    if steam:
        paths.append(steam / "config" / "loginusers.vdf")
        try:
            strip_steam_connect_cache(steam / "config" / "config.vdf")
        except OSError:
            result.errors.append(tr("Steam : config.vdf non modifié."))
    _remove_all(paths, result, "Steam")
    result.done.append(tr("Steam : compte mémorisé et connexion automatique effacés."))


def teams_files_step(_options: LogoutOptions, result: LogoutResult) -> None:
    """Données de Teams : vider ce dossier est la méthode documentée par Microsoft pour réinitialiser Teams."""
    found = [d for d in _teams_dirs() if d.is_dir()]
    for folder in found:
        _clear_dir_contents(folder, result, "Teams")
    if found:
        result.done.append(tr("Teams : session effacée."))


def windows_accounts_step(_options: LogoutOptions, result: LogoutResult) -> None:
    """Comptes Microsoft (école, travail, personnel) mémorisés par Windows pour toutes les applications.

    Effacer le cache de jetons du gestionnaire de comptes (AAD Broker) est la méthode donnée par Microsoft quand
    Teams ou Office se reconnectent tout seuls : sans ces jetons, Windows ne peut plus connecter une application
    sans redemander le mot de passe.
    """
    broker = _broker_dir()
    removed = 0
    for folder in (broker / "AC" / "TokenBroker" / "Accounts", broker / "LocalState",
                   _local() / "Microsoft" / "TokenBroker" / "Cache"):
        removed += _clear_dir_contents(folder, result, tr("Comptes Windows"))
    if removed:
        result.done.append(tr("Windows : comptes Microsoft mémorisés effacés ({count} élément(s)).", count=removed))


def vscode_step(_options: LogoutOptions, result: LogoutResult) -> None:
    """Comptes de VS Code (GitHub, Microsoft, Copilot…) : secrets enregistrés dans state.vscdb."""
    touched = False
    for product in ("Code", "Code - Insiders"):
        storage = _roaming() / product / "User" / "globalStorage"
        for db in (storage / "state.vscdb", storage / "state.vscdb.backup"):
            count = _sqlite_delete(db, "ItemTable", "WHERE key LIKE 'secret://%'")
            if count is None:
                result.errors.append(tr("VS Code : {name} non modifié (VS Code encore ouvert ?).", name=db.name))
            elif db.is_file():
                touched = True
    if touched:
        result.done.append(tr("VS Code : comptes (GitHub, Microsoft, Copilot…) déconnectés."))


# Claude Code en cours d'exécution : il garde son jeton en mémoire et réécrit .credentials.json quand il le
# renouvelle. Il faut donc le fermer avant d'effacer le fichier. L'application de bureau Claude (claude.exe dans
# WindowsApps ou AnthropicClaude) n'est pas concernée.
CLAUDE_CODE_PROCESSES = (
    ProcessMatch("claude.exe", ("\\.local\\bin\\", "\\.local\\share\\claude\\", "\\winget\\", "\\npm\\",
                                "\\claude-code\\")),
    ProcessMatch("node.exe", cmdline_contains=("@anthropic-ai/claude-code",)),
)


def _claude_config_dir() -> Path:
    custom = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(custom) if custom else _home() / ".claude"


def _forget_claude_account(config: Path) -> bool:
    """Retire de .claude.json le compte affiché (« oauthAccount »). True si modifié. Le reste est gardé."""
    import json

    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or "oauthAccount" not in data:
        return False
    del data["oauthAccount"]
    config.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return True


def claude_code_step(_options: LogoutOptions, result: LogoutResult) -> None:
    config_dir = _claude_config_dir()
    path = config_dir / ".credentials.json"
    signed_out = False
    if os.path.lexists(path):
        if remove_path(path):
            signed_out = True
        else:
            result.errors.append(tr("Claude Code : fichier de connexion non supprimé."))
    # Compte mémorisé : ~/.claude.json, ou .claude.json dans CLAUDE_CONFIG_DIR.
    for config in {_home() / ".claude.json", config_dir / ".claude.json"}:
        try:
            signed_out |= _forget_claude_account(config)
        except OSError:
            result.errors.append(tr("Claude Code : {name} non modifié.", name=config.name))
    if signed_out:
        result.done.append(tr("Claude Code : déconnecté (il faudra refaire /login)."))


# --------------------------------------------------------------------------- programmes ouverts

def _match(proc_name: str, proc_path: str | None, m: ProcessMatch, cmdline: list[str] | None = None) -> bool:
    if proc_name.lower() != m.name.lower():
        return False
    if m.path_contains:
        if not proc_path:
            return False        # emplacement inconnu : dans le doute, on ne ferme pas
        low = proc_path.lower()
        if not any(part.lower() in low for part in m.path_contains):
            return False
    if m.cmdline_contains:
        line = " ".join(cmdline or []).lower().replace("/", "\\")
        if not any(part.lower().replace("/", "\\") in line for part in m.cmdline_contains):
            return False
    return True


def find_processes(matches: tuple[ProcessMatch, ...]) -> list:
    import psutil

    own = os.getpid()
    attrs = ["pid", "name", "exe"] + (["cmdline"] if any(m.cmdline_contains for m in matches) else [])
    found = []
    for proc in psutil.process_iter(attrs):
        info = proc.info
        if info["pid"] == own or not info.get("name"):
            continue
        if any(_match(info["name"], info.get("exe"), m, info.get("cmdline")) for m in matches):
            found.append(proc)
    return found


def running_targets(targets: list[LogoutTarget]) -> list[LogoutTarget]:
    """Cibles dont au moins un programme est ouvert (il sera fermé)."""
    return [t for t in targets if t.processes and find_processes(t.processes)]


def close_processes(matches: tuple[ProcessMatch, ...], grace: float = 8.0) -> list[str]:
    """Ferme les programmes : d'abord poliment (comme un clic sur la croix), puis de force après `grace`
    secondes. Renvoie les noms de ceux qui n'ont pas pu être fermés."""
    import psutil

    procs = find_processes(matches)
    if not procs:
        return []
    for proc in procs:
        subprocess.run(["taskkill", "/PID", str(proc.pid)], capture_output=True, timeout=15,
                       creationflags=CREATE_NO_WINDOW, stdin=subprocess.DEVNULL)
    _gone, alive = psutil.wait_procs(procs, timeout=grace)
    for proc in alive:
        try:
            proc.kill()
        except psutil.Error:
            pass
    _gone, alive = psutil.wait_procs(alive, timeout=5)
    # Laisse Windows libérer les fichiers verrouillés.
    time.sleep(0.5)
    names = set()
    for proc in alive:
        try:
            names.add(proc.name())
        except psutil.Error:
            pass
    return sorted(names)


# --------------------------------------------------------------------------- liste des applications

CATEGORY_ORDER = ["Navigateurs", "Microsoft 365", "Applications", "Développement"]


def build_targets() -> list[LogoutTarget]:
    chrome = lambda: _local() / "Google" / "Chrome" / "User Data"            # noqa: E731
    edge = lambda: _local() / "Microsoft" / "Edge" / "User Data"             # noqa: E731
    brave = lambda: _local() / "BraveSoftware" / "Brave-Browser" / "User Data"  # noqa: E731
    discord_dirs = lambda: [_roaming() / n for n in ("discord", "discordptb", "discordcanary")]  # noqa: E731
    gh_desktop = lambda: [_roaming() / "GitHub Desktop"]                     # noqa: E731

    return [
        # ---------------------------------------------------------------- Navigateurs
        LogoutTarget("chrome", "Google Chrome", "Navigateurs",
                     tr("Déconnecte tous les sites (Google, Instagram, ENT, claude.ai, GitHub…) et le compte Google "
                     "du navigateur, dans tous les profils. Historique et favoris conservés."),
                     (ProcessMatch("chrome.exe"),), (chromium_step(chrome, "Chrome"),),
                     lambda: chrome().is_dir()),
        LogoutTarget("edge", "Microsoft Edge", "Navigateurs",
                     tr("Déconnecte tous les sites, dans tous les profils. Historique et favoris conservés."),
                     (ProcessMatch("msedge.exe"),), (chromium_step(edge, "Edge"),),
                     lambda: edge().is_dir(),
                     note=tr("Le compte de la session Windows peut rester affiché dans Edge.")),
        LogoutTarget("brave", "Brave", "Navigateurs", tr("Déconnecte tous les sites, dans tous les profils."),
                     (ProcessMatch("brave.exe"),), (chromium_step(brave, "Brave"),),
                     lambda: brave().is_dir()),
        LogoutTarget("firefox", "Mozilla Firefox", "Navigateurs",
                     tr("Déconnecte tous les sites et le compte Firefox. Historique et favoris conservés."),
                     (ProcessMatch("firefox.exe"),), (firefox_step,),
                     lambda: bool(_firefox_profiles())),

        # ---------------------------------------------------------------- Microsoft 365
        LogoutTarget("teams", "Microsoft Teams", "Microsoft 365",
                     tr("Efface la session de Teams (nouveau et classique) et ses identifiants."),
                     (ProcessMatch("ms-teams.exe"), ProcessMatch("teams.exe")),
                     (teams_files_step, credentials_step(("msteams*",), "Teams"),
                      wam_step((TEAMS_CLIENT_ID,), "Teams")),
                     lambda: any(d.is_dir() for d in _teams_dirs()),
                     note=tr("Si Teams se reconnecte tout seul avec un compte enregistré dans Windows, cochez aussi "
                             "« Comptes Microsoft enregistrés dans Windows ».")),
        LogoutTarget("office", "Word, Excel, PowerPoint, Outlook, OneNote", "Microsoft 365",
                     tr("Retire les comptes Microsoft (école et personnel) mémorisés par les applications Office."),
                     tuple(ProcessMatch(n) for n in ("winword.exe", "excel.exe", "powerpnt.exe", "outlook.exe",
                                                     "olk.exe", "onenote.exe", "msaccess.exe", "mspub.exe")),
                     (office_identity_step,
                      credentials_step(("MicrosoftOffice1*", "MicrosoftAccount:*"), "Office"),
                      files_step(lambda: [_local() / "Microsoft" / "OneAuth", _local() / "Microsoft" / "IdentityCache"],
                                 "Office", tr("Office : jetons de connexion effacés.")),
                      wam_step((OFFICE_CLIENT_ID,), "Office")),
                     lambda: True,
                     note=tr("Les documents ouverts non enregistrés seraient perdus : enregistrez-les avant. "
                          "OneDrive n'est pas déconnecté (la synchronisation de vos fichiers continue). Sur un PC "
                          "d'école, le compte de la session Windows peut revenir tout seul.")),

        LogoutTarget("windows_accounts", tr("Comptes Microsoft enregistrés dans Windows"), "Microsoft 365",
                     tr("Retire de Windows les comptes Microsoft (école et personnel) qui reconnectent Teams, Office "
                        "et OneDrive sans mot de passe."),
                     tuple(ProcessMatch(n) for n in ("ms-teams.exe", "teams.exe", "winword.exe", "excel.exe",
                                                     "powerpnt.exe", "outlook.exe", "olk.exe", "onenote.exe",
                                                     "msaccess.exe", "mspub.exe", "onedrive.exe",
                                                     "microsoft.aad.brokerplugin.exe")),
                     (windows_accounts_step,),
                     lambda: _broker_dir().is_dir(),
                     note=tr("Déconnecte toutes les applications Microsoft, OneDrive compris : il faudra se "
                             "reconnecter à chacune."),
                     default_checked=False,
                     confirm=tr("Les comptes Microsoft enregistrés dans Windows vont être effacés.\n\n"
                                "• Teams, Word, Excel, Outlook, OneNote et OneDrive seront déconnectés et "
                                "demanderont le mot de passe à la prochaine ouverture.\n"
                                "• OneDrive arrêtera de synchroniser vos fichiers jusqu'à ce que vous vous "
                                "reconnectiez (vos fichiers ne sont pas supprimés).\n"
                                "• Sur un PC d'école, le compte peut rester affiché dans « Accès scolaire ou "
                                "professionnel » : il demandera simplement le mot de passe.\n\n"
                                "Retirer quand même ces comptes ?")),

        # ---------------------------------------------------------------- Applications
        LogoutTarget("discord", "Discord", "Applications", tr("Déconnecte le compte Discord de l'application."),
                     (ProcessMatch("discord.exe"), ProcessMatch("discordptb.exe"), ProcessMatch("discordcanary.exe")),
                     (electron_step(discord_dirs, "Discord"),),
                     lambda: any(d.is_dir() for d in discord_dirs())),
        LogoutTarget("steam", "Steam", "Applications",
                     tr("Déconnecte le compte et désactive la connexion automatique. Les jeux installés sont conservés."),
                     (ProcessMatch("steam.exe"), ProcessMatch("steamwebhelper.exe")), (steam_step,),
                     lambda: _steam_dir() is not None or (_local() / "Steam").is_dir()),
        LogoutTarget("claude_desktop", tr("Claude (application)"), "Applications",
                     tr("Déconnecte l'application de bureau Claude. (claude.ai dans le navigateur est géré avec le "
                     "navigateur.)"),
                     (ProcessMatch("claude.exe", ("\\windowsapps\\claude_", "\\anthropicclaude\\")),),
                     (electron_step(_claude_desktop_dirs, "Claude"),),
                     lambda: any(d.is_dir() for d in _claude_desktop_dirs()) or bool(_packages("Claude_"))),

        # ---------------------------------------------------------------- Développement
        LogoutTarget("vscode", "Visual Studio Code", "Développement",
                     tr("Déconnecte les comptes GitHub, Microsoft et Copilot de VS Code. Extensions et réglages "
                     "conservés."),
                     (ProcessMatch("code.exe"), ProcessMatch("code - insiders.exe")),
                     (vscode_step, credentials_step(("vscode*",), "VS Code"),
                      electron_step(lambda: [_roaming() / "Code", _roaming() / "Code - Insiders"], "VS Code")),
                     lambda: (_roaming() / "Code").is_dir() or (_roaming() / "Code - Insiders").is_dir(),
                     note=tr("Les fichiers non enregistrés dans VS Code seraient perdus : enregistrez-les avant.")),
        LogoutTarget("github", "GitHub (git, GitHub CLI, GitHub Desktop, Copilot)", "Développement",
                     tr("Oublie les connexions GitHub enregistrées : git devra redemander la connexion au prochain "
                     "« push »."),
                     (ProcessMatch("githubdesktop.exe"),),
                     (credentials_step(("git:https://github.com*", "git:https://*@github.com*",
                                        "github for visual studio*", "gh:github.com*", "github - https://*",
                                        "copilot-language-server/*"), "GitHub"),
                      files_step(lambda: [_roaming() / "GitHub CLI" / "hosts.yml"], "GitHub CLI",
                                 tr("GitHub CLI : déconnecté.")),
                      electron_step(gh_desktop, "GitHub Desktop")),
                     lambda: True),
        LogoutTarget("claude_code", tr("Claude Code (terminal)"), "Développement",
                     tr("Déconnecte Claude Code : il faudra refaire /login."),
                     CLAUDE_CODE_PROCESSES, (claude_code_step,),
                     lambda: _claude_config_dir().is_dir(),
                     note=tr("Les sessions de Claude Code ouvertes dans un terminal seront fermées.")),
    ]


def logout_target(target: LogoutTarget, options: LogoutOptions) -> LogoutResult:
    result = LogoutResult(target.id)
    if target.processes:
        stuck = close_processes(target.processes)
        if stuck:
            result.errors.append(tr("{name} : impossible de fermer {items}.", name=target.name,
                                    items=', '.join(stuck)))
    for step in target.steps:
        try:
            step(options, result)
        except Exception as exc:  # une étape ratée ne doit pas empêcher les suivantes
            log.exception("Déconnexion %s : étape échouée", target.id)
            result.errors.append(f"{target.name} : {exc}")
    if not result.done and not result.errors:
        result.done.append(tr("{name} : aucune connexion trouvée.", name=target.name))
    log.info("Déconnexion %s : %s / erreurs %s", target.id, result.done, result.errors)
    return result
