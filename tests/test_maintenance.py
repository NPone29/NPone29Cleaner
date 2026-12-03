"""Outils de maintenance (page Outils) : identifiants, confirmations, résultats."""

from __future__ import annotations

from app.core import maintenance
from app.utils.system import CommandResult


def test_action_ids_are_unique():
    ids = [action.id for action in maintenance.ACTIONS]
    assert len(ids) == len(set(ids))


def test_only_network_reset_asks_for_confirmation():
    # Régression : la confirmation était liée à l'identifiant « network », partagé avec la tuile Réseau et Wi-Fi.
    confirmed = [action.id for action in maintenance.ACTIONS if action.confirm]
    assert confirmed == ["network_reset"]


def test_network_reset_runs_every_step(monkeypatch):
    commands = []
    monkeypatch.setattr(maintenance, "launch_console", lambda cmd, elevated=False: commands.append(cmd) or True)
    assert maintenance.reset_network() is True
    assert "&&" not in commands[0]
    assert commands[0].split(" & ") == ["netsh winsock reset", "netsh int ip reset", "ipconfig /flushdns"]


def _patch_explorer(monkeypatch, taskkill: CommandResult) -> list:
    started = []
    monkeypatch.setattr(maintenance, "run_command", lambda *a, **k: taskkill)
    monkeypatch.setattr(maintenance.time, "sleep", lambda _s: None)
    monkeypatch.setattr(maintenance.subprocess, "Popen", lambda args: started.append(args))
    return started


def test_restart_explorer_succeeds_when_explorer_had_crashed(monkeypatch):
    started = _patch_explorer(monkeypatch, CommandResult(128, "", "ERREUR : processus introuvable."))
    result = maintenance.restart_explorer()
    assert result.ok
    assert started == [["explorer.exe"]]


def test_restart_explorer_reports_other_failures(monkeypatch):
    _patch_explorer(monkeypatch, CommandResult(1, "", "Accès refusé."))
    assert not maintenance.restart_explorer().ok
