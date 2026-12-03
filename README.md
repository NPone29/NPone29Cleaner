# NPone29 Cleaner

Hey, this is the only text, apart from the prompts, that I wrote myself. I was fed up with CCleaner, which behaved a bit like a virus: it kept opening for no reason when nobody had asked it to. On top of that, almost everything in it costs money. So I had the idea of asking Claude to generate this application for me. It was really great to watch the app improve with every prompt. My drivers and apps are up to date, everything is spotless.

A **free** Windows application that brings together PC cleanup, driver and software updates, and the small
everyday maintenance tools.

**Languages:** English, Français, Español, Deutsch, Italiano, Português, Nederlands. The language is picked
automatically (the one chosen in the installer, otherwise the Windows display language, otherwise English) and
can be changed at any time from the menu at the bottom of the sidebar.

## Features

| Page | What it does |
|---|---|
| **Dashboard** | System info, live CPU/RAM usage, disk space, shortcut to the guided checkup. |
| **Guided checkup** | 5-step wizard (junk files → cleanup → drivers → software → startup) that asks the user before every action and ends with a summary. |
| **Diagnosis** | "Why is my PC slow?": the programs using the most CPU and memory (grouped and clearly named), disk space, startup programs, "Power saver" mode, PC left on for a long time, pending restart, disk health. Every problem comes with its fix (button to the right page, switch to Balanced mode…). Changes nothing without consent. |
| **My PC** | Interactive map of the hardware (processor, memory and free slots, graphics card, disks, network, audio, display, cooling, battery) with plain-language explanations, **battery health** (current capacity compared to the original, cycles) and **disk health** (SSD wear, temperature, power-on hours, errors), specifications, tips and live temperatures. "Copy configuration" button. |
| **Backup** | Copies the chosen folders (Documents, Desktop, Pictures… or any other folder) to an external drive, a USB stick or a network folder. **Full**, **differential** or **incremental** backup, your choice. Files are copied **as is** (not encrypted or packed) and stay readable straight from the drive, even without the app. Restore tab: exact restore to the chosen date (into a folder or to the original location), file search, direct opening, verification, deletion of old backups. Warns if the destination is on the same physical disk as the data. **Automatic backup** in the background, even when the app is closed: every hour, every 2, 4, 6 or 12 hours, every day or every week, with the chosen type (and, optionally, a full backup every N weeks). If the PC is off or the drive unplugged, it runs as soon as possible; a Windows notification at the end, and a reminder if the drive hasn't been plugged in for 7 days. |
| **Cleanup** | Scans then deletes: recycle bin, temporary files, thumbnails, crash reports, Windows Update cache, Delivery Optimization, DirectX/NVIDIA/AMD shader caches, logs, caches of Chrome / Edge / Brave / Vivaldi / Opera / Firefox, Discord, Steam, Teams, Spotify, VS Code, pip, npm. Warns if an open browser blocks part of the cleanup, then shows a summary (free space before → after). |
| **Drivers** | **Full scan** of every device with three honest states: **Up to date (checked)**, **Update available**, **Not checkable**. A driver is never shown as "up to date" without a reliable source: Windows Update, the **Microsoft Update Catalog** (Intel, Realtek, Killer, Acer… drivers published for the exact hardware ID, ranked by Windows' own rules), **Intel's official list** (the one used by its Intel Driver & Support Assistant tool: Intel / Arc graphics, Wi-Fi, Bluetooth, Ethernet, Killer), nvidia.com (NVIDIA cards) or the manufacturer's official catalog for **Dell**, **HP** and **Lenovo** PCs. Each row shows the source used and the date of the check. **Download** button to the most precise page: the driver's file or exact page when the source provides it, otherwise a pre-filled support page (PC / motherboard model, hardware ID in the Microsoft Catalog). When no source knows a driver, the interface says so instead of guessing. Automatic installation through Windows Update, from the Microsoft Catalog (SHA-256 hash and Microsoft signature checked, then `pnputil`) or with the official NVIDIA and Intel installers (hash and signature checked, run one after the other). **The list refreshes itself** after each installation (and when each installer closes). Automatic restore point, inventory, devices with errors. |
| **Software** | Lists the software that needs updating and updates it silently through **winget**, with **live tracking**: current step, download (MB received, %, speed), installer activity, elapsed time, an alert if nothing has happened for 1 min 30, and a button to bring up an installer window left in the background. |
| **Startup** | Enables/disables programs launched at startup (same mechanism as Task Manager, 100% reversible). |
| **Uninstall** | List of installed programs, search, uninstall through the official uninstaller. |
| **Large files** | Finds the largest files in a folder; deletion to the recycle bin. |
| **Tools → Sign out of my accounts** | One click to sign out of the ticked accounts ("Sign out of selection" button) among: Chrome / Edge / Brave / Firefox (every site and the browser account, in every profile), Teams, Word / Excel / PowerPoint / Outlook / OneNote (school and personal accounts), Discord, Steam, the Claude app, VS Code (GitHub, Microsoft, Copilot), GitHub (git, GitHub CLI, GitHub Desktop) and Claude Code. Closes the apps involved after confirmation, keeps history, bookmarks and (optionally) saved passwords. Only acts on this PC; on a school PC, the Windows session account may sign Teams and Office back in by itself. |
| **Tools → I'm leaving the PC** | One click before leaving a shared PC: sign-out of the chosen accounts, browser history (bookmarks kept), recent files, clipboard (including the Windows+V history), optionally the recycle bin, then lock or sign out of the Windows session. |
| **Tools → Network and Wi-Fi** | Speed test like speedtest.net (nearest Cloudflare servers): ping, jitter, download and upload over several parallel connections, needle gauge, "loaded" ping, previous result and a plain-language verdict; saved Wi-Fi networks: password (administrator rights), copy, sharing by QR code (`qrcode` module), forgetting a network. |
| **Tools → Privacy** | Reversible switches: advertising ID, tailored experiences, Start menu and Settings suggestions, automatically installed apps, tips, lock screen ads, Bing search, languages visible to websites, feedback requests, optional diagnostic data. |
| **Large files → Duplicate files** | Identical copies compared by size then by content hash (never by name alone); the oldest copy is kept, at least one copy is always kept, deletion to the recycle bin. |
| **Tools** | Restore point, flush DNS cache, restart Explorer, SFC, DISM, CHKDSK, network reset, Windows shortcuts. |

Dark / light / system theme, settings saved in `%APPDATA%\NPone29Cleaner`.

### Helping the user

- **Steps** shown at the top of the Cleanup, Drivers and Software pages (e.g. Cleanup: ① Choose → ② Scan → ③ Clean up → ④ Done).
- **Notifications** when a long task finishes: banner in the app + sound; if the window is in the background,
  a Windows notification and a flashing taskbar button.
- **Summaries** at the end of each task with key figures, tips and a suggested next step.
- **Welcome screen** on first launch and explanation boxes on every page.

### Safety

- Cleanup **never** touches documents, passwords, cookies or browsing history.
- It never follows symbolic links/junctions and skips files in use.
- Temporary files less than an hour old are kept (programs being installed).
- Automatically installed drivers come from Windows Update or the manufacturer's official site
  (NVIDIA: HTTPS download restricted to `*.nvidia.com` domains + check of the "NVIDIA Corporation" digital
  signature before launch). No third-party driver sites.
- Intel: the public list of the Intel Driver & Support Assistant tool (`dsadata.intel.com/data/en`, ZIP
  archive) is downloaded in full, then compared on the PC; **only** its `software-configurations.json` file is
  read (the Intel tool's libraries it contains are neither extracted nor executed). A driver is offered if it
  declares the device's ID (including Intel's wildcards), targets this version of Windows, is neither beta nor
  restricted to a specific Intel motherboard or product, and has a newer version. The installer is downloaded
  over HTTPS from `downloadmirror.intel.com` only, its SHA-1 hash is compared to the one published by Intel,
  and the "Intel Corporation" signature is checked before launch. If Windows still keeps the PC maker's driver
  after a successful installation, the same version is not offered again.
- Microsoft Update Catalog: search by chip ID on `www.catalog.update.microsoft.com`, file downloaded over HTTPS
  from `*.download.windowsupdate.com`, SHA-256 hash compared to the one announced by Microsoft and "Microsoft
  Corporation" signature checked before installation (`pnputil`). Only the drivers that **Windows would pick
  itself** are offered: the driver must declare a device ID at least as specific as the installed driver's (read
  from the registry), be newer (date, then version), come from the same manufacturer and target this version of
  Windows and this processor. A newer but less specific generic version (e.g. a generic Intel driver while Acer
  provides its own) is only flagged ("Generic version published"). Intel Smart Sound components are never
  installed on their own (they go with the audio driver). After installation, the app reads back the version
  actually in use; if Windows kept the old driver, it is not offered again.
