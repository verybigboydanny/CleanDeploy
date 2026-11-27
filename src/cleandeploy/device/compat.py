"""Compatibility evaluation for target devices.

Mode matters: with disable_stock=False (the default) nothing is disabled, so upstream's rule "Home must be a
launcher we recognise" does not apply. It applies only when a stock launcher is going to be disabled.
"""

from __future__ import annotations

from dataclasses import dataclass

from cleandeploy.config import (
    KNOWN_STOCK_LAUNCHERS,
    MIN_SDK_FALLBACK,
    SETUPWRAITH_PACKAGE,
    TARGET_PACKAGE,
)
from cleandeploy.device.probe import DeviceInfo
from cleandeploy.install.procedure import PACKAGE_NAME_RE


@dataclass(frozen=True)
class Verdict:
    """Evaluation result for device compatibility."""

    ok: bool
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]


NON_ANDROID_BRANDS = {
    "samsung": "Samsung Tizen does not support Android APKs or ADB launcher replacement.",
    "tizen": "Samsung Tizen does not support Android APKs or ADB launcher replacement.",
    "webos": "LG webOS does not run Android TV launchers.",
    "lg": "LG webOS does not run Android TV launchers (unless running certified Android TV).",
    "roku": "Roku OS is not Android and does not support ADB sideloading.",
    "vidaa": "Hisense VIDAA OS is not Android TV and cannot run Android APKs.",
    "smartcast": "Vizio SmartCast does not support Android TV applications.",
}


def evaluate(
    info: DeviceInfo,
    min_sdk: int = MIN_SDK_FALLBACK,
    stock_launcher_override: str | None = None,
    disable_stock: bool = False,
) -> Verdict:
    """Evaluate device compatibility and return a Verdict.

    disable_stock: True only when this run will disable a stock launcher.
    stock_launcher_override: exact package to disable (disable_stock mode), or 'none'.
    """
    blockers: list[str] = []
    warnings: list[str] = []

    # 1. SDK version check
    if info.sdk < min_sdk:
        blockers.append(
            f"Device runs Android API {info.sdk}, which is older than launcher minSdk {min_sdk} "
            f"(Android 8.0 / API 26 or newer is required). Sideloading would fail with INSTALL_FAILED_OLDER_SDK."
        )

    # 2. Non-Android / Fire OS check. Fire TV models start with AFT and are made by Amazon;
    #    substring matching ("aft", "fire") also hit unrelated boards such as Rockchip "firefly".
    mfg_lower = info.manufacturer.lower()
    model_upper = info.model.upper()
    if "amazon" in mfg_lower or model_upper.startswith("AFT"):
        blockers.append(
            "Amazon Fire TV (Fire OS) is not supported: Fire OS prevents overriding the default Home launcher."
        )
    for brand_key, reason in NON_ANDROID_BRANDS.items():
        if brand_key in mfg_lower and info.sdk == 0:
            blockers.append(reason)

    # 3. Setup wizard. Upstream tolerates it as a mere claimant and relies on a post-check plus rollback; on
    #    Google TV 14 its fallback activity can crash-loop system_server, so we refuse to disable the stock
    #    launcher while it claims Home. When nothing is disabled it is harmless and only a warning.
    wizard_involved = info.home_package == SETUPWRAITH_PACKAGE or SETUPWRAITH_PACKAGE in info.home_claimants
    if wizard_involved:
        message = (
            f"The Google TV setup wizard ({SETUPWRAITH_PACKAGE}) is active or claims Home. "
            "Complete TV setup first; see upstream README, Troubleshooting."
        )
        if disable_stock:
            blockers.append(message + " Disabling the stock launcher in this state can leave the TV without a usable Home.")
        else:
            warnings.append(message + " The stock launcher is being kept, so this run does not disable anything.")

    # 4. Which launcher would be disabled (only when asked to disable one)
    if disable_stock:
        if stock_launcher_override and stock_launcher_override != "none":
            pkg = stock_launcher_override
            if not PACKAGE_NAME_RE.fullmatch(pkg):
                blockers.append(f"'{pkg}' is not a valid Android package name.")
            elif pkg in (TARGET_PACKAGE, SETUPWRAITH_PACKAGE):
                blockers.append(f"Refusing to disable {pkg}.")
            elif pkg not in info.home_claimants:
                claimants_str = ", ".join(info.home_claimants) if info.home_claimants else "none"
                blockers.append(
                    f"{pkg} does not claim Home on this TV (Home candidates: {claimants_str}). "
                    "Only a launcher that claims Home can be disabled."
                )
            elif pkg not in KNOWN_STOCK_LAUNCHERS:
                warnings.append(f"{pkg} is not a stock launcher upstream recognises; disabling it is your explicit choice.")
        elif info.home_package == TARGET_PACKAGE:
            warnings.append("CleanYourTV already owns Home; there is no stock launcher to disable.")
        elif info.home_package in KNOWN_STOCK_LAUNCHERS:
            pass
        elif info.home_package == "android":
            known_found = [c for c in info.home_claimants if c in KNOWN_STOCK_LAUNCHERS]
            if len(known_found) == 1:
                warnings.append(f"Home is Android's launcher chooser. Stock candidate detected: {known_found[0]}.")
            else:
                claimants_str = ", ".join(info.home_claimants) if info.home_claimants else "none"
                blockers.append(
                    f"Home is Android's launcher chooser and {len(known_found)} known stock launchers claim it "
                    f"({claimants_str}). Name the one to disable with --stock-launcher <package>."
                )
        else:
            claimants_str = ", ".join(info.home_claimants) if info.home_claimants else "none"
            blockers.append(
                f"Home resolves to '{info.home_package or 'unknown'}', which is not a stock launcher upstream knows. "
                f"Claimants: [{claimants_str}]. Name the one to disable with --stock-launcher <package>."
            )

    # Warnings for quirks
    if any(c.startswith("com.cvte.") for c in info.home_claimants) or "cvte" in info.device.lower():
        warnings.append("CVTE board firmware detected. Do not disable the stock launcher unless tested.")

    if info.adb_secure in ("0", None):
        warnings.append("ro.adb.secure is 0 or unset: the ADB port is unauthenticated on the local network.")

    if info.launcher_installed:
        warnings.append(f"{TARGET_PACKAGE} is already installed; this run reinstalls it (pm install -r).")

    return Verdict(ok=not blockers, blockers=tuple(blockers), warnings=tuple(warnings))
