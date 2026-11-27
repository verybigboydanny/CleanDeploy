"""Installation execution engine.

Mirrors the device-side flow of upstream launcher/build-and-install.sh (pinned reference:
docs/reference/upstream-build-and-install.sh.7b7666a.txt).

Safety properties enforced here:
  * The Home check is always performed and the ACTUAL result is reported; nothing is substituted.
  * An empty answer from the TV is a failure, never a pass.
  * Once `pm disable-user` has been issued, ANY failure (including Ctrl+C and a dropped connection)
    triggers recovery of the stock launcher before the error is re-raised.
  * The stock launcher is only touched when the caller names an exact package to disable.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
import re
from typing import Callable

from cleandeploy.adb.transport import AdbTransport
from cleandeploy.config import (
    DEFAULT_ADB_PORT,
    REMOTE_STAGING_PATH,
    SETUPWRAITH_PACKAGE,
    TARGET_PACKAGE,
)
from cleandeploy.device.probe import DeviceInfo, parse_home_claimants
from cleandeploy.errors import CleanDeployError, InstallError
from cleandeploy.install.procedure import (
    CMD_COMPILE_PACKAGE,
    CMD_GRANT_LOCATION,
    CMD_INSTALL_APK,
    CMD_QUERY_HOME_CLAIMANTS,
    CMD_REFRESH_AND_FORCE_STOP,
    CMD_RESOLVE_HOME,
    CMD_SET_HOME_ACTIVITY,
    CMD_START_LAUNCHER_DEFAULT,
    CMD_START_LAUNCHER_REDIRECT,
    make_disable_stock_command,
    make_enable_service_command,
    make_write_secure_settings_command,
    require_package_name,
)
from cleandeploy.install.recovery import restore_stock, write_recovery_script

__all__ = [
    "InstallOutcome",
    "install_launcher",
    "rollback_stock_launcher",
    "write_recovery_script",
]

logger = logging.getLogger("cleandeploy.install.engine")

HOME_OURS = "ours"
HOME_CHOOSER_HANDOVER = "chooser_handover"
HOME_STOCK_KEPT = "stock_kept"


@dataclass(frozen=True)
class InstallOutcome:
    """What actually happened on the TV. Every field is read from the TV, never defaulted."""

    home_state: str  # HOME_OURS | HOME_CHOOSER_HANDOVER | HOME_STOCK_KEPT
    home_component: str  # last line of the TV's own Home resolution; never empty on success
    set_home_ok: bool  # set-home-activity answered "Success"
    stock_disabled: str | None  # package disabled by this run, or None
    secure_marker: str  # marker the WRITE_SECURE_SETTINGS step had to print
    secure_ack: bool  # that marker was seen as a line of its own
    recovery_script: Path | None  # only written when a stock launcher is to be disabled


def _sh(transport: AdbTransport, command: str, timeout_s: float = 120.0) -> str:
    """Run one command and normalise CRLF, as upstream does with tr -d '\\r'."""
    return transport.shell(command, timeout_s=timeout_s).replace("\r\n", "\n").replace("\r", "\n")


def _last_line(output: str) -> str:
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def _query_home(transport: AdbTransport) -> str:
    """Home's owner as 'pkg/activity', or '' when the TV cannot be reached (upstream query_home)."""
    try:
        return _last_line(_sh(transport, CMD_RESOLVE_HOME))
    except Exception as exc:
        logger.warning("Could not read Home owner: %s", exc)
        return ""


def rollback_stock_launcher(transport: AdbTransport, stock_package: str | None) -> bool:
    """Re-enable the stock launcher and confirm it owns Home again. True only if confirmed."""
    if not stock_package or stock_package == "none":
        return False
    return restore_stock(transport, stock_package).ok