- A restore point is created before installing drivers (option ticked by default).
- Dell, HP and Lenovo drivers: the app **opens** the official link in the browser; it never downloads or runs
  any installer from these manufacturers itself. Only the catalogs (XML/CAB files) are downloaded, over HTTPS,
  from the official domains: `downloads.dell.com`, `hpia.hpcloud.hp.com`, `ftp.hp.com`, `download.lenovo.com`.
  Any redirect outside these domains is refused, and the links offered are filtered by official domain (except
  the Google search restricted to the manufacturer's site).
- Data sent: chip IDs (e.g. `PCI\VEN_8086&DEV_06F0&SUBSYS_00748086`, Microsoft Catalog), the graphics card
  model (NVIDIA), the HP platform ID (e.g. `8DE2`) and the Lenovo machine type (e.g. `20XW`) in the catalog URL.
  The Dell catalog is downloaded in full and filtered on the PC using the model ID (SKU). **Never** a serial
  number or service tag. The "My PC" inventory stays on the PC.
- Catalogs are kept for 24 h (Intel list included) in `%LOCALAPPDATA%\NPone29Cleaner\cache\drivers` (Microsoft
  Catalog: searches 12 h, driver details 60 days).
- Dell PCs: a Dell package's version is often not the version of the driver it installs (Intel Ethernet package
  20.0.3.28 → driver 12.19.2.66). So the app reads, on the PC only, the logs of Dell packages already installed
  (`C:\ProgramData\Dell\UpdatePackage\Log`): a package installed successfully is not requested again. If the
  numbering differs and no log exists, the driver is "Not checkable" rather than wrongly "needs updating".

