"""Device probing and information extraction via ADB."""

from __future__ import annotations

from dataclasses import dataclass
import re

from cleandeploy.adb.transport import AdbTransport
from cleandeploy.config import (
    KNOWN_STOCK_LAUNCHERS,
    TARGET_PACKAGE,
)


@dataclass(frozen=True)
class DeviceInfo:
    """Hardware, firmware, and launcher state probed from an Android device."""

    model: str
    device: str
    manufacturer: str
    android_release: str
    sdk: int
    build_id: str
    home_package: str | None
    home_claimants: tuple[str, ...]
    stock_launcher: str | None
    launcher_installed: bool
    adb_secure: str | None


def parse_home_package(output: str) -> str | None:
    """Extract package name from 'cmd package resolve-activity' output."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if not lines:
        return None
    last = lines[-1]
    if "/" in last:
        pkg = last.split("/", 1)[0].strip()
        return pkg or None
    return last or None


def parse_home_claimants(output: str) -> tuple[str, ...]:
    """Extract package names from 'cmd package query-activities' output."""
    claimants = set()
    for match in re.finditer(r"([A-Za-z0-9_.]+)/", output):
        pkg = match.group(1).strip()
        if pkg:
            claimants.add(pkg)
    return tuple(sorted(claimants))


def probe(transport: AdbTransport) -> DeviceInfo:
    """Query the device over the given transport and return DeviceInfo."""
    model = transport.shell("getprop ro.product.model").strip()
    device = transport.shell("getprop ro.product.device").strip()
    manufacturer = transport.shell("getprop ro.product.manufacturer").strip()
    android_release = transport.shell("getprop ro.build.version.release").strip()
    sdk_str = transport.shell("getprop ro.build.version.sdk").strip()
    build_id = transport.shell("getprop ro.build.display.id").strip()
    adb_secure_raw = transport.shell("getprop ro.adb.secure").strip()
    adb_secure = adb_secure_raw if adb_secure_raw else None

    sdk = 0
    if sdk_str.isdigit():
        sdk = int(sdk_str)

    # Check HOME resolution
    resolve_out = transport.shell(
        "cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME"
    )
    home_package = parse_home_package(resolve_out)

    # Query HOME claimants
    query_out = transport.shell(
        "cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.HOME"
    )
    home_claimants = parse_home_claimants(query_out)

    # Check if CleanYourTV is currently installed
    pm_list = transport.shell(f"pm list packages {TARGET_PACKAGE}")
    launcher_installed = f"package:{TARGET_PACKAGE}" in pm_list.split()

    # Determine stock launcher candidate
    stock_launcher: str | None = None
    if home_package and home_package in KNOWN_STOCK_LAUNCHERS:
        stock_launcher = home_package
    elif home_package == "android":
        # Chooser mode: if exactly one known stock launcher is among claimants, choose it
        known_found = [c for c in home_claimants if c in KNOWN_STOCK_LAUNCHERS]
        if len(known_found) == 1:
            stock_launcher = known_found[0]
    elif home_package == TARGET_PACKAGE:
        # Home already belongs to CleanYourTV
        stock_launcher = None

    return DeviceInfo(
        model=model,
        device=device,
        manufacturer=manufacturer,
        android_release=android_release,
        sdk=sdk,
        build_id=build_id,
        home_package=home_package,
        home_claimants=home_claimants,
        stock_launcher=stock_launcher,
        launcher_installed=launcher_installed,
        adb_secure=adb_secure,
    )
