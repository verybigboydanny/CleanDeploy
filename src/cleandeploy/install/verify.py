"""Post-installation verification.

Independent of the engine: every check reads fresh state from the TV. A check that cannot get an answer FAILS;
no check passes by default.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import re

from cleandeploy.adb.transport import AdbTransport
from cleandeploy.config import REMOTE_STAGING_PATH, TARGET_PACKAGE
from cleandeploy.device.probe import parse_home_claimants
from cleandeploy.install.procedure import CMD_QUERY_HOME_CLAIMANTS, CMD_RESOLVE_HOME

logger = logging.getLogger("cleandeploy.install.verify")

RESUMED_RE = re.compile(r"([A-Za-z][A-Za-z0-9_.]*)/([A-Za-z0-9_.$]+)")


@dataclass(frozen=True)
class Check:
    """A single post-install verification check."""

    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class VerificationReport:
    """Aggregate result of post-install verification.

    home_component / home_is_cleanyourtv describe what the TV itself reported for Home, so callers never
    have to assume it. passed is True only if every check passed.
    """

    checks: tuple[Check, ...]
    passed: bool
    home_component: str = ""
    home_is_cleanyourtv: bool = False


def _norm(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _last_line(text: str) -> str:
    lines = [ln.strip() for ln in _norm(text).splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def resumed_components(dump: str) -> list[str]:
    """Return 'pkg/activity' tokens found on lines that mention a resumed activity."""
    found: list[str] = []
    for line in _norm(dump).splitlines():
        if "resumedactivity" in line.lower():
            for pkg, act in RESUMED_RE.findall(line):
                found.append(f"{pkg}/{act}")
    return found


def verify_installation(
    transport: AdbTransport,
    stock_launcher_disabled: str | None = None,
    keep_stock: bool = False,
    *,
    stock_launcher_kept: str | None = None,
    set_home_ok: bool | None = None,
    secure_ack: bool | None = None,
    secure_marker: str = "",
) -> VerificationReport:
    """Run the post-install checks against the TV.

    stock_launcher_disabled: package this run disabled (check 4 requires it to be disabled).
    stock_launcher_kept: package that must still be enabled (keep-stock mode).
    set_home_ok: whether set-home-activity answered Success (needed to accept Android's chooser).
    secure_ack: engine's WRITE_SECURE_SETTINGS acknowledgement; adds a check when not None.
    """
    checks: list[Check] = []

    # 1. Package installed
    path_out = _norm(transport.shell(f"pm path {TARGET_PACKAGE}"))
    installed = any(ln.strip().startswith("package:") for ln in path_out.splitlines())
    checks.append(
        Check(
            "Package installed",
            installed,
            f"{TARGET_PACKAGE} present on the TV." if installed else f"Package not found: pm path {TARGET_PACKAGE} returned nothing.",
        )
    )

    # 2. Home resolution: can fail in every mode. keep-stock only widens which owner is acceptable.
    home_comp = _last_line(transport.shell(CMD_RESOLVE_HOME))
    home_pkg = home_comp.split("/", 1)[0].strip()
    home_is_ours = False
    strict = bool(stock_launcher_disabled) and not keep_stock
    if not home_comp:
        home_ok, home_detail = False, "The TV gave no answer when asked which app owns Home; Home is unverified."
    elif home_pkg == TARGET_PACKAGE:
        home_ok, home_is_ours = True, True
        home_detail = f"Home resolves to {home_comp}: CleanYourTV is the default Home."
    elif home_pkg == "android" and set_home_ok is True:
        claimants = parse_home_claimants(_norm(transport.shell(CMD_QUERY_HOME_CLAIMANTS)))
        if TARGET_PACKAGE in claimants:
            home_ok, home_is_ours = True, True
            home_detail = "Home is Android's chooser, set-home-activity reported Success and CleanYourTV is a HOME candidate."
        else:
            home_ok, home_detail = False, "Home is Android's chooser and CleanYourTV is not among the HOME candidates."
    elif not strict:
        home_ok = True
        home_detail = (
            f"Home is {home_comp}. The stock launcher was kept as requested: CleanYourTV is installed "
            "but is NOT the default Home."
        )
    else:
        home_ok, home_detail = False, f"Home resolves to {home_comp}, expected {TARGET_PACKAGE}."
    checks.append(Check("Home resolution", home_ok, home_detail))

    # 3. Launcher is the resumed (foreground) activity. Parsed from resumed-activity lines, not a substring.
    dump = _norm(transport.shell("dumpsys activity activities | grep -i ResumedActivity"))
    comps = resumed_components(dump)
    if not comps:
        comps = resumed_components(transport.shell("dumpsys activity activities"))
    if not comps:
        fg_ok, fg_detail = False, "Could not read the foreground activity (dumpsys format not recognised); launcher state unconfirmed."
    elif any(c.startswith(f"{TARGET_PACKAGE}/") for c in comps):
        fg_ok, fg_detail = True, f"Foreground activity: {', '.join(sorted(set(comps)))}."
    else:
        fg_ok = False
        fg_detail = (
            f"Foreground is {', '.join(sorted(set(comps)))}, not CleanYourTV. "
            "The TV may be asleep or showing a screensaver; look at the screen."
        )
    checks.append(Check("Launcher in foreground", fg_ok, fg_detail))

    # 4. Stock launcher state matches intent
    disabled_pkgs = {ln.strip().removeprefix("package:") for ln in _norm(transport.shell("pm list packages -d")).splitlines()}
    if stock_launcher_disabled and not keep_stock:
        ok4 = stock_launcher_disabled in disabled_pkgs
        detail4 = (
            f"{stock_launcher_disabled} is disabled as intended."
            if ok4
            else f"{stock_launcher_disabled} is NOT disabled although this run disabled it."
        )
    elif stock_launcher_kept:
        ok4 = stock_launcher_kept not in disabled_pkgs
        detail4 = (
            f"{stock_launcher_kept} is still enabled, as requested."
            if ok4
            else f"{stock_launcher_kept} is DISABLED although it was meant to be kept."
        )
    else:
        ok4, detail4 = True, "No stock launcher was identified or disabled; nothing to compare."
    checks.append(Check("Stock launcher state", ok4, detail4))

    # 5. Staging APK removed
    clean_out = _norm(transport.shell(f"[ ! -f {REMOTE_STAGING_PATH} ] && echo clean"))
    cleaned = any(ln.strip() == "clean" for ln in clean_out.splitlines())
    checks.append(
        Check(
            "Staging file removed",
            cleaned,
            f"{REMOTE_STAGING_PATH} removed." if cleaned else f"{REMOTE_STAGING_PATH} still exists on the TV.",
        )
    )

    # 6. WRITE_SECURE_SETTINGS in the state this run asked for (upstream makes this a hard failure)
    if secure_ack is not None:
        checks.append(
            Check(
                "WRITE_SECURE_SETTINGS state",
                bool(secure_ack),
                f"Confirmed ('{secure_marker}')."
                if secure_ack
                else f"NOT confirmed: '{secure_marker}' was not printed. The launcher is installed; check by hand.",
            )
        )

    return VerificationReport(
        checks=tuple(checks),
        passed=all(c.passed for c in checks),
        home_component=home_comp,
        home_is_cleanyourtv=home_is_ours,
    )
