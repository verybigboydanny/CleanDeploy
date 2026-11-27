"""Reference-anchored audit: our commands and their ORDER are checked against the pinned upstream script.

Source of truth: docs/reference/upstream-build-and-install.sh.7b7666a.txt (upstream commit 7b7666a...).
Nothing here is compared with another file we wrote; every expected string is extracted from the reference text.
Replaces the old golden-file comparison (kept as a secondary check in test_procedure.py).
"""

from __future__ import annotations

from pathlib import Path
import re

import pytest

from cleandeploy.config import KNOWN_STOCK_LAUNCHERS, REMOTE_STAGING_PATH, TARGET_ACTIVITY, TARGET_PACKAGE
from cleandeploy.device.probe import probe
from cleandeploy.install import procedure as P
from cleandeploy.install.engine import install_launcher
from tests.sim_tv import STOCK, SimulatedTV

PINNED = "7b7666ad05a3a62ba25768c51fbf06e9c4e67da5"
ROOT = Path(__file__).resolve().parents[1]
REF_PATH = ROOT / "docs" / "reference" / "upstream-build-and-install.sh.7b7666a.txt"
REF = REF_PATH.read_text(encoding="utf-8")


def norm(text: str) -> str:
    return " ".join(text.split())


def unescape(text: str) -> str:
    """Undo shell double-quote escaping used inside the reference (\\$ and \\")."""
    return text.replace('\\"', '"').replace("\\$", "$")


def one(pattern: str, flags: int = 0) -> str:
    match = re.search(pattern, REF, flags)
    assert match, f"pattern not found in reference: {pattern}"
    return match.group(1)


# ---------- commands extracted from the reference -----------------------------------------------------------------

REF_INSTALL = one(r"tv\.py '(pm install -r [^']+)'")
REF_FORCE_STOP = one(r"tv\.py '(s=\$\(settings get secure enabled_accessibility_services\);[^']*)'")
REF_START_REDIRECT, REF_START_DEFAULT = re.findall(r"START_CMD='([^']+)'", REF)[:2]
REF_GRANT = one(r'"(pm grant com\.gathin\.tvhome android\.permission\.ACCESS_FINE_LOCATION[^"]*)"')
REF_COMPILE = one(r'"(cmd package compile -m speed -f com\.gathin\.tvhome)"')
REF_SET_HOME = one(r"tv\.py '(cmd package set-home-activity --user 0 com\.gathin\.tvhome/\.MainActivity)'")
REF_HOME_QUERY = one(r"HOME_QUERY='([^']+)'")
REF_CLAIMANTS = one(r"tv\.py '(cmd package query-activities[^']+)'")
REF_DISABLE = one(r'DISABLE_STOCK="(pm disable-user --user 0 \$STOCK_LAUNCHER)"')
REF_ENABLE = one(r'"(pm enable --user 0 \$STOCK_LAUNCHER)"')
REF_RESTORE_HOME = unescape(one(r'"(cmd package set-home-activity --user 0 \\\$\(cmd package resolve-activity[^"]*tail -n 1\))"'))

_SECURE_PERM = one(r"SECURE=(android\.permission\.WRITE_SECURE_SETTINGS)")
_READ = unescape(one(r'READ="(.*)"$', re.MULTILINE)).replace("$SECURE", _SECURE_PERM)
REF_SECURE_GRANT = unescape(one(r'STEP="(pm grant com\.gathin\.tvhome \$SECURE && \$READ echo restore-granted ;; esac)"')).replace(
    "$SECURE", _SECURE_PERM
).replace("$READ", _READ)
REF_SECURE_REVOKE = unescape(one(r'STEP="(pm revoke com\.gathin\.tvhome \$SECURE; \$READ ;; .*? esac)"')).replace(
    "$SECURE", _SECURE_PERM
).replace("$READ", _READ)
_ENABLE_SERVICE_TEMPLATE = unescape(one(r'tv\.py "(cmd appops set com\.gathin\.tvhome AUTO_START.*?echo \$1 enabled)"'))


def ref_enable_service(name: str) -> str:
    return _ENABLE_SERVICE_TEMPLATE.replace("$svc", f"{TARGET_PACKAGE}/.{name}").replace("$1", name)


# ---------- the reference is what we say it is --------------------------------------------------------------------


def test_reference_header_names_the_pinned_commit_and_is_not_truncated():
    assert PINNED in REF.splitlines()[1]
    assert len(REF.splitlines()) == 316  # 312 upstream lines + 4 header lines
    assert PINNED in (ROOT / "src" / "cleandeploy" / "config.py").read_text(encoding="utf-8")


# ---------- constants versus reference -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ours", "theirs"),
    [
        (P.CMD_INSTALL_APK, REF_INSTALL),
        (P.CMD_REFRESH_AND_FORCE_STOP, REF_FORCE_STOP),
        (P.CMD_START_LAUNCHER_DEFAULT, REF_START_DEFAULT),
        (P.CMD_START_LAUNCHER_REDIRECT, REF_START_REDIRECT),
        (P.CMD_GRANT_LOCATION, REF_GRANT),
        (P.CMD_COMPILE_PACKAGE, REF_COMPILE),
        (P.CMD_SET_HOME_ACTIVITY, REF_SET_HOME),
        (P.CMD_RESOLVE_HOME, REF_HOME_QUERY),
        (P.CMD_QUERY_HOME_CLAIMANTS, REF_CLAIMANTS),
    ],
)
def test_constant_matches_reference(ours, theirs):
    assert norm(ours) == norm(theirs)


