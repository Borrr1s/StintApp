<div align="center">

# 🏁 StintApp

**Stint timer and Pit Wall board for team endurance races in Assetto Corsa**

[English](README.md) · [Русский](README.ru.md)

[![Release](https://img.shields.io/github/v/release/Borrr1s/StintApp?style=flat-square)](https://github.com/Borrr1s/StintApp/releases/latest)
![Platform](https://img.shields.io/badge/platform-Windows-blue?style=flat-square)
![Python](https://img.shields.io/badge/python-3.x-yellow?style=flat-square)

</div>

StintApp tracks stints, pit stops and penalties for every team in an Assetto Corsa race and shows them on a live web board (**Pit Wall**) that you can open in a browser or add to OBS as a broadcast overlay.

## ✨ Features

- **Live Pit Wall** at `http://localhost:8765/` — one card per team: current stint, time on track, time in pit lane, mandatory stops progress.
- **Two race modes** — by time or by laps (or auto-detected from the session).
- **Rules engine** — stint length range, pit window, mandatory stops, minimum pit-lane time (configurable short-stop penalty: +X s per Y s short; longer stops are free), entry-list filtering of organiser accounts, manual hide, leaderboard ordering; penalties (+15 s / +30 s) are calculated automatically.
- **Data sources** — AC shared memory (local / online client) or the dedicated-server UDP plugin; the CSP Lua app `StintHUD` sends the full car roster.
- **Broadcast-ready** — open the page from any PC on the network or add it as a browser source in OBS.
- **Zero setup option** — portable build with its own Python, no installation needed.

## 🚀 Quick start

Download from the [**latest release**](https://github.com/Borrr1s/StintApp/releases/latest):

| File | For |
|---|---|
| `StintAPPv3-Portable.zip` | Run anywhere, no install. Pit Wall board + timer. |
| `StintAPPv3-Setup.exe` | Full install into Assetto Corsa: HUD, autostart, bridge. |

### Portable (any PC)

1. Unzip `StintAPPv3-Portable.zip`.
2. Run `StintAPP\START.bat` and keep the window open. The browser opens `http://localhost:8765/`; the window also prints the LAN address for other PCs / OBS.
3. Copy `StintAPP\StintHUD` to `<Assetto Corsa>\apps\lua\StintHUD`.
4. In Content Manager enable **Custom Shaders Patch** and Lua apps; in game enable the **StintHUD** app.
5. Join a race. `http://localhost:8765/health` should show `"source": "client"`.

> Do **not** run `START.bat` together with the installed autostart — the bridge is already running then. Use `--demo` only to try the UI without the game.

### Installer

Run `StintAPPv3-Setup.exe`, pick your Assetto Corsa folder and click **Install**. It places the bridge, Pit Wall, StintHUD and autostart; backups are made and the uninstall button restores them.

## 🧩 How it works

```
Assetto Corsa ──shared memory──▶ ac_bridge.py ──HTTP──▶ Pit Wall (browser / OBS)
CSP StintHUD  ──roster (POST)──▶      ▲
Dedicated server ──UDP plugin──────────┘
```

## 🛠 Build from source

```powershell
python -m unittest                 # tests
powershell -ExecutionPolicy Bypass -File build_portable.ps1   # portable zip
powershell -ExecutionPolicy Bypass -File build_installer.ps1  # installer (.exe)
```

More details (in Russian): [docs/DETAILS.ru.md](docs/DETAILS.ru.md).

## ⚠️ Status

Version 3 is under active development. The timer fix for online races (time in milliseconds) was verified by tests, not yet in a real online race. Issues and feedback are welcome.

Or just run `BUILD.bat` � the results appear in `dist\`.
