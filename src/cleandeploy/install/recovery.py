"""Stock-launcher recovery: offline script, and a pure-Python restore that mirrors upstream rollback_home.

Upstream reference: docs/reference/upstream-build-and-install.sh.7b7666a.txt, function rollback_home().
Success is judged exactly as upstream does: after re-enabling the stock launcher and setting it as Home,
Home must resolve to "<stock>/...". A substring match is not accepted.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
from pathlib import Path
import re
import shlex
from typing import Callable

from cleandeploy.adb.transport import AdbTransport
from cleandeploy.config import (
    CLEANDEPLOY_DIR,
    DEFAULT_ADB_PORT,
    KNOWN_STOCK_LAUNCHERS,
    TARGET_PACKAGE,
)
from cleandeploy.install.procedure import (
    CMD_RESOLVE_HOME,
    make_enable_stock_command,
    make_restore_home_command,
    require_package_name,
)

logger = logging.getLogger("cleandeploy.install.recovery")

HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


@dataclass(frozen=True)
class RestoreResult:
    """Outcome of a stock-launcher restore attempt. ok is True only if Home resolves to the stock launcher."""

    ok: bool
    home_now: str
    detail: str


def _last_line(output: str) -> str:
    lines = [ln.strip() for ln in output.replace("\r", "\n").splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def _shell_with_one_reconnect(transport: AdbTransport, command: str, timeout_s: float = 60.0) -> str:
    """Run one command; if the link dropped, reconnect once and retry once."""
    try:
        return transport.shell(command, timeout_s=timeout_s)
    except Exception as first:
        logger.warning("Shell failed during recovery (%s); reconnecting once", first)
        try:
            transport.close()
        except Exception:
            pass
        transport.connect()
        return transport.shell(command, timeout_s=timeout_s)


def restore_stock(
    transport: AdbTransport,
    stock_package: str,
    notify: Callable[[str], None] | None = None,
) -> RestoreResult:
    """Re-enable the stock launcher, make it Home again, and verify. Never raises."""

    def say(msg: str) -> None:
        logger.warning(msg)
        if notify:
            notify(msg)

    try:
        pkg = require_package_name(stock_package)
    except ValueError as exc:
        return RestoreResult(False, "", f"Refusing to restore: {exc}")

    say(f"Recovery: re-enabling {pkg} and setting it as Home...")
    try:
        _shell_with_one_reconnect(transport, make_enable_stock_command(pkg))
        _shell_with_one_reconnect(transport, make_restore_home_command(pkg))
        home_now = _last_line(_shell_with_one_reconnect(transport, CMD_RESOLVE_HOME))
    except Exception as exc:  # connection could not be re-established
        return RestoreResult(False, "", f"The TV could not be reached during recovery: {exc}")

    if home_now.startswith(f"{pkg}/"):
        return RestoreResult(True, home_now, f"{pkg} owns Home again.")
    return RestoreResult(
        False,
        home_now,
        f"Recovery incomplete: Home resolves to {home_now or 'nothing'}, not {pkg}.",
    )


def build_recovery_script(host: str, port: int, stock_package: str) -> str:
    """Return a POSIX sh script that restores the stock launcher using the adb binary.

    Only a validated package name and host are embedded; the host/port pair is shell-quoted.
    """
    pkg = require_package_name(stock_package)
    if not HOST_RE.fullmatch(host):
        raise ValueError(f"Refusing to write a recovery script for odd host {host!r}")
    if not 0 < int(port) < 65536:
        raise ValueError(f"Invalid port {port!r}")
    target = shlex.quote(f"{host}:{int(port)}")
    return f"""#!/bin/sh
# CleanDeploy recovery for {host}. Restores the stock launcher {pkg}.
# Requires the Android platform-tools `adb` binary on this computer.
# Without adb:  cleandeploy {host} --port {int(port)} --restore-stock {pkg}
set -u
TARGET={target}
if ! command -v adb >/dev/null 2>&1; then
  echo "adb was not found. Install platform-tools, or run: cleandeploy {host} --port {int(port)} --restore-stock {pkg}" >&2
  exit 2