### Backup: layout on the drive

The folder and file names below are always in French, whatever the interface language.

```
<drive>\NPone29 Sauvegardes\<PC-NAME>\
    LISEZMOI.txt                      how to restore, with or without the app
    NPone29Cleaner.exe                copy of the app (.exe version only)
    2026-11-25_14h30_Complete\
        Documents\...  Images\...     the files, as is
        _sauvegarde.json              description (written last = backup finished)
        _inventaire.json.gz           list of ALL files at that date + where their copy is
        RESTAURER.bat                 fallback restore without the app (robocopy)
    2026-11-26_09h00_Incrementale\    only new or modified files
```

- A file is considered modified if its size or modification date has changed.
- Each inventory describes the complete state of the folders: restoring to a given date does not bring back
  files deleted in the meantime.
- An interrupted backup (shutdown, full disk, unplugged drive) is never used as a base; it is flagged and can be
  deleted.
- Skipped files: temporary files (`~$*`, `*.tmp`, `Thumbs.db`, `desktop.ini`…), links and junctions, OneDrive
  "online-only" files (already in the cloud).
- Files a program has open for writing (e.g. an open Outlook `.pst` file) cannot be copied: they are listed at
  the end and any previous copy is kept.

### Automatic backup

- Turned on from the Backup page (step 4), which creates the "NPone29 Cleaner - Sauvegarde" task in the Windows
  Task Scheduler (the app must be run **as administrator**, just once). Turning automatic backup off deletes
  the task.
- The task runs `NPone29Cleaner.exe --backup` at sign-in and then **every hour**, with no window. This mode
  re-reads the settings every time (folders, destination, type, retention: nothing to recreate when they
  change) and does nothing if the backup isn't due yet, if the drive is missing or if another backup is running
  (lock shared with the manual backup).
- A missed hour (PC off) is caught up at startup; no restriction on battery. The task runs in the user's
  session with the highest privileges (the .exe asks for them).
- Result in `%APPDATA%\NPone29Cleaner\backup_status.json` (last attempt, last success, "drive missing
  since"…), shown on the page. Windows notification: success, files not copied, failure (the same error at most
  once a day), drive missing for 7 days (at most one reminder a day). Exit code 1 on failure.
- Network drive: a task with administrator rights can't see network drive letters (`Z:`); the app offers to
  replace them with the full network path (`\\NAS\share`).
- If the app is moved, the page detects it and offers to repair the task.
- Manual test: `NPone29Cleaner.exe --backup --force` (or `python main.py --backup --force`) backs up right away,
  even if the backup isn't due.

