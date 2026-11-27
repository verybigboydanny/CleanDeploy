# CleanDeploy

**CleanDeploy** is a terminal-only Python 3 tool for installing the [CleanYourTV](https://cleanyour.tv) launcher (`com.gathin.tvhome`, upstream [`Gathin23/cleanyourtv`](https://github.com/Gathin23/cleanyourtv)) on Android TV and Google TV devices over network ADB.

> **Not yet tested on physical TV hardware.** CleanDeploy has been tested against stateful TV simulations and reference audits only. See [docs/DEVICE_TEST.md](docs/DEVICE_TEST.md) for the hardware test checklist before using it on a TV you cannot easily troubleshoot.

---

## Features

- **Pure-Python ADB over TCP**: Connects to your TV over the local network using `adb-shell`; no external `adb` platform-tools binary needed.
- **Compatibility checks**: Probes device model, Android SDK level, and Home claimants before making any changes. Refuses unsupported platforms (Android below 8.0 / API 26, Fire TV, non-Android devices).
- **Safe by default**: Leaves your stock TV launcher enabled unless you explicitly pass `--disable-stock` and confirm.
- **Flexible APK sourcing**:
  - Uses the SHA-256 verified bundled APK (`CleanYourTV-bigboydanny.apk`) if present
  - Accepts a custom APK via `--apk PATH`
  - Clones and builds the pinned upstream commit (`7b7666a`) using Gradle
- **Independent verification**: Reads fresh state from the TV after installation to confirm package installation, Home resolution, foreground launch, and staging cleanup. Does not assume success.
- **Recovery and rollback**: Attempts to restore the stock launcher if an error or `Ctrl+C` occurs after `--disable-stock`, writes a standalone recovery script beforehand, and provides `--recover` / `--restore-stock` / `--uninstall`.
- **App management**: List installed apps (`--list-apps`), disable packages (`--disable-app`), and re-enable them (`--enable-app`).
- **Interactive menu**: Running `cleandeploy` with no arguments opens an interactive terminal menu with LAN device discovery.

---

## Requirements

### Computer
- **Python 3.9+** (tested on Python 3.14)
- Dependencies installed automatically via `pip`: `adb-shell==0.4.4`, `rsa==4.9.1`, `cryptography>=46.0.7`
- **Only if building from source** (i.e. no `--apk` and no bundled APK):
  - `git`
  - **JDK 17** (with `jlink`)
  - **Android SDK** (Platform 34 and Build Tools 34.0.0)

### TV
- **Supported**: Android TV / Google TV running **Android 8.0 (API 26) or newer** with Developer options and USB/Network debugging enabled.
- **Not supported**: Amazon Fire TV, Roku, LG webOS, Samsung Tizen, Vizio SmartCast, Hisense VIDAA, or any device below API 26.

---

## Installation

```bash
git clone <repository-url>
cd CleanDeploy
pip install .
```

For development (editable install + pytest):

```bash
pip install -e ".[dev]"
```

After installation, run `cleandeploy` directly (or `python3 -m cleandeploy` / `py -m cleandeploy` on Windows).

---

## Preparing the TV

1. Open **Settings** > **Device Preferences** (or **System**) > **About**.
2. Press **OK** on **Build** (or **Android TV OS build**) 7 times to enable Developer options.
3. Open **Developer options** and enable **USB debugging** and **Network debugging** (or **Wireless debugging**, if shown).
4. Find the TV's IP address under **Settings** > **Network & Internet**.
5. On first connection, accept the **"Allow USB debugging?"** prompt on the TV screen.

> **Note:** Wireless debugging modes that require a pairing code are not supported. If your device requires pairing, pair once with `adb pair` / `adb tcpip 5555` using Android platform-tools first.

---

## Usage

### Interactive mode

Run with no arguments:

```bash
cleandeploy
```

### Common commands

```bash
# Install CleanYourTV (stock launcher left enabled)
cleandeploy 192.168.1.50

# Install using a specific APK file
cleandeploy 192.168.1.50 --apk /path/to/app-release.apk

# Install and disable the stock launcher (prompts for confirmation)
cleandeploy 192.168.1.50 --disable-stock

# Query TV properties, active Home launcher, and compatibility
cleandeploy 192.168.1.50 --status

# Uninstall CleanYourTV and restore the stock launcher
cleandeploy 192.168.1.50 --uninstall

# Recover / re-enable the stock launcher (auto-detects if PKG is omitted)
cleandeploy 192.168.1.50 --recover

# List third-party apps (or add --all-apps / --disabled-apps)
cleandeploy 192.168.1.50 --list-apps

# Disable or re-enable an app on the TV
cleandeploy 192.168.1.50 --disable-app com.example.app
cleandeploy 192.168.1.50 --enable-app com.example.app

# Check whether the TV's ADB port is closed
cleandeploy 192.168.1.50 --check-adb-closed
```

### All options

| Option | Description |
|---|---|
| `TV_HOST` | IP address or hostname of the TV (e.g. `192.168.1.50` or `192.168.1.50:5555`). |
| `--apk PATH` | Path to a pre-built CleanYourTV APK. Skips JDK/Android SDK requirements. |
| `--disable-stock` | Disable the stock launcher (`pm disable-user`). Off by default; asks for confirmation. |
| `--stock-launcher PKG` | Exact stock launcher package to disable (with `--disable-stock`) or restore (with `--uninstall`). |
| `--keep-stock` | Leave the stock launcher enabled (default). |
| `--restore-stock PKG` | Re-enable `PKG`, set it as Home, and verify. |
| `--recover [PKG]` | Re-enable `PKG` (or auto-detect if omitted), set it as Home, and verify. |
| `--uninstall` | Restore the stock launcher and uninstall `com.gathin.tvhome`. |
| `--status` | Query TV properties, active Home package, and compatibility without making changes. |
| `--list-apps` | List installed third-party apps and their enabled/disabled state. |
| `--all-apps` | With `--list-apps`: include system/preinstalled apps. |
| `--disabled-apps` | With `--list-apps`: show only disabled apps. |
| `--disable-app PKG` | Disable `PKG` for user 0 (refuses critical Android system packages). |
| `--enable-app PKG` | Re-enable `PKG` for user 0. |
| `--input-key-service` | Enable `InputKeyService` accessibility helper. |
| `--home-key-service` | Enable `HomeKeyService` accessibility helper. |
| `--restore-key-services` | Grant `WRITE_SECURE_SETTINGS` so key helpers persist across restarts. |
| `-y`, `--yes` | Skip confirmation prompts. |
| `-v`, `--verbose` | Enable verbose debug logging (written to `~/.cleandeploy/logs/` with secret redaction). |
| `--port PORT` | Target ADB port (default: `5555`). |
| `--check-adb-closed` | Check whether the TV's ADB port actively refuses connections. |

### Exit codes

| Code | Meaning |
|---|---|
| `0` | Success (verified, for install/recovery operations) |
| `1` | General failure |
| `2` | Invalid CLI usage / contradictory arguments |
| `3` | Unsupported device or compatibility blocker |
| `4` | ADB connection error |
| `5` | Toolchain, source build, or APK validation error |
| `6` | Installation failed (automatic recovery attempted if stock was disabled) |
| `7` | Installed, but post-install verification failed |
| `130` | Interrupted (`Ctrl+C`) |

---

## Recovery and troubleshooting

### Restoring the stock launcher

If `--disable-stock` was used and you want to revert:

```bash
# Pure Python (no adb binary needed):
cleandeploy 192.168.1.50 --recover

# Or specify the exact package:
cleandeploy 192.168.1.50 --restore-stock <STOCK_LAUNCHER_PACKAGE>

# Or run the pre-written POSIX recovery script (requires adb):
sh ~/.cleandeploy/192.168.1.50_recovery.sh
```

### Common issues

- **Connection refused or timeout**: Make sure the TV and computer are on the same network, USB debugging and Network debugging are on, and port `5555` is reachable.
- **CleanYourTV installed but Home still opens the stock launcher**: In default (keep-stock) mode on Google TV, Android keeps the stock launcher as the Home handler. Either open CleanYourTV from the app drawer, set it in TV settings, or re-run with `--disable-stock`.
- **Post-install security**: After setup, turn USB debugging and Network debugging off in Developer options, revoke debugging authorizations, and reboot the TV. Verify with `cleandeploy <TV_IP> --check-adb-closed`.

---

## Development

```bash
python3 -m pytest -q
python3 scripts/mutation_check.py
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [INTERFACES.md](INTERFACES.md), [docs/DEVICE_TEST.md](docs/DEVICE_TEST.md), [CONTRIBUTING.md](CONTRIBUTING.md), and [CHANGELOG.md](CHANGELOG.md).
