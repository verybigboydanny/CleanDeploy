"""Tests for device app listing and safe enable/disable helpers."""

from __future__ import annotations

import pytest

from cleandeploy.device.apps import (
    CRITICAL_SYSTEM_PACKAGES,
    AppInfo,
    disable_app,
    enable_app,
    list_apps,
)
from tests.fakes import FakeTransport
from tests.sim_tv import STOCK, SimulatedTV


def test_list_apps_third_party_default():
    tv = SimulatedTV(installed=True)
    tv.connect()
    tv.disabled.add("com.netflix.ninja")
    apps = list_apps(tv)
    assert apps == [
        AppInfo(package="com.gathin.tvhome", enabled=True),
        AppInfo(package="com.netflix.ninja", enabled=False),
        AppInfo(package="com.spotify.tv.android", enabled=True),
    ]


def test_list_apps_include_system():
    tv = SimulatedTV()
    tv.connect()
    apps = list_apps(tv, include_system=True)
    pkgs = {a.package for a in apps}
    assert STOCK in pkgs
    assert "com.android.settings" in pkgs
    assert "com.netflix.ninja" in pkgs


def test_list_apps_only_disabled():
    tv = SimulatedTV()
    tv.connect()
    tv.disabled.add("com.netflix.ninja")
    apps = list_apps(tv, only_disabled=True)
    assert apps == [AppInfo(package="com.netflix.ninja", enabled=False)]


def test_disable_and_enable_app():
    tv = SimulatedTV()
    tv.connect()
    ok, detail = disable_app(tv, "com.netflix.ninja")
    assert ok is True
    assert "Disabled com.netflix.ninja" in detail
    assert "com.netflix.ninja" in tv.disabled

    ok, detail = enable_app(tv, "com.netflix.ninja")
    assert ok is True
    assert "Enabled com.netflix.ninja" in detail
    assert "com.netflix.ninja" not in tv.disabled


@pytest.mark.parametrize("pkg", sorted(CRITICAL_SYSTEM_PACKAGES))
def test_disable_app_refuses_critical_system_packages(pkg):
    fake = FakeTransport()
    fake.connect()
    fake.strict = True
    ok, detail = disable_app(fake, pkg)
    assert ok is False
    assert "critical system package" in detail
    assert fake.executed_commands == []


@pytest.mark.parametrize("bad_pkg", ["com.x; reboot", "nodots", "", "$(id)"])
def test_disable_and_enable_reject_invalid_package_names(bad_pkg):
    fake = FakeTransport()
    fake.connect()
    with pytest.raises(ValueError):
        disable_app(fake, bad_pkg)
    with pytest.raises(ValueError):
        enable_app(fake, bad_pkg)
