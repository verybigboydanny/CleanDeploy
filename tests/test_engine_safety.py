"""Engine safety tests against the stateful SimulatedTV.

These assert OUTCOMES on the simulated TV (which launcher is enabled, who owns Home), not canned strings.
The simulator models Android; it is not hardware evidence.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from cleandeploy.config import SETUPWRAITH_PACKAGE, TARGET_PACKAGE
from cleandeploy.device.probe import probe
from cleandeploy.errors import ConnectionError_, InstallError
from cleandeploy.install.engine import (
    HOME_CHOOSER_HANDOVER,
    HOME_OURS,
    HOME_STOCK_KEPT,
    install_launcher,
)
from cleandeploy.install.procedure import CMD_RESOLVE_HOME, CMD_SET_HOME_ACTIVITY
from cleandeploy.install.verify import verify_installation
from tests.sim_tv import STOCK, SimulatedTV


@pytest.fixture
def apk(tmp_path: Path) -> Path:
    path = tmp_path / "app-release.apk"
    path.write_bytes(b"PK\x03\x04mock_apk")
    return path


def run_install(tv: SimulatedTV, apk: Path, arm=None, **kwargs):
    """Probe first, then arm failure injection (so it hits the engine, not the probe), then install."""
    tv.connect()
    info = probe(tv)
    if arm:
        arm()
    messages: list[str] = []
    kwargs.setdefault("host", "192.168.1.50")
    outcome = install_launcher(tv, apk, info, progress_cb=messages.append, **kwargs)
    return outcome, messages


def disabled_commands(tv: SimulatedTV) -> list[str]:
    return [c for c in tv.executed_commands if c.startswith("pm disable-user")]


# ---------------------------------------------------------------- keep-stock (default policy) -------------------


def test_keep_stock_never_disables_and_reports_real_home(apk):
    tv = SimulatedTV()
    outcome, messages = run_install(tv, apk, stock_launcher=None, keep_stock=True)
    assert disabled_commands(tv) == []
    assert tv.stock_enabled
    assert outcome.stock_disabled is None
    assert outcome.recovery_script is None  # nothing disabled, nothing to recover
    assert outcome.home_state == HOME_OURS
    assert outcome.home_component.startswith(f"{TARGET_PACKAGE}/")
    assert any(TARGET_PACKAGE in m and "Home resolves to" in m for m in messages)


def test_keep_stock_when_android_refuses_home_switch_says_not_default_home(apk):
    tv = SimulatedTV(set_home_succeeds=False)
    outcome, messages = run_install(tv, apk, stock_launcher=None, keep_stock=True)
    assert outcome.home_state == HOME_STOCK_KEPT
    assert outcome.set_home_ok is False
    assert outcome.home_component.startswith(f"{STOCK}/")
    joined = " ".join(messages)
    assert "NOT the default Home" in joined
    assert "Home verified" not in joined  # the old false claim must never come back
    assert tv.stock_enabled


def test_keep_stock_with_silent_tv_is_a_failure_not_a_pass(apk):
    tv = SimulatedTV()
    arm = lambda: tv.fail_on(CMD_RESOLVE_HOME, lambda: ConnectionError_("link down"), times=5)
    with pytest.raises(InstallError, match="stopped answering"):
        run_install(tv, apk, arm=arm, stock_launcher=None, keep_stock=True)
    assert disabled_commands(tv) == []


# ---------------------------------------------------------------- disable mode -----------------------------------


def test_disable_mode_success_writes_recovery_script_for_the_real_package(apk, isolated_home):
    tv = SimulatedTV()
    outcome, _ = run_install(tv, apk, stock_launcher=STOCK)
    assert not tv.stock_enabled
    assert outcome.home_state == HOME_OURS
    assert outcome.recovery_script is not None and outcome.recovery_script.is_file()
    assert STOCK in outcome.recovery_script.read_text(encoding="utf-8")
    assert str(isolated_home) in str(outcome.recovery_script)  # written under the (test) home, not the real one


def test_disable_mode_home_takeover_by_wizard_rolls_back(apk):
    tv = SimulatedTV(wizard_claims=True, set_home_succeeds=False)
    with pytest.raises(InstallError) as err:
        run_install(tv, apk, stock_launcher=STOCK)
    assert tv.stock_enabled, "stock launcher must be re-enabled"
    assert tv.home_owner() == STOCK, "and must own Home again"
    assert "owns Home again" in str(err.value)


def test_chooser_handover_kept_only_with_success_and_claimant(apk):
    # A second launcher keeps claiming Home, so Android may answer with the chooser even though our switch took.
    tv = SimulatedTV(extra_claimants=("com.other.launcher",))
    outcome, _ = run_install(tv, apk, stock_launcher=STOCK)
    assert outcome.home_state in (HOME_OURS, HOME_CHOOSER_HANDOVER)
    # Same situation but set-home-activity did NOT succeed: must roll back, not accept the chooser.
    tv2 = SimulatedTV(extra_claimants=("com.other.launcher",), set_home_succeeds=False)
    with pytest.raises(InstallError):
        run_install(tv2, apk, stock_launcher=STOCK)
    assert tv2.stock_enabled


# ---------------------------------------------------------------- failure injection after disable ---------------


def test_exception_right_after_disable_command_triggers_rollback(apk):
    tv = SimulatedTV()
    arm = lambda: tv.fail_on("pm disable-user", lambda: ConnectionError_("link dropped mid-command"))
    with pytest.raises(InstallError, match="link dropped"):
        run_install(tv, apk, arm=arm, stock_launcher=STOCK)
    assert tv.stock_enabled  # state was unknown after the drop, so recovery ran


def test_connection_drop_while_reading_home_triggers_rollback(apk):
    tv = SimulatedTV()
    arm = lambda: tv.fail_on(CMD_RESOLVE_HOME, lambda: ConnectionError_("link dropped"), times=1)
    with pytest.raises(InstallError):
        run_install(tv, apk, arm=arm, stock_launcher=STOCK)
    assert tv.stock_enabled
    assert tv.home_owner() == STOCK


def test_ctrl_c_after_disable_restores_stock_then_reraises(apk):
    tv = SimulatedTV()
    arm = lambda: tv.fail_on(CMD_SET_HOME_ACTIVITY, KeyboardInterrupt)
    with pytest.raises(KeyboardInterrupt):
        run_install(tv, apk, arm=arm, stock_launcher=STOCK)
    assert tv.stock_enabled
    assert tv.home_owner() == STOCK


def test_unrecoverable_link_reports_incomplete_recovery_with_exact_command(apk):
    tv = SimulatedTV()

    def arm():
        tv.fail_on(CMD_RESOLVE_HOME, lambda: ConnectionError_("link dropped"), times=1)
        tv.fail_on("pm enable --user 0", lambda: ConnectionError_("still down"), times=10)

    with pytest.raises(InstallError) as err:
        run_install(tv, apk, arm=arm, stock_launcher=STOCK)
    assert not tv.stock_enabled  # honest: we could not restore it
    assert "could not be reached" in str(err.value) or "Recovery incomplete" in str(err.value)
    assert f"--restore-stock {STOCK}" in (err.value.hint or "")


# ---------------------------------------------------------------- failures before the stock launcher is touched -


def test_install_failure_leaves_stock_untouched(apk):
    tv = SimulatedTV()
    tv.connect()
    info = probe(tv)
    tv.push_file = lambda *a, **k: None  # type: ignore[assignment]  # nothing staged, so pm install is refused
    with pytest.raises(InstallError, match="pm install failed"):
        install_launcher(tv, apk, info, stock_launcher=STOCK)
    assert tv.stock_enabled
    assert disabled_commands(tv) == []


def test_launcher_that_does_not_start_aborts_before_disable(apk):
    tv = SimulatedTV()
    tv.connect()
    info = probe(tv)
    original = tv._respond

    def never_starts(c: str) -> str:
        if c.startswith("am start"):
            return "Error: Activity class does not exist.\n"
        return original(c)

    tv.command_handlers.clear()
    tv.add_handler(lambda _c: True, never_starts)
    with pytest.raises(InstallError, match="failed to start"):
        install_launcher(tv, apk, info, stock_launcher=STOCK)
    assert tv.stock_enabled and disabled_commands(tv) == []


@pytest.mark.parametrize("bad", ["com.x; reboot", "$(reboot)", "a b", "com.gathin.tvhome", SETUPWRAITH_PACKAGE])
def test_refuses_unsafe_or_protected_stock_names_before_touching_the_tv(apk, bad):
    tv = SimulatedTV()
    tv.connect()
    info = probe(tv)
    before = len(tv.executed_commands)
    with pytest.raises(InstallError, match="Nothing was changed"):
        install_launcher(tv, apk, info, stock_launcher=bad)
    assert len(tv.executed_commands) == before  # not a single command sent
    assert not tv.pushed_files


def test_empty_stock_name_means_nothing_is_disabled(apk):
    tv = SimulatedTV()
    outcome, _ = run_install(tv, apk, stock_launcher="")
    assert disabled_commands(tv) == []
    assert outcome.stock_disabled is None


# ---------------------------------------------------------------- WRITE_SECURE_SETTINGS acknowledgement ----------


def test_missing_secure_settings_ack_is_reported_not_swallowed(apk):
    tv = SimulatedTV(secure_ack_works=False)
    outcome, messages = run_install(tv, apk, stock_launcher=None, keep_stock=True)
    assert outcome.secure_ack is False
    assert any("NOT confirmed" in m for m in messages)
    report = verify_installation(
        tv,
        keep_stock=True,
        stock_launcher_kept=STOCK,
        set_home_ok=outcome.set_home_ok,
        secure_ack=outcome.secure_ack,
        secure_marker=outcome.secure_marker,
    )
    assert report.passed is False
    assert report.checks[-1].name == "WRITE_SECURE_SETTINGS state"


def test_full_happy_path_verifies_on_simulated_tv(apk):
    tv = SimulatedTV()
    outcome, _ = run_install(tv, apk, stock_launcher=STOCK)
    report = verify_installation(
        tv,
        stock_launcher_disabled=outcome.stock_disabled,
        set_home_ok=outcome.set_home_ok,
        secure_ack=outcome.secure_ack,
        secure_marker=outcome.secure_marker,
    )
    assert report.passed, [c for c in report.checks if not c.passed]
    assert report.home_is_cleanyourtv is True