fi
adb connect "$TARGET" >/dev/null 2>&1 || true
echo "Re-enabling {pkg} on $TARGET ..."
adb -s "$TARGET" shell '{make_enable_stock_command(pkg)}'
adb -s "$TARGET" shell '{make_restore_home_command(pkg)}'
echo "Home now resolves to:"
adb -s "$TARGET" shell '{CMD_RESOLVE_HOME}' | tail -n 1
"""


def write_recovery_script(
    host: str,
    stock_package: str | None,
    original_home: str | None = None,
    port: int = DEFAULT_ADB_PORT,
) -> Path:
    """Save the recovery script under ~/.cleandeploy and return its path.

    stock_package must be the package that will actually be disabled. There is no fallback guess:
    original_home is accepted only for call compatibility and is never used to pick a package.
    """
    if not stock_package or stock_package == "none":
        raise ValueError("No stock launcher selected; there is nothing to recover and no recovery script is written.")
    content = build_recovery_script(host, port, stock_package)
    state_dir = Path.home() / CLEANDEPLOY_DIR
    state_dir.mkdir(parents=True, exist_ok=True)
    path = state_dir / f"{re.sub(r'[^A-Za-z0-9._-]', '_', host)}_recovery.sh"
    tmp = path.with_suffix(".sh.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o700)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(content)
    os.replace(tmp, path)
    return path


def auto_detect_stock_launcher(transport: AdbTransport) -> str | None:
    """Auto-detect which known stock launcher belongs to this TV."""
    # 1. Check disabled packages first (if already disabled)
    try:
        disabled_out = _shell_with_one_reconnect(transport, "pm list packages -d")
        for pkg in KNOWN_STOCK_LAUNCHERS:
            if f"package:{pkg}" in disabled_out.split():
                return pkg
    except Exception:
        pass

    # 2. Check HOME claimants from query-activities
    try:
        claimants_out = _shell_with_one_reconnect(
            transport,
            "cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.HOME",
        )
        for pkg in KNOWN_STOCK_LAUNCHERS:
            if pkg in claimants_out:
                return pkg
    except Exception:
        pass

    # 3. Check installed packages on TV
    try:
        for pkg in KNOWN_STOCK_LAUNCHERS:
            pm_out = _shell_with_one_reconnect(transport, f"pm list packages {pkg}")
            if f"package:{pkg}" in pm_out.split():
                return pkg
    except Exception:
        pass

    return None


def uninstall_cleanyourtv(
    transport: AdbTransport,
    stock_package: str | None = None,
    notify: Callable[[str], None] | None = None,
) -> RestoreResult:
    """Safely uninstall CleanYourTV from TV: restore stock Home launcher and remove package."""

    def say(msg: str) -> None:
        logger.info(msg)
        if notify:
            notify(msg)

    target_stock = stock_package
    if not target_stock or target_stock == "auto":
        target_stock = auto_detect_stock_launcher(transport)

    if target_stock:
        try:
            pkg = require_package_name(target_stock)
            say(f"Re-enabling stock launcher {pkg} and setting as Home...")
            _shell_with_one_reconnect(transport, make_enable_stock_command(pkg))
            _shell_with_one_reconnect(transport, make_restore_home_command(pkg))
        except Exception as exc:
            return RestoreResult(False, "", f"Failed to restore stock launcher {target_stock}: {exc}")
    else:
        say("Notice: No stock launcher identified. Proceeding with uninstall...")

    say(f"Uninstalling {TARGET_PACKAGE} from TV...")
    try:
        _shell_with_one_reconnect(transport, f"pm uninstall {TARGET_PACKAGE}")
    except Exception as exc:
        return RestoreResult(False, "", f"Failed to uninstall {TARGET_PACKAGE}: {exc}")

    try:
        home_now = _last_line(_shell_with_one_reconnect(transport, CMD_RESOLVE_HOME))
    except Exception as exc:
        return RestoreResult(False, "", f"TV could not be reached after uninstall: {exc}")

    if TARGET_PACKAGE in home_now:
        return RestoreResult(
            False,
            home_now,
            f"Uninstall finished but Home still resolves to {home_now}.",
        )

    return RestoreResult(
        True,
        home_now,
        f"CleanYourTV uninstalled successfully. Current Home: {home_now or 'Default'}.",
    )

