"""Stateful simulated TV for engine/verify/CLI tests.

This is a SIMULATION of Android launcher behaviour, derived from the comments in the pinned upstream script.
It is NOT evidence that CleanDeploy works on real hardware.

Unlike canned-response fakes it models state, so tests assert OUTCOMES (which launcher is enabled, who owns Home)
and any command the code sends that the simulator does not know raises AssertionError instead of answering "".
"""

from __future__ import annotations

from cleandeploy.config import SETUPWRAITH_PACKAGE, TARGET_PACKAGE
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
)
from tests.fakes import FakeTransport

STOCK = "com.google.android.apps.tv.launcherx"


class SimulatedTV(FakeTransport):
    """A TV whose launcher/Home state changes as commands arrive."""

    def __init__(
        self,
        stock: str = STOCK,
        *,
        wizard_claims: bool = False,
        set_home_succeeds: bool = True,
        secure_ack_works: bool = True,
        extra_claimants: tuple[str, ...] = (),
        extra_third_party_apps: tuple[str, ...] = ("com.netflix.ninja", "com.spotify.tv.android"),
        sdk: int = 31,
        manufacturer: str = "Google",
        model: str = "Chromecast with Google TV",
        device: str = "sabrina",
        installed: bool = False,
        stock_keeps_home: bool = False,
    ) -> None:
        super().__init__()
        self.stock = stock
        self.wizard_claims = wizard_claims
        self.set_home_succeeds = set_home_succeeds
        self.secure_ack_works = secure_ack_works
        self.extra_claimants = extra_claimants
        self.extra_third_party_apps = extra_third_party_apps
        self.sdk = sdk
        # Observed on Android 14 Google TV: while the stock launcher is enabled it keeps
        # Home even after set-home-activity says Success and the HOME role moves. Default False keeps older tests as they were.
        self.stock_keeps_home = stock_keeps_home
        self.props = {
            "ro.product.model": model,
            "ro.product.device": device,
            "ro.product.manufacturer": manufacturer,
            "ro.build.version.release": "12",
            "ro.build.version.sdk": str(sdk),
            "ro.build.display.id": "SIM.000001",
            "ro.adb.secure": "1",
        }
        self.installed = installed
        self.disabled: set[str] = set()
        self.home_pref: str | None = None
        self.foreground: str | None = None
        self.staged = False
        self.add_handler(lambda _c: True, self._respond)

    # ----- state -----------------------------------------------------------------------------------------------
    def claimants(self) -> list[str]:
        out = [c for c in self.extra_claimants if c not in self.disabled]
        if self.stock not in self.disabled:
            out.append(self.stock)
        if self.installed:
            out.append(TARGET_PACKAGE)
        if self.wizard_claims and SETUPWRAITH_PACKAGE not in self.disabled:
            out.append(SETUPWRAITH_PACKAGE)
        return out

    def home_owner(self) -> str:
        claimants = self.claimants()
        if self.stock_keeps_home and self.stock not in self.disabled:
            return self.stock
        if self.home_pref and self.home_pref in claimants:
            return self.home_pref
        if self.stock not in self.disabled:
            return self.stock
        rest = [c for c in claimants if c != self.stock]
        if len(rest) == 1:
            return rest[0]
        return "android" if rest else ""

    @property
    def stock_enabled(self) -> bool:
        return self.stock not in self.disabled

    def push_file(self, local: str, remote: str, timeout_s: float = 300.0) -> None:
        super().push_file(local, remote, timeout_s)
        self.staged = True

    # ----- command model ---------------------------------------------------------------------------------------
    def _respond(self, c: str) -> str:
        if c.startswith("getprop "):
            return self.props.get(c.split(" ", 1)[1], "")
        if c == CMD_RESOLVE_HOME:
            owner = self.home_owner()
            return f"priority=0 preferredOrder=0\n  {owner}/.MainActivity\n" if owner else ""
        if c == CMD_QUERY_HOME_CLAIMANTS:
            return "".join(f"  {p}/.MainActivity\n" for p in self.claimants())
        if c == "pm list packages -d":
            return "".join(f"package:{p}\n" for p in sorted(self.disabled))
        if c == "pm list packages -3":
            pkgs = list(self.extra_third_party_apps)
            if self.installed:
                pkgs.append(TARGET_PACKAGE)
            return "".join(f"package:{p}\n" for p in sorted(pkgs))
        if c == "pm list packages":
            pkgs = [self.stock, "com.android.settings", "com.android.systemui", *self.extra_third_party_apps]
            if self.installed:
                pkgs.append(TARGET_PACKAGE)
            return "".join(f"package:{p}\n" for p in sorted(pkgs))
        if c.startswith("pm list packages "):
            target = c.rsplit(" ", 1)[1]
            if target == TARGET_PACKAGE and self.installed:
                return f"package:{TARGET_PACKAGE}\n"
            if target == self.stock or target in self.extra_third_party_apps:
                return f"package:{target}\n"
            return ""
        if c.startswith("pm uninstall "):
            pkg = c.rsplit(" ", 1)[1]
            if pkg == TARGET_PACKAGE:
                self.installed = False
                if self.home_pref == TARGET_PACKAGE:
                    self.home_pref = None
            return "Success\n"
        if c == CMD_INSTALL_APK:
            if not self.staged:
                return "Failure [INSTALL_FAILED_INVALID_URI]\n"
            self.installed, self.staged = True, False
            return "Success\n"
        if c == CMD_REFRESH_AND_FORCE_STOP:
            self.foreground = None
            return ""
        if c in (CMD_START_LAUNCHER_DEFAULT, CMD_START_LAUNCHER_REDIRECT):
            if not self.installed:
                return "Error: Activity class does not exist.\n"
            self.foreground = TARGET_PACKAGE
            return f"Starting: Intent\nStatus: ok\nActivity: {TARGET_PACKAGE}/.MainActivity\n"
        if c == CMD_GRANT_LOCATION:
            return "location-granted\n"
        if c == CMD_COMPILE_PACKAGE:
            return "Success\n"
        if c.startswith("pm disable-user --user 0 "):
            pkg = c.rsplit(" ", 1)[1]
            self.disabled.add(pkg)
            return f"Package {pkg} new state: disabled-user\n"
        if c.startswith("pm enable --user 0 "):
            pkg = c.rsplit(" ", 1)[1]
            self.disabled.discard(pkg)
            return f"Package {pkg} new state: enabled\n"
        if c == CMD_SET_HOME_ACTIVITY:
            if self.set_home_succeeds:
                self.home_pref = TARGET_PACKAGE
                return "Success\n"
            return "java.lang.SecurityException: not allowed\n"
        if c.startswith("cmd package set-home-activity --user 0 $(") and "| tail -n 1)" in c:
            pkg = c.split("android.intent.category.HOME ", 1)[1].split(" |", 1)[0]
            if pkg in self.claimants():
                self.home_pref = pkg
                return "Success\n"
            return "Failure\n"
        if c.startswith("dumpsys activity activities"):
            if self.foreground:
                return f"    mResumedActivity: ActivityRecord{{1 u0 {self.foreground}/.MainActivity t5}}\n"
            return ""
        if c.startswith("pm path "):
            return f"package:/data/app/{TARGET_PACKAGE}-1/base.apk\n" if self.installed else ""
        if c.startswith("[ ! -f "):
            return "" if self.staged else "clean\n"
        if "pm revoke" in c or "pm grant" in c:
            marker = "secure-settings-revoked" if "pm revoke" in c else "restore-granted"
            return f"{marker}\n" if self.secure_ack_works else ""
        if "enabled_accessibility_services" in c:
            return "helper enabled\n"
        raise AssertionError(f"SimulatedTV does not know this command: {c!r}")
