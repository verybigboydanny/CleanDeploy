"""Unit tests for UI presentation."""

from cleandeploy.device.compat import Verdict
from cleandeploy.device.probe import DeviceInfo
from cleandeploy.install.verify import Check, VerificationReport
from cleandeploy.ui import TerminalPresenter


def test_terminal_presenter_banner_and_steps(capsys):
    presenter = TerminalPresenter(use_color=False)
    presenter.banner()
    presenter.step(1, 8, "PREFLIGHT")
    presenter.info("Everything looks good")
    presenter.warn("Sample warning")

    captured = capsys.readouterr()
    assert "CleanDeploy" in captured.out
    assert "[1/8] PREFLIGHT" in captured.out
    assert "Everything looks good" in captured.out
    assert "WARNING: Sample warning" in captured.out


def test_terminal_presenter_error(capsys):
    presenter = TerminalPresenter(use_color=False)
    presenter.error("Failed connection", hint="Check IP")

    captured = capsys.readouterr()
    assert "ERROR: Failed connection" in captured.err
    assert "Hint: Check IP" in captured.err


def test_terminal_presenter_confirm():
    presenter = TerminalPresenter(non_interactive=True)
    assert presenter.confirm("Proceed?", default=False) is True


def test_terminal_presenter_show_device(capsys):
    info = DeviceInfo(
        model="Google TV Streamer",
        device="streamer",
        manufacturer="Google",
        android_release="14",
        sdk=34,
        build_id="UTT2.240822.001",
        home_package="com.google.android.apps.tv.launcherx",
        home_claimants=("com.google.android.apps.tv.launcherx",),
        stock_launcher="com.google.android.apps.tv.launcherx",
        launcher_installed=False,
        adb_secure="1",
    )
    verdict = Verdict(ok=True, blockers=(), warnings=("Test warning",))
    presenter = TerminalPresenter(use_color=False)
    presenter.show_device(info, verdict)

    captured = capsys.readouterr()
    assert "Google TV Streamer" in captured.out
    assert "API 34" in captured.out
    assert "Test warning" in captured.out


def test_terminal_presenter_show_report(capsys):
    report = VerificationReport(
        checks=(
            Check("Check 1", True, "Detail 1"),
            Check("Check 2", False, "Detail 2"),
        ),
        passed=False,
    )
    presenter = TerminalPresenter(use_color=False)
    presenter.show_report(report)

    captured = capsys.readouterr()
    assert "[PASS] Check 1: Detail 1" in captured.out
    assert "[FAIL] Check 2: Detail 2" in captured.out
