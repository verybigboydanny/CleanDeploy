"""Device command sequence transcribed from upstream CleanYourTV.

Authoritative source: docs/reference/upstream-build-and-install.sh.7b7666a.txt (pinned commit).
tests/test_reference_audit.py checks these strings against that file. Do not edit a command here
without re-reading the reference.
"""

from __future__ import annotations

import re

from cleandeploy.config import (
    HOME_KEY_SERVICE,
    INPUT_KEY_SERVICE,
    PERMISSION_FINE_LOCATION,
    PERMISSION_WRITE_SECURE,
    REMOTE_STAGING_PATH,
    TARGET_ACTIVITY,
    TARGET_PACKAGE,
)

CMD_INSTALL_APK = f"pm install -r {REMOTE_STAGING_PATH}; rm -f {REMOTE_STAGING_PATH}"

CMD_REFRESH_AND_FORCE_STOP = (
    's=$(settings get secure enabled_accessibility_services); '
    'a=$(settings get secure accessibility_enabled); '
    f'am force-stop {TARGET_PACKAGE}; '
    f'case "$s" in *{TARGET_PACKAGE}*) '
    'settings put secure enabled_accessibility_services ""; '
    'settings put secure enabled_accessibility_services "$s"; '
    'settings put secure accessibility_enabled "$a" ;; esac'
)

CMD_START_LAUNCHER_DEFAULT = (
    f"am start -W -a android.intent.action.MAIN -c android.intent.category.HOME -n {TARGET_ACTIVITY}"
)

CMD_START_LAUNCHER_REDIRECT = f"am start -W -n {TARGET_ACTIVITY}"

CMD_GRANT_LOCATION = (
    f"pm grant {TARGET_PACKAGE} {PERMISSION_FINE_LOCATION} 2>/dev/null; echo location-granted"
)

CMD_COMPILE_PACKAGE = f"cmd package compile -m speed -f {TARGET_PACKAGE}"

CMD_SET_HOME_ACTIVITY = f"cmd package set-home-activity --user 0 {TARGET_ACTIVITY}"

CMD_RESOLVE_HOME = (
    "cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME"
)

CMD_QUERY_HOME_CLAIMANTS = (
    "cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.HOME"
)

PACKAGE_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")


def require_package_name(pkg: str) -> str:
    """Return pkg if it is a plain dotted Android package name, else raise ValueError.

    Everything interpolated into a TV shell command must pass this: no spaces, quotes or shell metacharacters.
    """
    if not isinstance(pkg, str) or not PACKAGE_NAME_RE.fullmatch(pkg):
        raise ValueError(f"Not a valid Android package name: {pkg!r}")
    return pkg


def make_disable_stock_command(stock_package: str | None) -> str:
    """Return command to disable stock launcher, or echo if none."""
    if not stock_package or stock_package == "none":
        return "echo stock launcher left alone"
    return f"pm disable-user --user 0 {require_package_name(stock_package)}"


def make_enable_stock_command(stock_package: str) -> str:
    """Upstream rollback_home step 1: put the stock launcher back."""
    return f"pm enable --user 0 {require_package_name(stock_package)}"


def make_restore_home_command(stock_package: str) -> str:
    """Upstream rollback_home step 2.

    The component is resolved ON the TV, because set-home-activity needs pkg/activity on Android 9.
    """
    pkg = require_package_name(stock_package)
    return (
        "cmd package set-home-activity --user 0 "
        f"$(cmd package resolve-activity --brief -a android.intent.action.MAIN "
        f"-c android.intent.category.HOME {pkg} | tail -n 1)"
    )


def make_enable_service_command(service_name: str) -> str:
    """Return command to enable InputKeyService or HomeKeyService accessibility helper."""
    svc = f"{TARGET_PACKAGE}/.{service_name}"
    return (
        f"cmd appops set {TARGET_PACKAGE} AUTO_START allow 2>/dev/null; "
        f"cmd appops set {TARGET_PACKAGE} APP_AUTO_START allow 2>/dev/null; "
        "appops write-settings 2>/dev/null; "
        "s=$(settings get secure enabled_accessibility_services); "
        f'case "$s" in *{service_name}*) '
        "settings put secure enabled_accessibility_services ''; "
        "settings put secure accessibility_enabled 0; sleep 1; "
        'settings put secure enabled_accessibility_services "$s" ;; '
        f"null|'') settings put secure enabled_accessibility_services {svc} ;; "
        f'*) settings put secure enabled_accessibility_services "$s:{svc}" ;; esac; '
        f"settings put secure accessibility_enabled 1; echo {service_name} enabled"
    )


def make_write_secure_settings_command(enable: bool) -> tuple[str, str]:
    """Return (command, marker) for managing WRITE_SECURE_SETTINGS permission.

    Byte-for-byte what upstream's shell expands $STEP to (no stray whitespace).
    """
    read_step = (
        f's=$(dumpsys package {TARGET_PACKAGE}) && case "$s" in *"DUMP TIMEOUT"*) ;; '
        f'*"{PERMISSION_WRITE_SECURE}: granted=true"*)'
    )
    if enable:
        cmd = f"pm grant {TARGET_PACKAGE} {PERMISSION_WRITE_SECURE} && {read_step} echo restore-granted ;; esac"
        return cmd, "restore-granted"
    cmd = (
        f"pm revoke {TARGET_PACKAGE} {PERMISSION_WRITE_SECURE}; "
        f'{read_step} ;; *"{PERMISSION_WRITE_SECURE}"*) echo secure-settings-revoked ;; esac'
    )
    return cmd, "secure-settings-revoked"
