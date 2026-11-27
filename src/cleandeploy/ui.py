"""Terminal UI presentation and user interaction for CleanDeploy."""

from __future__ import annotations

import sys
from typing import Protocol, runtime_checkable

from cleandeploy.device.apps import AppInfo
from cleandeploy.device.compat import Verdict
from cleandeploy.device.probe import DeviceInfo
from cleandeploy.discovery import validate_host
from cleandeploy.install.procedure import require_package_name
from cleandeploy.install.verify import VerificationReport


@runtime_checkable
class Presenter(Protocol):
    """Protocol for CLI user interface presentation and input."""

    def banner(self) -> None: ...
    def show_menu(self) -> str: ...
    def ask_tv_address(self, default: str | None = None) -> str: ...
    def ask_package_name(self, prompt_text: str) -> str: ...
    def step(self, index: int, total: int, title: str) -> None: ...
    def info(self, msg: str) -> None: ...
    def warn(self, msg: str) -> None: ...
    def error(self, msg: str, hint: str | None = None) -> None: ...
    def confirm(self, question: str, default: bool = False) -> bool: ...
    def show_device(self, info: DeviceInfo, verdict: Verdict) -> None: ...
    def show_apps(self, apps: list[AppInfo]) -> None: ...
    def show_plan(self, lines: list[str]) -> None: ...
    def show_report(self, report: VerificationReport) -> None: ...
    def show_completion(self, lines: list[str]) -> None: ...


BIG_ASCII_LOGO = r"""
  ____ _                  ____             _             
 / ___| | ___  __ _ _ __ |  _ \  ___ _ __ | | ___  _   _ 
| |   | |/ _ \/ _` | '_ \| | | |/ _ \ '_ \| |/ _ \| | | |
| |___| |  __/ (_| | | | | |_| |  __/ |_) | | (_) | |_| |
 \____|_|\___|\__,_|_| |_|____/ \___| .__/|_|\___/ \__, |
                                     |_|            |___/ 
            CleanDeploy | Android TV Launcher Tool
"""


