"""Réglages de confidentialité de Windows : publicités, suggestions, recherche Bing, télémétrie facultative…

Chaque réglage correspond à des valeurs du registre que l'application Paramètres de Windows modifie elle-même.
Tout est réversible : revenir au réglage d'origine réécrit la valeur par défaut de Windows (ou la retire).
"""

from __future__ import annotations

import logging
import winreg
from dataclasses import dataclass
from app.i18n import tr

log = logging.getLogger(__name__)

HKCU = winreg.HKEY_CURRENT_USER
HKLM = winreg.HKEY_LOCAL_MACHINE
CDM = r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager"


@dataclass(frozen=True)
class RegValue:
    hive: int
    path: str
    name: str
    private: int | None      # valeur « protégée » (None : valeur absente)
    default: int | None      # valeur d'origine de Windows (None : valeur absente)


@dataclass(frozen=True)
class PrivacySetting:
    id: str
    title: str
    description: str
    values: tuple[RegValue, ...]
    admin: bool = False
    note: str = ""


def _cdm(*names: str) -> tuple[RegValue, ...]:
    return tuple(RegValue(HKCU, CDM, n, 0, 1) for n in names)


SETTINGS: list[PrivacySetting] = [
    PrivacySetting("advertising_id", tr("Identifiant publicitaire"),
                   tr("Empêche les applications de vous suivre avec un identifiant pour vous montrer des publicités "
                   "ciblées."),
                   (RegValue(HKCU, r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo", "Enabled", 0, 1),)),
    PrivacySetting("tailored", tr("Expériences personnalisées"),
                   tr("Microsoft n'utilise plus vos données de diagnostic pour vous proposer des astuces, publicités "
                   "et recommandations."),
                   (RegValue(HKCU, r"Software\Microsoft\Windows\CurrentVersion\Privacy",
                             "TailoredExperiencesWithDiagnosticDataEnabled", 0, 1),)),
    PrivacySetting("start_suggestions", tr("Suggestions dans le menu Démarrer"),
                   tr("Retire les applications « suggérées » (publicités) et les recommandations du menu Démarrer."),
                   _cdm("SystemPaneSuggestionsEnabled", "SubscribedContent-338388Enabled")
                   + (RegValue(HKCU, r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
                               "Start_IrisRecommendations", 0, 1),)),
    PrivacySetting("silent_apps", tr("Installation automatique d'applications"),
                   tr("Empêche Windows d'installer tout seul des applications sponsorisées (jeux, réseaux sociaux…)."),
                   _cdm("SilentInstalledAppsEnabled")),
    PrivacySetting("tips", tr("Astuces et rappels de Windows"),
                   tr("Plus de notifications « Astuces » ni d'écran « Terminons la configuration de votre PC »."),
                   _cdm("SubscribedContent-338389Enabled", "SoftLandingEnabled")
                   + (RegValue(HKCU, r"Software\Microsoft\Windows\CurrentVersion\UserProfileEngagement",
                               "ScoobeSystemSettingEnabled", 0, 1),)),
    PrivacySetting("settings_suggestions", tr("Suggestions dans les Paramètres"),
                   tr("Retire le contenu suggéré (publicités Microsoft) affiché dans l'application Paramètres."),
                   _cdm("SubscribedContent-338393Enabled", "SubscribedContent-353694Enabled",
                        "SubscribedContent-353696Enabled")),
    PrivacySetting("lockscreen", tr("Publicités sur l'écran de verrouillage"),
                   tr("Retire les « anecdotes, astuces et plus » affichées sur l'écran de verrouillage."),
                   _cdm("RotatingLockScreenOverlayEnabled", "SubscribedContent-338387Enabled")),
    PrivacySetting("web_search", tr("Recherche Bing dans le menu Démarrer"),
                   tr("La recherche Windows cherche seulement sur votre PC, sans envoyer ce que vous tapez à Bing."),
                   (RegValue(HKCU, r"Software\Policies\Microsoft\Windows\Explorer", "DisableSearchBoxSuggestions",
                             1, None),
                    RegValue(HKCU, r"Software\Microsoft\Windows\CurrentVersion\Search", "BingSearchEnabled", 0, None)),
                   note=tr("Prend effet après le redémarrage de l'Explorateur (ou du PC).")),
    PrivacySetting("language", tr("Langues visibles par les sites web"),
                   tr("Les sites ne voient plus la liste des langues installées sur votre PC (sert au pistage)."),
                   (RegValue(HKCU, r"Control Panel\International\User Profile", "HttpAcceptLanguageOptOut", 1, None),)),
    PrivacySetting("feedback", tr("Demandes d'avis de Microsoft"),
                   tr("Windows ne vous demande plus votre avis par des notifications."),
                   (RegValue(HKCU, r"Software\Microsoft\Siuf\Rules", "NumberOfSIUFInPeriod", 0, None),)),
    PrivacySetting("telemetry", tr("Données de diagnostic facultatives"),
                   tr("Windows n'envoie à Microsoft que les données de diagnostic obligatoires (pas l'historique "
                   "d'utilisation des applications ni des sites)."),
                   (RegValue(HKLM, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\DataCollection",
                             "AllowTelemetry", 1, None),),
                   admin=True, note=tr("Sur un PC d'école, ce réglage peut être imposé par l'établissement.")),
]


def read_value(value: RegValue) -> int | None:
    try:
        with winreg.OpenKey(value.hive, value.path) as key:
            data, _type = winreg.QueryValueEx(key, value.name)
            return int(data)
    except (OSError, ValueError, TypeError):
        return None


def _effective(value: RegValue, current: int | None) -> int | None:
    """Valeur absente = réglage d'origine de Windows."""
    return value.default if current is None else current


def is_private(setting: PrivacySetting, reader=read_value) -> bool:
    return all(_effective(v, reader(v)) == v.private for v in setting.values)


def write_value(value: RegValue, data: int | None) -> None:
    if data is None:
        try:
            with winreg.OpenKey(value.hive, value.path, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, value.name)
        except FileNotFoundError:
            pass
        return
    with winreg.CreateKeyEx(value.hive, value.path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, value.name, 0, winreg.REG_DWORD, int(data))


def apply(setting: PrivacySetting, private: bool, writer=write_value) -> None:
    """Protège (`private`) ou remet le réglage d'origine de Windows."""
    for value in setting.values:
        writer(value, value.private if private else value.default)
    log.info("Confidentialité : %s -> %s", setting.id, "protégé" if private else "par défaut")