## Running in development

Requirements: Windows 10/11 and Python 3.10+.

```bat
run.bat
```

or manually:

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python main.py
```

Without administrator rights, the app runs in **limited mode** (a banner offers to restart it as
administrator). Use `--debug` for a detailed log.

## Building the .exe and the installer

Double-click **`build.bat`** (or `powershell -ExecutionPolicy Bypass -File build.ps1`).
The script installs the dependencies, runs the tests and then produces:

```
dist\NPone29Cleaner.exe                 (≈ 15 MB) portable version: a single file, no installation
dist\NPone29Cleaner-Setup-<version>.exe (≈ 17 MB) installer, recommended for distribution
```

Both run on any 64-bit Windows 10/11 PC, without Python. The app opens normally, without asking for
administrator rights: the features that need them (drivers, system files, automatic backup…) offer "Restart as
administrator". Right-click > "Run as administrator" opens it directly with those rights.

The installer requires [Inno Setup 6](https://jrsoftware.org/isinfo.php) on the build machine
(`winget install JRSoftware.InnoSetup`); without it, only the portable version is built. Script:
`installer\NPone29Cleaner.iss` (the version is read from `app\config.py`). The installer:

- lets you pick the app's language (it is saved and used at the first launch);
- installs the app in `C:\Program Files\NPone29 Cleaner`: a fixed location that the scheduled automatic backup
  can always find (the portable version, on the other hand, must not be moved once automatic backup is on);
- creates a Start menu shortcut (and a Desktop one if ticked);
- replaces the previous version during an update, closing the app if it is open;
- uninstalls from Settings > Apps, also removing the automatic backup task; settings
  (`%APPDATA%\NPone29Cleaner`) and backups are kept.

Test without windows or administrator rights (any folder, uninstall with `unins000.exe /VERYSILENT`):
`NPone29Cleaner-Setup-<version>.exe /CURRENTUSER /VERYSILENT /DIR="C:\Temp\test"`.

> **Antivirus / SmartScreen**: unsigned .exe files built with PyInstaller are sometimes flagged by mistake.
> For a public release, the executable should be signed (code signing certificate) or submitted to Microsoft as
> a false positive.

Automatic check of the exe: `NPone29Cleaner.exe --selftest` opens every page and then closes.

## App updates

At startup, the app checks the public list of releases of the GitHub repository (`UPDATE_REPO` in
`app\config.py`, through `api.github.com`; no personal data is sent). If a newer version exists, a banner offers
it: **Install now**, **What's new** or **Skip this version**. The Tools page can also check for an update
manually. Nothing is downloaded without the user's consent.

- **Installed version** (installer): the new version's installer is downloaded from `github.com` only, its
  SHA-256 hash is compared to the one computed by GitHub, then it is run silently. It waits for the app to
  close, replaces the files and reopens it (a few seconds). If it fails, the old version stays in place and
  reopens.
- **Portable version**: the banner opens the release page to download the new version.
- **Pre-releases** (beta) are only offered to people already using a beta (e.g. `1.4.0-beta.1`).
- A check that can't be done (no Internet, GitHub unavailable) is silently ignored at startup.

**Publishing a version**: change the version in `app\config.py` and `version_info.txt`, commit to `main`, run
`build.bat`, then `publish.ps1` (or `publish.ps1 -Beta` for a pre-release). The script creates the
`v<version>` release with the installer and the portable .exe; users are offered it at their next startup.

> The repository (or a repository dedicated to releases, set in `UPDATE_REPO`) must be **public**: the app
> reads the releases without a GitHub account.

## Tests

```bat
.venv\Scripts\python -m pytest
```

## Translations

French is the source language: the interface text is written in French in the code, inside `tr("…")`. Each
module in `app/locales/` maps the French text to its translations, in this order: English, Spanish, German,
Italian, Portuguese, Dutch. `python tools/i18n_check.py` lists missing translations and `{fields}` that don't
match (also checked by the tests).

## Project structure

```
main.py                  Entry point
app/
  config.py              Name, version
  i18n.py                Language choice and tr() function
  locales/               Translations (French text -> en, es, de, it, pt, nl)
  core/                  Business logic (no interface):
    cleaner.py             cleanup targets, scan, deletion
    drivers.py             WMI + Windows Update API (search/installation)
    driver_analysis.py     state of each device + best action (install / official link)
    driver_sources/        one class per manufacturer: version check and/or official links
      base.py                shared contract (DriverSource), versions, cache, restricted HTTPS download
      nvidia_source.py       nvidia.com
      microsoft_catalog.py   Microsoft Update Catalog (all manufacturers, Windows ranking rules)
      dell.py, hp.py, lenovo.py   official catalogs of brand-name PCs
      intel_dsa.py           Intel (public list of Intel Driver & Support Assistant)
      chipmakers.py          AMD, other chip makers (links only)
      boards.py              ASUS, MSI, Gigabyte, ASRock, Acer… (support pages, links only)
    vendors.py             manufacturer IDs (VEN/VID) -> name, site, search links
    nvidia.py              nvidia-smi (temperatures) + latest driver on nvidia.com
    hardware.py            "My PC" inventory + tips
    software.py            winget (search, update, live tracking)
    startup.py             startup programs
    uninstaller.py         installed programs
    bigfiles.py            large file search
    backup.py              full/differential/incremental backup, restore, verification
    backup_schedule.py     automatic backup: due time, scheduled task, lock, --backup mode
    packages.py            official installers (NVIDIA, Intel): download, hash, signature
    app_update.py          app updates (GitHub releases, silent installer)
    maintenance.py         tools (DNS, SFC, DISM…)
    sysinfo.py             system info
  ui/                    CustomTkinter interface
    app.py                 window + navigation
    pages/                 one page per feature
    widgets.py             sortable table, buttons, cards…
    tasks.py               background execution without freezing the interface
  utils/                 Settings, logs, Windows API (ctypes), commands
