"""End-to-end CLI tests on the stateful SimulatedTV.

Policy under test (owner decisions): the stock launcher is preserved by default; disabling needs --disable-stock plus
confirmation; the completion text must describe what the TV reported, never what we hoped for.
The simulator models Android; none of this is hardware evidence.
"""

from __future__ import annotations

from pathlib import Path
import socket

import pytest

from cleandeploy import cli
from cleandeploy.cli import build_parser, probe_adb_port, run
from cleandeploy.errors import (
    ConnectionError_,
    EXIT_FAILURE,
    EXIT_SUCCESS,
    EXIT_VERIFICATION,
    InstallError,
    UnsupportedDeviceError,
    UsageError,
    UserAbort,
    VerificationError,
)
from cleandeploy.install.procedure import CMD_RESOLVE_HOME
from cleandeploy.ui import TerminalPresenter
from tests.fakes import FakeTransport
from tests.sim_tv import STOCK, SimulatedTV


class CapturePresenter(TerminalPresenter):
    """Silent presenter that records what the user would have been told and asked."""

    def __init__(self, answers: dict[str, bool] | None = None, default_answer: bool = True):
        super().__init__(non_interactive=True, use_color=False)
        self.answers = answers or {}
        self.default_answer = default_answer
        self.questions: list[str] = []
        self.warnings: list[str] = []
        self.errors: list[str] = []
        self.completion: list[str] = []
        self.plan: list[str] = []

    def banner(self) -> None: ...
    def step(self, index: int, total: int, title: str) -> None: ...
    def info(self, msg: str) -> None: ...
    def show_device(self, info, verdict) -> None: ...
    def show_report(self, report) -> None: ...

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def error(self, msg: str, hint: str | None = None) -> None:
        self.errors.append(msg)

    def show_plan(self, lines: list[str]) -> None:
        self.plan = list(lines)

    def show_completion(self, lines: list[str]) -> None:
        self.completion = list(lines)

    def confirm(self, question: str, default: bool = False) -> bool:
        self.questions.append(question)
        for key, value in self.answers.items():
            if key in question:
                return value
        return self.default_answer


@pytest.fixture
def apk(tmp_path: Path) -> Path:
    path = tmp_path / "app-release.apk"
    path.write_bytes(b"PK\x03\x04mock_apk")
    return path


def go(argv: list[str], tv: FakeTransport, presenter: CapturePresenter | None = None):
    args = build_parser().parse_args(argv)
    presenter = presenter or CapturePresenter()
    return run(args, presenter=presenter, transport_factory=lambda host, port: tv), presenter


def modified(tv: SimulatedTV) -> list[str]:
    return [c for c in tv.executed_commands if c.startswith(("pm install", "pm disable-user", "cmd package set-home"))]


# ---------------------------------------------------------------- parser -----------------------------------------


def test_parser_defaults_preserve_stock():
    args = build_parser().parse_args(["192.168.1.50"])
    assert args.host == "192.168.1.50"
    assert args.port == 5555
    assert args.apk is None
    assert args.disable_stock is False
    assert args.keep_stock is False
    assert args.restore_stock is None
    assert args.yes is False


# ---------------------------------------------------------------- default policy: stock preserved -----------------


def test_default_run_never_disables_the_stock_launcher(apk):
    tv = SimulatedTV()
    code, ui = go(["192.168.1.100", "--apk", str(apk), "-y"], tv)
    assert code == EXIT_SUCCESS
    assert not [c for c in tv.executed_commands if c.startswith("pm disable-user")]
    assert tv.stock_enabled
    assert any("LEFT ENABLED" in line for line in ui.plan)
    assert not any("DISABLED" in line for line in ui.completion)


def test_default_run_completion_matches_what_the_tv_reported(apk):
    tv = SimulatedTV()
    _, ui = go(["192.168.1.100", "--apk", str(apk), "-y"], tv)
    text = " ".join(ui.completion)
    assert "default Home" in text and "NOT the default Home" not in text


def test_default_run_when_android_keeps_stock_as_home_says_so_plainly(apk):
    tv = SimulatedTV(set_home_succeeds=False)
    code, ui = go(["192.168.1.100", "--apk", str(apk), "-y"], tv)
    assert code == EXIT_SUCCESS  # installed and verified, just not Home: allowed in keep mode
    text = " ".join(ui.completion)
    assert "NOT the default Home" in text
    assert STOCK in text  # states what Home really is
    assert "installed and the TV reports it as the default Home" not in text


