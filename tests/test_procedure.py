"""Golden-file and consistency test for the installation procedure."""

from pathlib import Path

from cleandeploy.config import TARGET_ACTIVITY, TARGET_PACKAGE
from cleandeploy.install.procedure import (
    CMD_COMPILE_PACKAGE,
    CMD_GRANT_LOCATION,
    CMD_INSTALL_APK,
    CMD_REFRESH_AND_FORCE_STOP,
    CMD_RESOLVE_HOME,
    CMD_SET_HOME_ACTIVITY,
    CMD_START_LAUNCHER_DEFAULT,
    make_disable_stock_command,
)


def test_procedure_matches_golden_file():
    golden_path = Path(__file__).parent / "golden" / "upstream_sequence.txt"
    assert golden_path.is_file(), f"Missing golden sequence file: {golden_path}"

    golden_text = golden_path.read_text(encoding="utf-8").strip()
    golden_lines = [line.strip() for line in golden_text.splitlines() if line.strip()]

    stock_pkg = "com.google.android.apps.tv.launcherx"
    evaluated_commands = [
        CMD_INSTALL_APK,
        CMD_REFRESH_AND_FORCE_STOP,
        CMD_START_LAUNCHER_DEFAULT,
        CMD_GRANT_LOCATION,
        CMD_COMPILE_PACKAGE,
        make_disable_stock_command(stock_pkg),
        CMD_SET_HOME_ACTIVITY,
        CMD_RESOLVE_HOME,
    ]

    expected_golden = [line.replace("{STOCK_LAUNCHER}", stock_pkg) for line in golden_lines]

    assert len(evaluated_commands) == len(expected_golden)
    for i, (actual, expected) in enumerate(zip(evaluated_commands, expected_golden)):
        assert actual == expected, f"Step {i+1} mismatch:\nActual:   {actual}\nExpected: {expected}"


def test_make_disable_stock_command_none():
    assert make_disable_stock_command("none") == "echo stock launcher left alone"
    assert make_disable_stock_command(None) == "echo stock launcher left alone"