tests/                   pytest tests
tools/make_icon.py       Generates assets/icon.ico
tools/i18n_check.py      Checks the translations
NPone29Cleaner.spec      PyInstaller configuration
installer/               Installer script (Inno Setup)
publish.ps1              Publishes a GitHub release (update offered to users)
```

App log: `%LOCALAPPDATA%\NPone29Cleaner\logs\app.log` (button on the Tools page).

## Adding a location to clean

Add a `CleanTarget(...)` entry in `build_targets()` (`app/core/cleaner.py`):
it shows up in the interface automatically.

## Known limitations

- The speed of the CPU and case fans can't be read from Windows on most PCs (only the NVIDIA graphics card's
  can, through `nvidia-smi`): the "My PC" page points to the motherboard maker's tool.
- The "at the manufacturer" check is automatic for NVIDIA, Intel (graphics, Wi-Fi, Bluetooth, Ethernet: Intel's
  tool list includes neither chipset, audio nor storage) and for Dell, HP and Lenovo PCs. For AMD, Realtek, Acer,
  ASUS, MSI, etc., the Microsoft Update Catalog is the reference: it contains the drivers published for
  Windows, but not always the very latest generic versions from the chip maker's site (AMD…). AMD publishes no
  usable list; ASUS, MSI, Gigabyte and ASRock only have per-model lists, without hardware IDs, so they can't be
  reliably matched to a device. A driver missing from every source stays "Not checkable" and the app opens the
  right official page.
- Intel's list is not a documented API: it is the one downloaded by Intel's official tool. If Intel changes its
  format, the Intel source is simply ignored (the other sources keep working).
- Generic Intel drivers: on some laptops, the PC maker recommends its own version of the graphics driver; the app
  flags it.
- The catalog has no official API: the app reads its web pages (first page of results, 25 rows per search). For a
  very common chip (e.g. Intel UHD), the search without SUBSYS is dominated by drivers from other PC brands, so
  the search with the PC's exact ID is done first.
- Dell, HP, Lenovo: only the drivers in the model's catalog are checked (Dell: PCI devices only). A version the
  manufacturer doesn't write in numeric form (e.g. "6.0.9.1 Rev.A") isn't compared: the driver stays "Not
  checkable".
- A Dell driver page refuses bots (it opens normally in a browser); the pre-filled MSI page is derived from the
  motherboard name and couldn't be tested automatically (a search restricted to msi.com is offered as a
  fallback). HP has no support page that can be pre-filled without a product number: the SoftPaq file and its
  release notes are offered instead.

## Ideas for the future

- Online checks for other manufacturers (AMD) if an official service appears
- Scheduled cleanup (Windows task)
- Automatic backup status on the Dashboard
- Backup of open files (VSS shadow copies, administrator rights)
- Signing the exe and the installer (code signing certificate)