def test_google_tv_behaviour_stock_keeps_home_despite_set_home_success(apk):
    # Observed on a real Android 14 Google TV image: set-home-activity says Success but the Home button still opens the stock launcher.
    tv = SimulatedTV(stock_keeps_home=True)
    code, ui = go(["192.168.1.100", "--apk", str(apk), "-y"], tv)
    assert code == EXIT_SUCCESS
    text = " ".join(ui.completion)
    assert "NOT the default Home" in text and STOCK in text


def test_google_tv_behaviour_disabling_stock_hands_home_to_cleanyourtv(apk):
    tv = SimulatedTV(stock_keeps_home=True)
    code, ui = go(["192.168.1.100", "--apk", str(apk), "--disable-stock", "-y"], tv)
    assert code == EXIT_SUCCESS and not tv.stock_enabled
    assert "default Home" in " ".join(ui.completion) and "NOT the default Home" not in " ".join(ui.completion)


def test_default_run_asks_only_the_proceed_question(apk):
    tv = SimulatedTV()
    _, ui = go(["192.168.1.100", "--apk", str(apk)], tv)
    assert ui.questions == ["Proceed with installation on TV?"]


def test_declining_proceed_changes_nothing(apk):
    tv = SimulatedTV()
    with pytest.raises(UserAbort):
        go(["192.168.1.100", "--apk", str(apk)], tv, CapturePresenter(default_answer=False))
    assert modified(tv) == []


# ---------------------------------------------------------------- opt-in disabling ---------------------------------


def test_disable_stock_with_yes_flag_counts_as_explicit_consent(apk, isolated_home):
    tv = SimulatedTV()
    code, ui = go(["192.168.1.100", "--apk", str(apk), "--disable-stock", "-y"], tv)
    assert code == EXIT_SUCCESS
    assert not tv.stock_enabled
    text = "\n".join(ui.completion)
    assert f"--restore-stock {STOCK}" in text  # tells the user exactly how to undo it
    assert "recovery" in text.lower() or "sh " in text
    assert any("will be disabled" in w for w in ui.warnings)  # the risk was stated before acting


def test_disable_stock_interactive_requires_its_own_yes(apk):
    tv = SimulatedTV()
    ui = CapturePresenter(answers={"Disable the stock launcher": False})
    with pytest.raises(UserAbort, match="not disabled"):
        go(["192.168.1.100", "--apk", str(apk), "--disable-stock"], tv, ui)
    assert modified(tv) == []
    assert tv.stock_enabled
    assert any("Disable the stock launcher" in q for q in ui.questions)


def test_disable_stock_interactive_with_both_yes(apk):
    tv = SimulatedTV()
    code, ui = go(["192.168.1.100", "--apk", str(apk), "--disable-stock"], tv)
    assert code == EXIT_SUCCESS and not tv.stock_enabled
    assert len(ui.questions) == 2  # disable confirmation + proceed


def test_disable_stock_failure_rolls_back_through_the_cli(apk):
    tv = SimulatedTV(wizard_claims=True, set_home_succeeds=False)
    # the wizard claiming Home is blocked up front in disable mode...
    with pytest.raises(UnsupportedDeviceError):
        go(["192.168.1.100", "--apk", str(apk), "--disable-stock", "-y"], tv)
    assert tv.stock_enabled and modified(tv) == []


def test_post_install_home_takeover_is_rolled_back_by_verification(apk):
    class Flaky(SimulatedTV):
        """Home answers correctly during install, then something else grabs it before verification reads it."""

        def __init__(self):
            super().__init__()
            self.home_reads = 0

        def _respond(self, c: str) -> str:
            if c == CMD_RESOLVE_HOME:
                self.home_reads += 1
                if self.home_reads == 3:  # 1 probe, 2 engine, 3 verification
                    return "priority=0\n  com.random.launcher/.Home\n"
            return super()._respond(c)

    tv = Flaky()
    tv.command_handlers.clear()
    tv.add_handler(lambda _c: True, tv._respond)
    with pytest.raises(VerificationError, match="owns Home again"):
        go(["192.168.1.100", "--apk", str(apk), "--disable-stock", "-y"], tv)
    assert tv.stock_enabled and tv.home_owner() == STOCK


