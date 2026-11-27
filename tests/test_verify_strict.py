"""Strict verification tests: nothing may pass vacuously, and every mode can fail."""

from __future__ import annotations

import pytest

from cleandeploy.config import REMOTE_STAGING_PATH, TARGET_PACKAGE
from cleandeploy.install.procedure import CMD_QUERY_HOME_CLAIMANTS, CMD_RESOLVE_HOME
from cleandeploy.install.verify import resumed_components, verify_installation
from tests.fakes import FakeTransport

STOCK = "com.google.android.apps.tv.launcherx"
OURS_HOME = f"priority=0\n  {TARGET_PACKAGE}/.MainActivity\n"
STOCK_HOME = f"priority=0\n  {STOCK}/.MainActivity\n"
RESUMED_OURS = f"  mResumedActivity: ActivityRecord{{abc u0 {TARGET_PACKAGE}/.MainActivity t12}}\n"
GREP = "dumpsys activity activities | grep -i ResumedActivity"


def make_tv(
    home: str = OURS_HOME,
    installed: bool = True,
    resumed: str = RESUMED_OURS,
    disabled: str = "",
    claimants: str = "",
    clean: bool = True,
) -> FakeTransport:
    f = FakeTransport()
    f.connect()
    f.strict = True  # any unanticipated command is an error
    f.expect(f"pm path {TARGET_PACKAGE}", "package:/data/app/x/base.apk\n" if installed else "")
    f.expect(CMD_RESOLVE_HOME, home)
    f.expect(CMD_QUERY_HOME_CLAIMANTS, claimants)
    f.expect(GREP, resumed)
    f.expect("dumpsys activity activities", resumed)
    f.expect("pm list packages -d", disabled)
    f.expect(f"[ ! -f {REMOTE_STAGING_PATH} ] && echo clean", "clean\n" if clean else "")
    return f


def check(report, name):
    return next(c for c in report.checks if c.name == name)


# ---------------------------------------------------------------- Home resolution -------------------------------


def test_keep_mode_cannot_pass_when_the_tv_gives_no_home_answer():
    report = verify_installation(make_tv(home=""), keep_stock=True, stock_launcher_kept=STOCK)
    assert check(report, "Home resolution").passed is False
    assert report.passed is False
    assert report.home_is_cleanyourtv is False


def test_keep_mode_with_stock_home_passes_but_says_cleanyourtv_is_not_home():
    report = verify_installation(make_tv(home=STOCK_HOME), keep_stock=True, stock_launcher_kept=STOCK)
    home = check(report, "Home resolution")
    assert home.passed is True
    assert "NOT the default Home" in home.detail
    assert report.home_is_cleanyourtv is False
    assert report.home_component == f"{STOCK}/.MainActivity"


def test_keep_mode_with_our_home_reports_true():
    report = verify_installation(make_tv(), keep_stock=True, stock_launcher_kept=STOCK)
    assert report.home_is_cleanyourtv is True


def test_disable_mode_fails_when_home_is_not_ours():
    report = verify_installation(make_tv(home=STOCK_HOME, disabled=f"package:{STOCK}\n"), stock_launcher_disabled=STOCK)
    assert check(report, "Home resolution").passed is False
    assert report.passed is False


def test_chooser_accepted_only_with_success_and_claimant():
    chooser = "priority=0\n  android/com.android.internal.app.ResolverActivity\n"
    claimants = f"  {TARGET_PACKAGE}/.MainActivity\n  com.other/.Home\n"
    ok = verify_installation(
        make_tv(home=chooser, claimants=claimants, disabled=f"package:{STOCK}\n"),
        stock_launcher_disabled=STOCK,
        set_home_ok=True,
    )
    assert check(ok, "Home resolution").passed is True
    for set_home_ok in (False, None):
        bad = verify_installation(
            make_tv(home=chooser, claimants=claimants, disabled=f"package:{STOCK}\n"),
            stock_launcher_disabled=STOCK,
            set_home_ok=set_home_ok,
        )
        assert check(bad, "Home resolution").passed is False


