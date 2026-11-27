"""Unit tests for compatibility evaluation."""

from cleandeploy.device.compat import evaluate
from cleandeploy.device.probe import DeviceInfo


def make_info(
    sdk: int = 31,
    manufacturer: str = "Google",
    device: str = "sabrina",
    model: str = "Chromecast with Google TV",
    home_package: str | None = "com.google.android.apps.tv.launcherx",
    home_claimants: tuple[str, ...] = ("com.google.android.apps.tv.launcherx",),
    stock_launcher: str | None = "com.google.android.apps.tv.launcherx",
    launcher_installed: bool = False,
    adb_secure: str | None = "1",
) -> DeviceInfo:
    return DeviceInfo(
        model=model,
        device=device,
        manufacturer=manufacturer,
        android_release="12",
        sdk=sdk,
        build_id="BUILD123",
        home_package=home_package,
        home_claimants=home_claimants,
        stock_launcher=stock_launcher,
        launcher_installed=launcher_installed,
        adb_secure=adb_secure,
    )


def test_compat_compatible_google_tv():
    info = make_info()
    verdict = evaluate(info, min_sdk=26)
    assert verdict.ok is True
    assert len(verdict.blockers) == 0


def test_compat_sdk_too_low():
    info = make_info(sdk=24)
    verdict = evaluate(info, min_sdk=26)
    assert verdict.ok is False
    assert any("INSTALL_FAILED_OLDER_SDK" in b for b in verdict.blockers)


def test_compat_fire_os_blocked():
    info = make_info(manufacturer="Amazon", device="firetvstick", model="AFTMM")
    verdict = evaluate(info, min_sdk=26)
    assert verdict.ok is False
    assert any("Amazon Fire TV" in b for b in verdict.blockers)


def test_compat_setupwraith_blocks_only_when_disabling_stock():
    info = make_info(home_package="com.google.android.tungsten.setupwraith")
    keep = evaluate(info, min_sdk=26)  # default mode: nothing is disabled
    assert keep.ok is True
    assert any("setup wizard" in w for w in keep.warnings)
    disable = evaluate(info, min_sdk=26, disable_stock=True)
    assert disable.ok is False
    assert any("setup wizard" in b for b in disable.blockers)


def test_compat_wizard_as_mere_claimant_does_not_block_keep_mode():
    # Common on real Google TVs; upstream tolerates it. Keep mode must not reject such TVs.
    info = make_info(
        home_claimants=("com.google.android.apps.tv.launcherx", "com.google.android.tungsten.setupwraith")
    )
    assert evaluate(info, min_sdk=26).ok is True
    assert evaluate(info, min_sdk=26, disable_stock=True).ok is False


def test_compat_unknown_home_blocks_only_when_disabling():
    info = make_info(home_package="com.random.customlauncher")
    assert evaluate(info, min_sdk=26).ok is True  # nothing disabled, so an unusual Home is fine
    verdict = evaluate(info, min_sdk=26, disable_stock=True)
    assert verdict.ok is False
    assert any("not a stock launcher upstream knows" in b for b in verdict.blockers)


def test_compat_chooser_one_known_claimant_when_disabling():
    info = make_info(
        home_package="android",
        home_claimants=("com.google.android.tvlauncher", "com.some.app"),
    )
    verdict = evaluate(info, min_sdk=26, disable_stock=True)
    assert verdict.ok is True
    assert any("Stock candidate detected" in w for w in verdict.warnings)


def test_compat_chooser_multiple_known_claimants_blocked_when_disabling():
    info = make_info(
        home_package="android",
        home_claimants=(
            "com.google.android.tvlauncher",
            "com.google.android.leanbacklauncher",
        ),
    )
    verdict = evaluate(info, min_sdk=26, disable_stock=True)
    assert verdict.ok is False
    assert any("--stock-launcher" in b for b in verdict.blockers)
    assert evaluate(info, min_sdk=26).ok is True  # keep mode never needs to pick one


def test_compat_explicit_stock_launcher_must_claim_home():
    info = make_info()
    ok = evaluate(info, min_sdk=26, stock_launcher_override="com.google.android.apps.tv.launcherx", disable_stock=True)
    assert ok.ok is True
    typo = evaluate(info, min_sdk=26, stock_launcher_override="com.android.systemui", disable_stock=True)
    assert typo.ok is False
    assert any("does not claim Home" in b for b in typo.blockers)


def test_compat_explicit_stock_launcher_rejects_bad_or_protected_names():
    info = make_info(home_claimants=("com.google.android.apps.tv.launcherx", "com.gathin.tvhome"))
    for bad in ("com.x; reboot", "com.gathin.tvhome", "com.google.android.tungsten.setupwraith"):
        assert evaluate(info, min_sdk=26, stock_launcher_override=bad, disable_stock=True).ok is False


def test_compat_does_not_mistake_firefly_board_for_fire_tv():
    info = make_info(manufacturer="rockchip", device="firefly", model="ROC-RK3399-PC")
    assert evaluate(info, min_sdk=26).ok is True


def test_compat_fire_tv_detected_by_aft_prefix_only():
    assert evaluate(make_info(manufacturer="Amazon", model="AFTKA"), min_sdk=26).ok is False
    assert evaluate(make_info(manufacturer="Acme", model="Shaft TV"), min_sdk=26).ok is True


def test_compat_cvte_board_warning():
    info = make_info(
        home_claimants=("com.google.android.tvlauncher", "com.cvte.tv.service"),
    )
    verdict = evaluate(info, min_sdk=26)
    assert verdict.ok is True
    assert any("CVTE" in w for w in verdict.warnings)


def test_compat_insecure_adb_warning():
    info = make_info(adb_secure="0")
    verdict = evaluate(info, min_sdk=26)
    assert verdict.ok is True
    assert any("ro.adb.secure is 0 or unset" in w for w in verdict.warnings)
