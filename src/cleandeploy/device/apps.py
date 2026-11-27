"""Device application listing and safe package enable/disable helpers."""

from __future__ import annotations

from dataclasses import dataclass
import logging

from cleandeploy.adb.transport import AdbTransport
from cleandeploy.install.procedure import require_package_name

logger = logging.getLogger("cleandeploy.device.apps")

# Core Android packages that must never be disabled via CleanDeploy.
CRITICAL_SYSTEM_PACKAGES: frozenset[str] = frozenset(
    {
        "android",
        "com.android.systemui",
        "com.android.settings",
        "com.android.providers.settings",
    }
)


@dataclass(frozen=True)
class AppInfo:
    """Represents an installed Android package and its enabled state."""

    package: str
    enabled: bool = True


def _parse_package_list(output: str) -> list[str]:
    """Parse `pm list packages` output into sorted, validated package names."""
    packages: list[str] = []
    seen: set[str] = set()
    for raw_line in output.replace("\r", "\n").splitlines():
        line = raw_line.strip()
        if not line.startswith("package:"):
            continue
        pkg = line[len("package:") :].strip()
        # Some Android versions output `package:/path/to/base.apk=com.example` with -f,
        # though we don't pass -f. Handle cleanly just in case.
        if "=" in pkg:
            pkg = pkg.rsplit("=", 1)[-1].strip()
        if not pkg or pkg in seen:
            continue
        try:
            require_package_name(pkg)
        except ValueError:
            continue
        seen.add(pkg)
        packages.append(pkg)
    return sorted(packages)


def list_apps(
    transport: AdbTransport,
    *,
    include_system: bool = False,
    only_disabled: bool = False,
) -> list[AppInfo]:
    """List packages installed on the TV along with their enabled/disabled state."""
    disabled_out = transport.shell("pm list packages -d")
    disabled_set = set(_parse_package_list(disabled_out))

    if only_disabled:
        return [AppInfo(package=pkg, enabled=False) for pkg in sorted(disabled_set)]

    cmd = "pm list packages" if include_system else "pm list packages -3"
    all_out = transport.shell(cmd)
    packages = _parse_package_list(all_out)
    return [AppInfo(package=pkg, enabled=(pkg not in disabled_set)) for pkg in packages]


def disable_app(transport: AdbTransport, package: str) -> tuple[bool, str]:
    """Disable an app for user 0 (`pm disable-user --user 0`).

    Refuses invalid package names and critical Android system packages.
    """
    if package in CRITICAL_SYSTEM_PACKAGES:
        return False, f"Refusing to disable critical system package {package}."
    pkg = require_package_name(package)

    logger.info("Disabling package %s", pkg)
    out = transport.shell(f"pm disable-user --user 0 {pkg}").strip()
    lower = out.lower()
    if "exception" in lower or "error" in lower or "failure" in lower or "unknown package" in lower:
        return False, f"Failed to disable {pkg}: {out or 'unknown error'}"
    if "disabled" in lower or not out:
        return True, f"Disabled {pkg}."
    return True, f"Disabled {pkg}: {out}"


def enable_app(transport: AdbTransport, package: str) -> tuple[bool, str]:
    """Re-enable a disabled app for user 0 (`pm enable --user 0`)."""
    pkg = require_package_name(package)
    logger.info("Enabling package %s", pkg)
    out = transport.shell(f"pm enable --user 0 {pkg}").strip()
    lower = out.lower()
    if "exception" in lower or "error" in lower or "failure" in lower or "unknown package" in lower:
        return False, f"Failed to enable {pkg}: {out or 'unknown error'}"
    if "enabled" in lower or not out:
        return True, f"Enabled {pkg}."
    return True, f"Enabled {pkg}: {out}"
