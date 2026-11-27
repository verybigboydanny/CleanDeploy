# Changelog

All notable changes to CleanDeploy will be documented here.

## [0.1.0] - 2026-11-27

### Added

- Pure-Python ADB over TCP transport using `adb-shell`, with chunked MD5-verified APK push. No external `adb` binary required.
- Device compatibility check: refuses Android below API 26, Fire TV, non-Android platforms, and setup-wizard Home conflicts when disabling stock.
- Installation engine matching the upstream CleanYourTV procedure (pinned commit `7b7666ad05a3a62ba25768c51fbf06e9c4e67da5`):
  - Stock launcher left enabled by default.
  - `--disable-stock` requires explicit confirmation, writes a POSIX recovery script to `~/.cleandeploy/<host>_recovery.sh` beforehand, and auto-rolls back on failure or interruption.
- Post-install verification: checks package presence, Home resolution, foreground activity, and staging file cleanup independently from the install step.
- Interactive terminal menu with ASCII banner when invoked with no arguments.
- Commands: `--status`, `--recover`, `--restore-stock`, `--uninstall`, `--check-adb-closed`.
- App management: `--list-apps` (with `--all-apps` and `--disabled-apps`), `--disable-app` (critical system package protection), `--enable-app`.
- APK sourcing: bundled SHA-256 verified APK, `--apk PATH`, or build from pinned upstream source (requires JDK 17 and Android SDK 34).
