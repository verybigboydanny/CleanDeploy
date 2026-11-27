"""Unit tests for device probing."""

from cleandeploy.device.probe import (
    parse_home_claimants,
    parse_home_package,
    probe,
)
from tests.fakes import FakeTransport


def test_parse_home_package():
    resolve_out = """
Priority=0 PreferredOrder=0 Match=0x108000 Specific=false NeedForChooser=false
  com.google.android.apps.tv.launcherx/.MainActivity
"""
    assert parse_home_package(resolve_out) == "com.google.android.apps.tv.launcherx"
    assert parse_home_package("android") == "android"
    assert parse_home_package("") is None


def test_parse_home_claimants():
    query_out = """
  com.google.android.tvlauncher/.MainActivity
  com.gathin.tvhome/.MainActivity
"""
    claimants = parse_home_claimants(query_out)
    assert claimants == ("com.gathin.tvhome", "com.google.android.tvlauncher")


def test_probe_mock_device():
    transport = FakeTransport()
    transport.setup_mock_device(
        model="SHIELD Android TV",
        device="mdarcy",
        manufacturer="NVIDIA",
        release="11",
        sdk=30,
        build_id="R-BUILD",
        adb_secure="1",
        home_package="com.google.android.tvlauncher",
        claimants=("com.google.android.tvlauncher",),
        launcher_installed=False,
    )
    transport.connect()

    info = probe(transport)
    assert info.model == "SHIELD Android TV"
    assert info.manufacturer == "NVIDIA"
    assert info.sdk == 30
    assert info.home_package == "com.google.android.tvlauncher"
    assert info.stock_launcher == "com.google.android.tvlauncher"
    assert info.launcher_installed is False