def test_stock_launcher_commands_match_reference():
    pkg = "com.mitv.tvhome"
    assert norm(P.make_disable_stock_command(pkg)) == norm(REF_DISABLE.replace("$STOCK_LAUNCHER", pkg))
    assert norm(P.make_enable_stock_command(pkg)) == norm(REF_ENABLE.replace("$STOCK_LAUNCHER", pkg))
    assert norm(P.make_restore_home_command(pkg)) == norm(REF_RESTORE_HOME.replace("$STOCK_LAUNCHER", pkg))


def test_secure_settings_commands_match_reference():
    assert norm(P.make_write_secure_settings_command(True)[0]) == norm(REF_SECURE_GRANT)
    assert norm(P.make_write_secure_settings_command(False)[0]) == norm(REF_SECURE_REVOKE)
    assert P.make_write_secure_settings_command(True)[1] == "restore-granted"
    assert P.make_write_secure_settings_command(False)[1] == "secure-settings-revoked"


@pytest.mark.parametrize("name", ["InputKeyService", "HomeKeyService"])
def test_enable_service_matches_reference(name):
    assert norm(P.make_enable_service_command(name)) == norm(ref_enable_service(name))


def test_known_stock_launchers_match_reference_list():
    listed = one(r'KNOWN_STOCK_LAUNCHERS="([^"]+)"').split()
    assert set(KNOWN_STOCK_LAUNCHERS) == set(listed)


def test_package_activity_and_staging_path_match_reference():
    assert TARGET_ACTIVITY == f"{TARGET_PACKAGE}/.MainActivity"
    assert REMOTE_STAGING_PATH == "/data/local/tmp/tvhome.apk"
    assert f"tv.py 'pm install -r {REMOTE_STAGING_PATH}" in REF


# ---------- ORDER: what the engine really sends, versus the order in the reference --------------------------------


def engine_commands(apk, **kwargs) -> list[str]:
    tv = SimulatedTV()
    tv.connect()
    info = probe(tv)
    start = len(tv.executed_commands)
    install_launcher(tv, apk, info, host="192.168.1.50", **kwargs)
    return tv.executed_commands[start:]


@pytest.fixture
def apk(tmp_path):
    path = tmp_path / "a.apk"
    path.write_bytes(b"PK\x03\x04x")
    return path


def test_order_when_disabling_stock_matches_reference(apk):
    expected = [
        REF_INSTALL,
        REF_FORCE_STOP,
        REF_START_DEFAULT,
        REF_GRANT,
        REF_COMPILE,
        REF_DISABLE.replace("$STOCK_LAUNCHER", STOCK),
        REF_SET_HOME,
        REF_HOME_QUERY,
        REF_SECURE_REVOKE,
    ]
    assert [norm(c) for c in engine_commands(apk, stock_launcher=STOCK)] == [norm(c) for c in expected]


def test_order_when_keeping_stock_matches_reference_minus_the_noop_echo(apk):
    # Upstream sends `echo stock launcher left alone` here; it changes nothing, so we omit it.
    expected = [
        REF_INSTALL,
        REF_FORCE_STOP,
        REF_START_REDIRECT,  # upstream: STOCK_LAUNCHER=none uses the plain start (no MAIN/HOME intent)
        REF_GRANT,
        REF_COMPILE,
        REF_SET_HOME,  # upstream runs set-home-activity even with none
        REF_HOME_QUERY,
        REF_SECURE_REVOKE,
    ]
    assert [norm(c) for c in engine_commands(apk, stock_launcher=None, keep_stock=True)] == [norm(c) for c in expected]


def test_order_with_key_services_and_restore_matches_reference(apk):
    expected = [
        REF_INSTALL,
        REF_FORCE_STOP,
        REF_START_REDIRECT,
        REF_GRANT,
        REF_COMPILE,
        REF_SET_HOME,
        REF_HOME_QUERY,
        ref_enable_service("InputKeyService"),
        ref_enable_service("HomeKeyService"),
        REF_SECURE_GRANT,
    ]
    got = engine_commands(
        apk,
        keep_stock=True,
        input_key_service=True,
        home_key_service=True,
        restore_key_services=True,
    )
    assert [norm(c) for c in got] == [norm(c) for c in expected]


def test_start_happens_before_disable_and_set_home_after(apk):
    cmds = engine_commands(apk, stock_launcher=STOCK)
    idx = {name: next(i for i, c in enumerate(cmds) if c.startswith(name)) for name in ("am start", "pm disable-user", "cmd package set-home-activity")}
    assert idx["am start"] < idx["pm disable-user"] < idx["cmd package set-home-activity"]
