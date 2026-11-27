"""Unit and integration tests for the installation engine."""

from pathlib import Path
import pytest

from cleandeploy.config import REMOTE_STAGING_PATH, TARGET_ACTIVITY, TARGET_PACKAGE
from cleandeploy.device.probe import DeviceInfo
from cleandeploy.errors import InstallError
from cleandeploy.install.engine import (
    install_launcher,
    rollback_stock_launcher,
    write_recovery_script,
)
from cleandeploy.install.procedure import (
    CMD_COMPILE_PACKAGE,
    CMD_GRANT_LOCATION,
    CMD_INSTALL_APK,
    CMD_REFRESH_AND_FORCE_STOP,
    CMD_RESOLVE_HOME,
    CMD_SET_HOME_ACTIVITY,
    CMD_START_LAUNCHER_DEFAULT,
    make_restore_home_command,
    make_write_secure_settings_command,
)
from tests.fakes import FakeTransport


def make_device_info() -> DeviceInfo:
    return DeviceInfo(
        model="Google TV",
        device="sabrina",
        manufacturer="Google",
        android_release="12",
        sdk=31,
        build_id="BUILD123",
        home_package="com.google.android.apps.tv.launcherx",
        home_claimants=("com.google.android.apps.tv.launcherx",),
        stock_launcher="com.google.android.apps.tv.launcherx",
        launcher_installed=False,
        adb_secure="1",
    )


def test_install_launcher_success(tmp_path: Path):
    transport = FakeTransport()
    transport.connect()
    transport.strict = True  # a command the engine was not expected to send is a failure

    # Create dummy APK
    apk = tmp_path / "app-release.apk"
    apk.write_bytes(b"PK\x03\x04mock_apk_content")

    # Script expected device responses
    transport.expect(CMD_INSTALL_APK, "Success\n")
    transport.expect(CMD_REFRESH_AND_FORCE_STOP, "")
    transport.expect(CMD_START_LAUNCHER_DEFAULT, "Status: ok\nActivity: com.gathin.tvhome/.MainActivity\n")
    transport.expect(CMD_GRANT_LOCATION, "location-granted\n")
    transport.expect(CMD_COMPILE_PACKAGE, "Success\n")
    transport.expect("pm disable-user --user 0 com.google.android.apps.tv.launcherx", "Package com.google.android.apps.tv.launcherx new state: disabled-user\n")
    transport.expect(CMD_SET_HOME_ACTIVITY, "Success\n")
    transport.expect(CMD_RESOLVE_HOME, f"priority=0\n  {TARGET_ACTIVITY}\n")
    transport.expect(make_write_secure_settings_command(False)[0], "secure-settings-revoked\n")

    info = make_device_info()
    progress_msgs = []

    install_launcher(
        transport=transport,
        apk_path=apk,
        device_info=info,
        stock_launcher="com.google.android.apps.tv.launcherx",
        keep_stock=False,
        progress_cb=progress_msgs.append,
        host="192.168.1.50",
    )

    assert len(transport.pushed_files) == 1
    assert transport.pushed_files[0] == (str(apk), REMOTE_STAGING_PATH)
    assert any("Home resolves to" in m and TARGET_PACKAGE in m for m in progress_msgs)
    assert not any("Home verified" in m for m in progress_msgs)


def test_install_launcher_failed_older_sdk(tmp_path: Path):
    transport = FakeTransport()
    transport.connect()

    apk = tmp_path / "app-release.apk"
    apk.write_bytes(b"mock_apk")

    transport.expect(CMD_INSTALL_APK, "Failure [INSTALL_FAILED_OLDER_SDK: Failed to parse...]\n")

    info = make_device_info()
    with pytest.raises(InstallError, match="INSTALL_FAILED_OLDER_SDK"):
        install_launcher(
            transport=transport,
            apk_path=apk,
            device_info=info,
            stock_launcher="com.google.android.apps.tv.launcherx",
            host="192.168.1.50",
        )


def test_install_launcher_start_failure_aborts(tmp_path: Path):
    transport = FakeTransport()
    transport.connect()

    apk = tmp_path / "app-release.apk"
    apk.write_bytes(b"mock_apk")

    transport.expect(CMD_INSTALL_APK, "Success\n")
    transport.expect(CMD_REFRESH_AND_FORCE_STOP, "")
    transport.expect(CMD_START_LAUNCHER_DEFAULT, "Error: Activity class does not exist.\n")

    info = make_device_info()
    with pytest.raises(InstallError, match="failed to start"):
        install_launcher(
            transport=transport,
            apk_path=apk,
            device_info=info,
            stock_launcher="com.google.android.apps.tv.launcherx",
            host="192.168.1.50",
        )

    # Stock launcher should NOT have been disabled!
    assert "pm disable-user --user 0 com.google.android.apps.tv.launcherx" not in transport.executed_commands


def test_install_launcher_home_mismatch_triggers_rollback(tmp_path: Path):
    transport = FakeTransport()
    transport.connect()
    transport.strict = True

    apk = tmp_path / "app-release.apk"
    apk.write_bytes(b"mock_apk")

    stock_pkg = "com.google.android.apps.tv.launcherx"
    transport.expect(CMD_INSTALL_APK, "Success\n")
    transport.expect(CMD_REFRESH_AND_FORCE_STOP, "")
    transport.expect(CMD_START_LAUNCHER_DEFAULT, "Status: ok\n")
    transport.expect(CMD_GRANT_LOCATION, "location-granted\n")
    transport.expect(CMD_COMPILE_PACKAGE, "Success\n")
    transport.expect(f"pm disable-user --user 0 {stock_pkg}", "disabled-user\n")
    transport.expect(CMD_SET_HOME_ACTIVITY, "Success\n")

    # Simulate Home resolution returning stock launcher instead of ours
    transport.expect(CMD_RESOLVE_HOME, f"priority=0\n  {stock_pkg}/.MainActivity\n")
    transport.expect(f"pm enable --user 0 {stock_pkg}", "enabled\n")
    transport.expect(make_restore_home_command(stock_pkg), "Success\n")
    # the engine also queries the Home claimants only for the chooser case, which is not this one

    info = make_device_info()
    with pytest.raises(InstallError, match="Home resolves to"):
        install_launcher(
            transport=transport,
            apk_path=apk,
            device_info=info,
            stock_launcher=stock_pkg,
            host="192.168.1.50",
        )

    # Verify rollback ran: stock re-enabled AND Home handed back with the on-TV resolved component
    assert f"pm enable --user 0 {stock_pkg}" in transport.executed_commands
    assert make_restore_home_command(stock_pkg) in transport.executed_commands


def test_write_recovery_script():
    rec = write_recovery_script("192.168.1.50", "com.google.android.tvlauncher", None)
    assert rec.is_file()
    content = rec.read_text(encoding="utf-8")
    assert "pm enable --user 0 com.google.android.tvlauncher" in content