def install_launcher(
    transport: AdbTransport,
    apk_path: Path,
    device_info: DeviceInfo,
    stock_launcher: str | None = None,
    keep_stock: bool = False,
    input_key_service: bool = False,
    home_key_service: bool = False,
    restore_key_services: bool = False,
    progress_cb: Callable[[str], None] | None = None,
    host: str = "tv",
    port: int = DEFAULT_ADB_PORT,
) -> InstallOutcome:
    """Install CleanYourTV and make the TV's state explicit in the returned InstallOutcome.

    stock_launcher is the exact package to disable; None/'none' (or keep_stock=True) disables nothing.
    """

    def notify(msg: str) -> None:
        logger.info(msg)
        if progress_cb:
            progress_cb(msg)

    # ---- Decide, before changing anything, whether a stock launcher will be disabled -----------------------
    target_stock: str | None = None
    if not keep_stock and stock_launcher and stock_launcher != "none":
        try:
            target_stock = require_package_name(stock_launcher)
        except ValueError as exc:
            raise InstallError(f"Refusing to disable {stock_launcher!r}: {exc}. Nothing was changed.") from exc
        if target_stock in (TARGET_PACKAGE, SETUPWRAITH_PACKAGE):
            raise InstallError(f"Refusing to disable {target_stock}. Nothing was changed.")
    keep_stock_home = target_stock is None  # upstream KEEP_STOCK_HOME: stock stays; a non-ours Home is accepted

    recovery_script: Path | None = None
    if target_stock:
        try:
            recovery_script = write_recovery_script(host, target_stock, None, port)
        except (OSError, ValueError) as exc:
            raise InstallError(
                f"Cannot write the recovery script ({exc}); refusing to disable the stock launcher. Nothing was changed."
            ) from exc
        notify(f"Recovery script saved to {recovery_script} (restores {target_stock}).")

    # ---- Push and install (stock launcher untouched up to here, as upstream) ---------------------------------
    notify(f"Pushing CleanYourTV APK ({apk_path.name}) to TV...")
    transport.push_file(str(apk_path), REMOTE_STAGING_PATH)
    notify("APK pushed and verified with MD5 checksum.")

    notify("Installing CleanYourTV package on TV...")
    install_out = _sh(transport, CMD_INSTALL_APK, timeout_s=120.0)
    if "Success" not in install_out:
        if "INSTALL_FAILED_OLDER_SDK" in install_out:
            raise InstallError(
                "pm install refused the APK as too new for this TV (INSTALL_FAILED_OLDER_SDK).",
                hint="The TV runs an older SDK than the launcher's minSdk. The stock launcher was left untouched.",
            )
        raise InstallError(
            f"pm install failed: {install_out.strip() or 'no answer from the TV'}",
            hint="Check whether TV storage is full or sideloading is blocked. The stock launcher was left untouched.",
        )
    notify("Package installed.")

    notify("Stopping any running instance and refreshing accessibility services...")
    _sh(transport, CMD_REFRESH_AND_FORCE_STOP)

    # ---- Start the new launcher BEFORE the stock one is touched (upstream #239) ------------------------------
    notify("Starting CleanYourTV activity...")
    start_cmd = CMD_START_LAUNCHER_REDIRECT if target_stock is None else CMD_START_LAUNCHER_DEFAULT
    start_out = _sh(transport, start_cmd, timeout_s=60.0)
    if "Status: ok" not in start_out or re.search(r"^Error", start_out, re.IGNORECASE | re.MULTILINE):
        raise InstallError(
            f"The new launcher activity failed to start: {start_out.strip() or 'no answer from the TV'}",
            hint="The stock launcher was left enabled. Look at the TV screen for an error dialog.",
        )
    notify("Launcher started (Status: ok).")

    notify("Granting location permission and compiling the speed profile...")
    _sh(transport, CMD_GRANT_LOCATION)
    _sh(transport, CMD_COMPILE_PACKAGE, timeout_s=300.0)  # upstream allows 120 s; compile can be slower on weak TVs

    # ---- Protected region: from here a failure can leave the TV without a usable Home ------------------------
    disable_issued = False
    home_state = ""
    home_component = ""
    set_home_ok = False
    try:
        if target_stock:
            notify(f"Disabling stock launcher ({target_stock})...")
            disable_issued = True  # set BEFORE sending: a dropped link mid-command leaves the state unknown
            _sh(transport, make_disable_stock_command(target_stock))
        else:
            notify("Stock launcher left enabled.")

        # set-home-activity is read on its own, as upstream does (#4068)
        try:
            set_home_out = _sh(transport, CMD_SET_HOME_ACTIVITY)
        except Exception as exc:
            logger.warning("set-home-activity gave no answer: %s", exc)
            set_home_out = ""
        set_home_ok = "Success" in set_home_out

        home_component = _query_home(transport)
        home_pkg = home_component.split("/", 1)[0].strip()

        if home_pkg == "android" and set_home_ok:
            try:
                claimants = parse_home_claimants(_sh(transport, CMD_QUERY_HOME_CLAIMANTS))
            except Exception:
                claimants = ()
            if TARGET_PACKAGE in claimants:
                home_state = HOME_CHOOSER_HANDOVER
        if not home_state and home_pkg == TARGET_PACKAGE:
            home_state = HOME_OURS
        if not home_state:
            if home_component and keep_stock_home:
                home_state = HOME_STOCK_KEPT
            else:
                if not home_component:
                    msg = "The TV stopped answering while Home was being switched, so the outcome is unknown."
                else:
                    msg = f"Home resolves to {home_component}, not to CleanYourTV."
                    if target_stock:
                        msg += (
                            " On Google TV this usually means com.google.android.tungsten.setupwraith also claims Home."
                        )
                raise InstallError(msg)
    except BaseException as exc:
        if not disable_issued:
            raise
        result = restore_stock(transport, target_stock or "", notify)
        state = result.detail
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            notify(f"Interrupted. {state}")
            raise
        base = exc.message if isinstance(exc, CleanDeployError) else f"{type(exc).__name__}: {exc}"
        if result.ok:
            hint = "Your original launcher is Home again. CleanYourTV is still installed; nothing else was changed."
        else:
            hint = (
                f"RECOVER NOW: cleandeploy {host} --port {port} --restore-stock {target_stock}"
                + (f"  or  sh {recovery_script}" if recovery_script else "")
            )
        raise InstallError(f"{base} {state}", hint=hint) from exc

    if home_state == HOME_OURS:
        notify(f"Home resolves to {home_component} (CleanYourTV).")
    elif home_state == HOME_CHOOSER_HANDOVER:
        notify(
            "Home is Android's chooser; set-home-activity reported Success and CleanYourTV is a registered HOME "
            "candidate (a second launcher also claims Home), so the handover is kept."
        )
    else:
        notify(
            f"Home stays {home_component}: the stock launcher was kept as requested. CleanYourTV is installed "
            "but is NOT the default Home."
        )

    # ---- Optional helpers and WRITE_SECURE_SETTINGS: outside the rollback region on purpose ----------------
    # The launcher is already Home here; undoing the handover because a helper failed would make things worse.
    secure_marker = ""
    secure_ack = False
    try:
        if input_key_service:
            notify("Enabling InputKeyService accessibility helper...")
            _sh(transport, make_enable_service_command("InputKeyService"))
        if home_key_service:
            notify("Enabling HomeKeyService accessibility helper...")
            _sh(transport, make_enable_service_command("HomeKeyService"))
        sec_cmd, secure_marker = make_write_secure_settings_command(restore_key_services)
        sec_out = _sh(transport, sec_cmd)
    except Exception as exc:
        raise InstallError(
            f"CleanYourTV is installed (Home: {home_component}) but a follow-up step failed: {exc}",
            hint="Re-run CleanDeploy once the TV answers; the launcher itself is in place.",
        ) from exc
    # Only a line that is the marker and nothing else counts (upstream ACK_FOUND loop).
    secure_ack = any(line.strip() == secure_marker for line in sec_out.splitlines())
    if secure_ack:
        notify(f"WRITE_SECURE_SETTINGS state confirmed ({secure_marker}).")
    else:
        notify(
            f"WARNING: WRITE_SECURE_SETTINGS state NOT confirmed ('{secure_marker}' missing). "
            "The launcher is installed; this is reported as a verification failure."
        )

    return InstallOutcome(
        home_state=home_state,
        home_component=home_component,
        set_home_ok=set_home_ok,
        stock_disabled=target_stock,
        secure_marker=secure_marker,
        secure_ack=secure_ack,
        recovery_script=recovery_script,
    )