def test_chooser_without_our_package_as_claimant_fails():
    chooser = "  android/com.android.internal.app.ResolverActivity\n"
    report = verify_installation(
        make_tv(home=chooser, claimants="  com.other/.Home\n", disabled=f"package:{STOCK}\n"),
        stock_launcher_disabled=STOCK,
        set_home_ok=True,
    )
    assert check(report, "Home resolution").passed is False


# ---------------------------------------------------------------- foreground check -------------------------------


@pytest.mark.parametrize(
    "line",
    [
        f"  mResumedActivity: ActivityRecord{{1 u0 {TARGET_PACKAGE}/.MainActivity t1}}",
        f"  topResumedActivity=ActivityRecord{{1 u0 {TARGET_PACKAGE}/.MainActivity t1}}",
        f"  ResumedActivity: ActivityRecord{{1 u0 {TARGET_PACKAGE}/com.gathin.tvhome.MainActivity t1}}",
    ],
)
def test_foreground_recognises_the_common_resumed_formats(line):
    report = verify_installation(make_tv(resumed=line + "\n"), keep_stock=True, stock_launcher_kept=STOCK)
    assert check(report, "Launcher in foreground").passed is True


def test_package_name_elsewhere_in_dumpsys_is_not_enough():
    # The old check passed on any substring. This line is a PAUSED record, not the resumed activity.
    paused = f"  mLastPausedActivity: ActivityRecord{{1 u0 {TARGET_PACKAGE}/.MainActivity t1}}\n"
    report = verify_installation(make_tv(resumed=paused), keep_stock=True, stock_launcher_kept=STOCK)
    assert check(report, "Launcher in foreground").passed is False


def test_other_app_in_foreground_fails_with_an_explanation():
    other = "  mResumedActivity: ActivityRecord{1 u0 com.netflix.ninja/.MainActivity t3}\n"
    report = verify_installation(make_tv(resumed=other), keep_stock=True, stock_launcher_kept=STOCK)
    foreground = check(report, "Launcher in foreground")
    assert foreground.passed is False
    assert "com.netflix.ninja" in foreground.detail


def test_unreadable_dumpsys_fails_instead_of_passing():
    report = verify_installation(make_tv(resumed=""), keep_stock=True, stock_launcher_kept=STOCK)
    foreground = check(report, "Launcher in foreground")
    assert foreground.passed is False
    assert "unconfirmed" in foreground.detail


def test_resumed_parser_ignores_lines_without_resumed_marker():
    assert resumed_components(f"foo {TARGET_PACKAGE}/.Main bar\n") == []


# ---------------------------------------------------------------- stock launcher state --------------------------


def test_keep_mode_fails_if_the_stock_launcher_ended_up_disabled():
    report = verify_installation(make_tv(disabled=f"package:{STOCK}\n"), keep_stock=True, stock_launcher_kept=STOCK)
    assert check(report, "Stock launcher state").passed is False


def test_disable_mode_fails_if_the_stock_launcher_is_still_enabled():
    report = verify_installation(make_tv(disabled=""), stock_launcher_disabled=STOCK)
    assert check(report, "Stock launcher state").passed is False


# ---------------------------------------------------------------- package / staging / secure ---------------------


def test_missing_package_fails():
    report = verify_installation(make_tv(installed=False), keep_stock=True, stock_launcher_kept=STOCK)
    assert check(report, "Package installed").passed is False
    assert "Package not found" in check(report, "Package installed").detail


def test_leftover_staging_file_fails():
    report = verify_installation(make_tv(clean=False), keep_stock=True, stock_launcher_kept=STOCK)
    assert check(report, "Staging file removed").passed is False


def test_secure_check_present_only_when_requested_and_can_fail():
    base = verify_installation(make_tv(), keep_stock=True, stock_launcher_kept=STOCK)
    assert len(base.checks) == 5
    bad = verify_installation(make_tv(), keep_stock=True, stock_launcher_kept=STOCK, secure_ack=False, secure_marker="m")
    assert len(bad.checks) == 6 and bad.passed is False
    good = verify_installation(make_tv(), keep_stock=True, stock_launcher_kept=STOCK, secure_ack=True, secure_marker="m")
    assert good.passed is True
