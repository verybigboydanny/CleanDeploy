"""Recovery mechanism tests: offline script and pure-Python restore."""

from __future__ import annotations

import shutil
import subprocess

import pytest

from cleandeploy.errors import ConnectionError_
from cleandeploy.install.procedure import CMD_RESOLVE_HOME
from cleandeploy.install.recovery import (
    auto_detect_stock_launcher,
    build_recovery_script,
    restore_stock,
    uninstall_cleanyourtv,
    write_recovery_script,
)
from tests.fakes import FakeTransport
from tests.sim_tv import STOCK, SimulatedTV


# ---------------------------------------------------------------- offline script ---------------------------------


def test_script_contains_exact_package_host_and_port():
    script = build_recovery_script("192.168.1.50", 5577, STOCK)
    assert f"pm enable --user 0 {STOCK}" in script
    assert "192.168.1.50:5577" in script  # the real port, not a hard-coded 5555
    assert ":5555" not in script
    assert f"--restore-stock {STOCK}" in script  # points to the adb-free alternative


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX sh")
def test_script_is_valid_shell(tmp_path):
    path = tmp_path / "r.sh"
    path.write_text(build_recovery_script("tv.local", 5555, "com.mitv.tvhome"), encoding="utf-8")
    result = subprocess.run(["sh", "-n", str(path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("host", ["192.168.1.5; rm -rf ~", "tv$(reboot)", "a b", "", "-oProxyCommand=x", "tv\nid"])
def test_script_rejects_hostile_hosts(host):
    with pytest.raises(ValueError):
        build_recovery_script(host, 5555, STOCK)


@pytest.mark.parametrize("pkg", ["com.x; reboot", "$(id)", "a b", "", "nodots", "com..x", "'quote.x"])
def test_script_rejects_hostile_packages(pkg):
    with pytest.raises(ValueError):
        build_recovery_script("192.168.1.5", 5555, pkg)


@pytest.mark.parametrize("port", [0, -1, 70000])
def test_script_rejects_bad_ports(port):
    with pytest.raises(ValueError):
        build_recovery_script("192.168.1.5", port, STOCK)


def test_no_script_and_no_guess_when_nothing_is_disabled():
    for none_like in (None, "none", ""):
        with pytest.raises(ValueError, match="nothing to recover"):
            write_recovery_script("192.168.1.5", none_like, "com.google.android.tvlauncher")


def test_original_home_is_never_used_as_a_fallback_package(isolated_home):
    path = write_recovery_script("192.168.1.5", STOCK, original_home="android")
    text = path.read_text(encoding="utf-8")
    assert STOCK in text
    assert "pm enable --user 0 android" not in text


def test_script_file_is_private_and_executable_by_owner_only(isolated_home):
    path = write_recovery_script("192.168.1.5", STOCK)
    assert (path.stat().st_mode & 0o077) == 0
    assert path.stat().st_mode & 0o100


# ---------------------------------------------------------------- pure-Python restore ----------------------------


def disabled_sim() -> SimulatedTV:
    tv = SimulatedTV()
    tv.connect()
    tv.disabled.add(STOCK)
    tv.installed = True
    tv.home_pref = "com.gathin.tvhome"
    return tv


def test_restore_re_enables_and_confirms_home():
    tv = disabled_sim()
    result = restore_stock(tv, STOCK)
    assert result.ok
    assert tv.stock_enabled
    assert tv.home_owner() == STOCK


def test_restore_survives_one_dropped_connection():
    tv = disabled_sim()
    tv.fail_on("pm enable --user 0", lambda: ConnectionError_("blip"), times=1)
    assert restore_stock(tv, STOCK).ok
    assert tv.stock_enabled


def test_restore_reports_failure_when_link_stays_down():
    tv = disabled_sim()
    tv.fail_on("pm enable --user 0", lambda: ConnectionError_("down"), times=10)
    result = restore_stock(tv, STOCK)
    assert result.ok is False
    assert "could not be reached" in result.detail
    assert not tv.stock_enabled


def test_restore_demands_home_to_start_with_the_package_slash():
    # Substring trap: Home resolving to a DIFFERENT package whose name merely contains the stock name.
    pkg = "com.google.android.tvlauncher"
    fake = FakeTransport()
    fake.connect()
    fake.strict = True
    fake.expect(f"pm enable --user 0 {pkg}", "")
    fake.add_handler(lambda c: c.startswith("cmd package set-home-activity"), lambda c: "Success")
    fake.expect(CMD_RESOLVE_HOME, f"  {pkg}.evil/.MainActivity\n")
    result = restore_stock(fake, pkg)
    assert result.ok is False
    assert "Recovery incomplete" in result.detail


def test_restore_refuses_bad_package_without_sending_anything():
    fake = FakeTransport()
    fake.connect()
    fake.strict = True
    result = restore_stock(fake, "com.x; reboot")
    assert result.ok is False
    assert fake.executed_commands == []


# ---------------------------------------------------------------- auto-detect & uninstall ------------------------


def test_auto_detect_stock_launcher():
    tv = SimulatedTV()
    tv.connect()
    assert auto_detect_stock_launcher(tv) == STOCK

    # When disabled, detected from pm list packages -d
    tv.disabled.add(STOCK)
    assert auto_detect_stock_launcher(tv) == STOCK


def test_uninstall_cleanyourtv_success():
    tv = SimulatedTV()
    tv.connect()
    tv.installed = True
    tv.disabled.add(STOCK)
    tv.home_pref = "com.gathin.tvhome"

    res = uninstall_cleanyourtv(tv, stock_package=STOCK)
    assert res.ok is True
    assert tv.stock_enabled
    assert not tv.installed
    assert tv.home_owner() == STOCK


def test_uninstall_cleanyourtv_auto_detect():
    tv = SimulatedTV()
    tv.connect()
    tv.installed = True
    tv.disabled.add(STOCK)
    tv.home_pref = "com.gathin.tvhome"

    res = uninstall_cleanyourtv(tv)
    assert res.ok is True
    assert tv.stock_enabled
    assert not tv.installed
    assert tv.home_owner() == STOCK