class TerminalPresenter:
    """Standard terminal presenter using formatted text and ANSI colors."""

    def __init__(self, non_interactive: bool = False, use_color: bool = True) -> None:
        self.non_interactive = non_interactive
        self.use_color = use_color and sys.stdout.isatty()

    def _color(self, text: str, code: str) -> str:
        if not self.use_color:
            return text
        return f"\033[{code}m{text}\033[0m"

    def banner(self) -> None:
        print(self._color(BIG_ASCII_LOGO, "1;36"))

    def show_menu(self) -> str:
        """Display interactive commands menu and prompt for action."""
        if self.non_interactive:
            return "1"
        print(self._color("Available Commands & Actions:", "1;37"))
        print(self._color("  1) Install CleanYourTV", "1;32") + "       (safe default: stock kept enabled)")
        print(self._color("  2) Install & Disable Stock", "1;33") + "   (replaces stock Home with CleanYourTV)")
        print(self._color("  3) Uninstall CleanYourTV", "1;31") + "     (removes app & restores stock Home)")
        print(self._color("  4) Recover Stock Launcher", "1;35") + "    (re-enables stock Home activity)")
        print(self._color("  5) TV Status & Probe", "1;34") + "         (display specs & active Home package)")
        print(self._color("  6) Check Port 5555 Security", "1;36") + "  (verifies if ADB port is closed)")
        print(self._color("  7) List Installed Apps", "1;37") + "       (view installed apps & their status)")
        print(self._color("  8) Disable an App", "1;33") + "            (disable a specific package by name)")
        print(self._color("  9) Enable an App", "1;32") + "             (re-enable a disabled package)")
        print(self._color("  q) Quit", "37"))
        print()
        while True:
            try:
                choice = input("Select an action [1-9, or q to quit]: ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                print()
                return "q"
            if choice in ("1", "2", "3", "4", "5", "6", "7", "8", "9", "q"):
                return choice
            print("Please enter a number between 1 and 9, or 'q' to quit.")

    def ask_tv_address(self, default: str | None = None) -> str:
        prompt_suffix = f" [{default}]" if default else ""
        prompt = f"Enter TV IP address or hostname{prompt_suffix}: "
        while True:
            if self.non_interactive:
                if default:
                    return validate_host(default)
                raise ValueError("Non-interactive mode requires a TV address or default.")
            try:
                raw = input(prompt).strip()
            except (EOFError, KeyboardInterrupt):
                print()
                raise KeyboardInterrupt from None

            val = raw or default or ""
            try:
                valid = validate_host(val)
                return valid
            except ValueError as err:
                self.error(f"Invalid address: {err}")

    def ask_package_name(self, prompt_text: str) -> str:
        while True:
            if self.non_interactive:
                raise ValueError("Non-interactive mode requires a package name.")
            try:
                raw = input(f"{prompt_text}: ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                raise KeyboardInterrupt from None
            try:
                return require_package_name(raw)
            except ValueError as err:
                self.error(f"Invalid package name: {err}")

    def step(self, index: int, total: int, title: str) -> None:
        tag = self._color(f"[{index}/{total}]", "1;34")
        step_title = self._color(title, "1")
        print(f"\n{tag} {step_title}")

    def info(self, msg: str) -> None:
        tag = self._color("•", "32")
        print(f"  {tag} {msg}")

    def warn(self, msg: str) -> None:
        tag = self._color("WARNING:", "1;33")
        print(f"  {tag} {msg}")

    def error(self, msg: str, hint: str | None = None) -> None:
        tag = self._color("ERROR:", "1;31")
        print(f"  {tag} {msg}", file=sys.stderr)
        if hint:
            hint_tag = self._color("Hint:", "36")
            print(f"  {hint_tag} {hint}", file=sys.stderr)

    def confirm(self, question: str, default: bool = False) -> bool:
        if self.non_interactive:
            return True
        choices = " [Y/n]: " if default else " [y/N]: "
        try:
            raw = input(f"\n{question}{choices}").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return False

        if not raw:
            return default
        return raw in ("y", "yes")

    def show_device(self, info: DeviceInfo, verdict: Verdict) -> None:
        print(self._color("\n--- Target Device Details ---", "1;37"))
        print(f"  Manufacturer : {info.manufacturer or 'Unknown'}")
        print(f"  Model        : {info.model or 'Unknown'} ({info.device or 'Unknown'})")
        print(f"  Android SDK  : API {info.sdk} (Release {info.android_release or 'Unknown'})")
        print(f"  Build ID     : {info.build_id or 'Unknown'}")
        print(f"  Current Home : {info.home_package or 'None'}")
        print(f"  Stock Target : {info.stock_launcher or 'None (Keep/Upgrade)'}")
        print(f"  ADB Security : {info.adb_secure if info.adb_secure is not None else 'Unspecified'}")

        if verdict.warnings:
            print(self._color("\n  Compatibility Warnings:", "33"))
            for w in verdict.warnings:
                print(f"    - {w}")

        if verdict.blockers:
            print(self._color("\n  Compatibility Blockers:", "1;31"))
            for b in verdict.blockers:
                print(f"    - {b}")
        print()

    def show_apps(self, apps: list[AppInfo]) -> None:
        print(self._color("\n--- Installed Apps ---", "1;37"))
        if not apps:
            print("  (no matching packages found)")
            print()
            return
        for idx, app in enumerate(apps, start=1):
            state = self._color("enabled ", "32") if app.enabled else self._color("disabled", "31")
            print(f"  {idx:>3}. [{state}] {app.package}")
        print(f"\n  Total: {len(apps)} package(s)\n")

    def show_plan(self, lines: list[str]) -> None:
        print(self._color("\n--- Proposed Actions ---", "1;37"))
        for line in lines:
            print(f"  {line}")
        print()

    def show_report(self, report: VerificationReport) -> None:
        print(self._color("\n--- Post-Install Verification ---", "1;37"))
        for c in report.checks:
            status = self._color("PASS", "1;32") if c.passed else self._color("FAIL", "1;31")
            print(f"  [{status}] {c.name}: {c.detail}")
        print()

    def show_completion(self, lines: list[str]) -> None:
        print(self._color("\n=== Installation Complete ===", "1;32"))
        for line in lines:
            print(f"  {line}")
        print()