# ---------------------------------------------------------------- contradictory options -----------------------------


@pytest.mark.parametrize(
    "extra",
    [
        ["--stock-launcher", STOCK],  # names a launcher but does not ask to disable
        ["--disable-stock", "--keep-stock"],
        ["--disable-stock", "--stock-launcher", "none"],
        ["--disable-stock", "--stock-launcher", "com.x; reboot"],
        ["--restore-stock", "com.x; reboot"],
    ],
)
def test_contradictory_or_unsafe_options_are_rejected_before_any_connection(apk, extra):
    tv = SimulatedTV()
    with pytest.raises(UsageError):
        go(["192.168.1.100", "--apk", str(apk), "-y", *extra], tv)
    assert tv.executed_commands == []


# ---------------------------------------------------------------- failure reporting --------------------------------


def test_missing_secure_settings_ack_fails_verification_with_exit_code_7(apk):
    tv = SimulatedTV(secure_ack_works=False)
    with pytest.raises(VerificationError) as err:
        go(["192.168.1.100", "--apk", str(apk), "-y"], tv)
    assert "WRITE_SECURE_SETTINGS" in str(err.value)
    assert err.value.exit_code == EXIT_VERIFICATION


def test_unsupported_sdk_changes_nothing(apk):
    tv = SimulatedTV(sdk=23)
    with pytest.raises(UnsupportedDeviceError):
        go(["192.168.1.100", "--apk", str(apk), "-y"], tv)
    assert modified(tv) == []


def test_connection_error_propagates(apk):
    tv = FakeTransport()
    tv.fail_connect_with = ConnectionError_("Connection refused on 192.168.1.100:5555")
    with pytest.raises(ConnectionError_):
        go(["192.168.1.100", "--apk", str(apk), "-y"], tv)


def test_install_failure_is_an_error_not_a_success(apk):
    tv = SimulatedTV()
    tv.fail_on("pm install", lambda: ConnectionError_("dropped"), times=1)
    with pytest.raises((ConnectionError_, InstallError)):
        go(["192.168.1.100", "--apk", str(apk), "-y"], tv)
    assert tv.stock_enabled


# ---------------------------------------------------------------- --restore-stock ----------------------------------


def test_restore_stock_command_recovers_a_disabled_stock_launcher():
    tv = SimulatedTV()
    tv.installed = True
    tv.disabled.add(STOCK)
    tv.home_pref = "com.gathin.tvhome"
    code, _ = go(["192.168.1.100", "--restore-stock", STOCK], tv)
    assert code == EXIT_SUCCESS
    assert tv.stock_enabled and tv.home_owner() == STOCK


def test_restore_stock_command_reports_failure_honestly():
    tv = SimulatedTV()
    tv.disabled.add(STOCK)
    tv.fail_on("pm enable --user 0", lambda: ConnectionError_("down"), times=10)
    code, ui = go(["192.168.1.100", "--restore-stock", STOCK], tv)
    assert code == EXIT_FAILURE
    assert ui.errors


# ---------------------------------------------------------------- --check-adb-closed ------------------------------


@pytest.mark.parametrize(("state", "code", "needle"), [("closed", EXIT_SUCCESS, "refused"), ("open", EXIT_FAILURE, "OPEN"), ("unknown", EXIT_FAILURE, "does NOT prove")])
def test_adb_port_check_is_tri_state(monkeypatch, state, code, needle):
    monkeypatch.setattr(cli, "probe_adb_port", lambda host, port, timeout_s=2.0: state)
    args = build_parser().parse_args(["192.168.1.100", "--check-adb-closed"])
    ui = CapturePresenter()
    infos: list[str] = []
    ui.info = infos.append  # type: ignore[method-assign]
    assert run(args, presenter=ui) == code
    assert needle in " ".join(infos + ui.warnings)


def test_probe_adb_port_distinguishes_refused_from_open():
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    try:
        assert probe_adb_port("127.0.0.1", port) == "open"
    finally:
        listener.close()
    assert probe_adb_port("127.0.0.1", port) == "closed"  # nothing listens any more: actively refused


def test_probe_adb_port_timeout_is_unknown_not_closed(monkeypatch):
    class Silent:
        def settimeout(self, _t): ...
        def connect(self, _addr):
            raise socket.timeout("timed out")
        def close(self): ...

    monkeypatch.setattr(cli.socket, "socket", lambda *a, **k: Silent())
    assert probe_adb_port("192.0.2.1", 5555) == "unknown"


