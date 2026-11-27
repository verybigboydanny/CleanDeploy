"""Unit tests for post-install verification checks."""

from cleandeploy.config import REMOTE_STAGING_PATH, TARGET_PACKAGE
from cleandeploy.install.verify import verify_installation
from tests.fakes import FakeTransport


def test_verify_all_passed():
    transport = FakeTransport()
    transport.connect()

    transport.expect(f"pm path {TARGET_PACKAGE}", f"package:/data/app/{TARGET_PACKAGE}-1/base.apk")
    transport.expect(
        "cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME",
        f"priority=0 preferredOrder=0 match=0x108000 specific=false needForChooser=false\n  {TARGET_PACKAGE}/.MainActivity",
    )
    transport.expect("dumpsys activity activities", f"topResumedActivity={TARGET_PACKAGE}/.MainActivity")
    transport.expect("pm list packages -d", "package:com.google.android.apps.tv.launcherx")
    transport.expect(f"[ ! -f {REMOTE_STAGING_PATH} ] && echo clean", "clean")

    report = verify_installation(
        transport,
        stock_launcher_disabled="com.google.android.apps.tv.launcherx",
        keep_stock=False,
    )

    assert report.passed is True
    assert len(report.checks) == 5
    assert all(c.passed for c in report.checks)


def test_verify_failed_package_missing():
    transport = FakeTransport()
    transport.connect()

    transport.expect(f"pm path {TARGET_PACKAGE}", "")
    transport.expect(
        "cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME",
        f"  {TARGET_PACKAGE}/.MainActivity",
    )
    transport.expect("dumpsys activity activities", f"{TARGET_PACKAGE}")
    transport.expect("pm list packages -d", "package:com.google.android.apps.tv.launcherx")
    transport.expect(f"[ ! -f {REMOTE_STAGING_PATH} ] && echo clean", "clean")

    report = verify_installation(
        transport,
        stock_launcher_disabled="com.google.android.apps.tv.launcherx",
        keep_stock=False,
    )

    assert report.passed is False
    assert report.checks[0].passed is False
    assert "Package not found" in report.checks[0].detail


def test_verify_failed_home_not_resolved():
    transport = FakeTransport()
    transport.connect()

    transport.expect(f"pm path {TARGET_PACKAGE}", f"package:/data/app/{TARGET_PACKAGE}")
    transport.expect(
        "cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME",
        "  com.google.android.apps.tv.launcherx/.MainActivity",
    )
    transport.expect("dumpsys activity activities", f"{TARGET_PACKAGE}")
    transport.expect("pm list packages -d", "")
    transport.expect(f"[ ! -f {REMOTE_STAGING_PATH} ] && echo clean", "clean")

    report = verify_installation(
        transport,
        stock_launcher_disabled="com.google.android.apps.tv.launcherx",
        keep_stock=False,
    )

    assert report.passed is False
    assert report.checks[1].passed is False