def test_find_default_apk_detects_provided_apk():
    apk = cli.find_default_apk()
    assert apk is not None
    assert apk.suffix == ".apk"
    assert apk.is_file()


# ---------------------------------------------------------------- --uninstall & --recover & --status ------------------


def test_cli_uninstall_command_restores_stock_and_removes_launcher():
    tv = SimulatedTV()
    tv.installed = True
    tv.disabled.add(STOCK)
    tv.home_pref = "com.gathin.tvhome"
    code, ui = go(["192.168.1.100", "--uninstall"], tv)
    assert code == EXIT_SUCCESS
    assert tv.stock_enabled
    assert not tv.installed
    assert tv.home_owner() == STOCK


def test_cli_recover_command_auto_detects_and_recovers_stock():
    tv = SimulatedTV()
    tv.installed = True
    tv.disabled.add(STOCK)
    tv.home_pref = "com.gathin.tvhome"
    code, _ = go(["192.168.1.100", "--recover"], tv)
    assert code == EXIT_SUCCESS
    assert tv.stock_enabled
    assert tv.home_owner() == STOCK


def test_cli_status_command_probes_device_without_changing_anything():
    tv = SimulatedTV()
    commands_before = len(tv.executed_commands)
    code, _ = go(["192.168.1.100", "--status"], tv)
    assert code == EXIT_SUCCESS
    assert tv.stock_enabled
    assert not any(c.startswith(("pm install", "pm disable", "cmd package set-home")) for c in tv.executed_commands[commands_before:])


def test_cli_interactive_menu_quit():
    class QuitPresenter(TerminalPresenter):
        def show_menu(self) -> str:
            return "q"

    tv = SimulatedTV()
    args = build_parser().parse_args([])
    presenter = QuitPresenter(non_interactive=False, use_color=False)
    code = run(args, presenter=presenter, transport_factory=lambda host, port: tv)
    assert code == EXIT_SUCCESS


# ---------------------------------------------------------------- --list-apps / --disable-app / --enable-app -------


def test_cli_list_apps_shows_packages():
    tv = SimulatedTV()
    tv.disabled.add("com.netflix.ninja")
    shown = []

    class ListPresenter(CapturePresenter):
        def show_apps(self, apps):
            shown.extend(apps)

    ui = ListPresenter()
    code, _ = go(["192.168.1.100", "--list-apps"], tv, ui)
    assert code == EXIT_SUCCESS
    assert any(a.package == "com.netflix.ninja" and not a.enabled for a in shown)
    assert any(a.package == "com.spotify.tv.android" and a.enabled for a in shown)


def test_cli_disable_app_requires_confirmation_and_disables():
    tv = SimulatedTV()
    ui = CapturePresenter(answers={"Disable com.netflix.ninja": False})
    with pytest.raises(UserAbort):
        go(["192.168.1.100", "--disable-app", "com.netflix.ninja"], tv, ui)
    assert "com.netflix.ninja" not in tv.disabled

    code, _ = go(["192.168.1.100", "--disable-app", "com.netflix.ninja", "-y"], tv)
    assert code == EXIT_SUCCESS
    assert "com.netflix.ninja" in tv.disabled


def test_cli_enable_app_re_enables_package():
    tv = SimulatedTV()
    tv.disabled.add("com.netflix.ninja")
    code, _ = go(["192.168.1.100", "--enable-app", "com.netflix.ninja"], tv)
    assert code == EXIT_SUCCESS
    assert "com.netflix.ninja" not in tv.disabled


@pytest.mark.parametrize(
    "extra",
    [
        ["--all-apps"],
        ["--disabled-apps"],
        ["--disable-app", "com.x; reboot"],
        ["--enable-app", "com.x; reboot"],
        ["--disable-app", "com.netflix.ninja", "--enable-app", "com.netflix.ninja"],
        ["--list-apps", "--disable-app", "com.netflix.ninja"],
    ],
)
def test_cli_app_flag_validation_rejects_bad_combinations(extra):
    tv = SimulatedTV()
    with pytest.raises(UsageError):
        go(["192.168.1.100", *extra], tv)
    assert tv.executed_commands == []

