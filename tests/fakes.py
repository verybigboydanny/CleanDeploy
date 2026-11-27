"""Fake ADB transport and scripted device for unit and integration testing."""

from __future__ import annotations

import os
from typing import Callable

from cleandeploy.adb.transport import AdbTransport
from cleandeploy.config import (
    DEFAULT_PUSH_TIMEOUT_S,
    DEFAULT_SHELL_TIMEOUT_S,
    KNOWN_STOCK_LAUNCHERS,
    TARGET_PACKAGE,
)
from cleandeploy.errors import ConnectionError_, InstallError


class FakeTransport:
    """Scripted in-memory fake device implementing the AdbTransport protocol."""

    def __init__(self) -> None:
        self.connected = False
        self.closed = False
        self.executed_commands: list[str] = []
        self.pushed_files: list[tuple[str, str]] = []
        self.command_responses: dict[str, str] = {}
        self.command_handlers: list[tuple[Callable[[str], bool], Callable[[str], str]]] = []
        self.fail_connect_with: Exception | None = None
        self.fail_push_with: Exception | None = None
        # strict=True makes an unregistered command raise instead of silently answering "".
        # The default stays False only so older tests keep working; new tests should set it.
        self.strict = False
        # Failure injection: (substring, exception_factory, remaining_hits). Fires when a command contains substring.
        self.failures: list[list] = []

    def fail_on(self, substring: str, exc_factory: Callable[[], BaseException], times: int = 1) -> None:
        """Raise exc_factory() the next `times` times a command containing `substring` is sent."""
        self.failures.append([substring, exc_factory, times])

    def expect(self, command: str, response: str) -> None:
        """Register an exact command -> output mapping."""
        self.command_responses[command] = response

    def add_handler(
        self,
        predicate: Callable[[str], bool],
        handler: Callable[[str], str],
    ) -> None:
        """Register a dynamic command handler."""
        self.command_handlers.append((predicate, handler))

    def setup_mock_device(
        self,
        model: str = "Chromecast with Google TV",
        device: str = "sabrina",
        manufacturer: str = "Google",
        release: str = "12",
        sdk: int = 31,
        build_id: str = "STTE.230915.005",
        adb_secure: str = "1",
        home_package: str = "com.google.android.apps.tv.launcherx",
        claimants: tuple[str, ...] = ("com.google.android.apps.tv.launcherx",),
        launcher_installed: bool = False,
    ) -> None:
        """Helper to populate standard responses for device probing."""
        self.expect("getprop ro.product.model", model)
        self.expect("getprop ro.product.device", device)
        self.expect("getprop ro.product.manufacturer", manufacturer)
        self.expect("getprop ro.build.version.release", release)
        self.expect("getprop ro.build.version.sdk", str(sdk))
        self.expect("getprop ro.build.display.id", build_id)
        self.expect("getprop ro.adb.secure", adb_secure)

        self.expect(
            "cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME",
            f"priority=0 preferredOrder=0 match=0x108000 specific=false needForChooser=false\n  {home_package}/.MainActivity",
        )

        claimants_text = "\n".join(f"  {c}/.MainActivity" for c in claimants)
        self.expect(
            "cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.HOME",
            claimants_text,
        )

        pm_list = f"package:{TARGET_PACKAGE}" if launcher_installed else ""
        self.expect(f"pm list packages {TARGET_PACKAGE}", pm_list)

    def connect(self) -> None:
        if self.fail_connect_with:
            raise self.fail_connect_with
        self.connected = True

    def shell(self, command: str, timeout_s: float = DEFAULT_SHELL_TIMEOUT_S) -> str:
        if not self.connected:
            raise ConnectionError_("FakeTransport is not connected.")
        self.executed_commands.append(command)

        for hook in self.failures:
            if hook[2] > 0 and hook[0] in command:
                hook[2] -= 1
                raise hook[1]()

        # Exact match
        if command in self.command_responses:
            return self.command_responses[command]

        # Dynamic match
        for predicate, handler in self.command_handlers:
            if predicate(command):
                return handler(command)

        if self.strict:
            raise AssertionError(f"Unexpected command sent to the TV in strict mode: {command!r}")

        # Default fallback
        return ""

    def push_file(
        self,
        local: str,
        remote: str,
        timeout_s: float = DEFAULT_PUSH_TIMEOUT_S,
    ) -> None:
        if not self.connected:
            raise ConnectionError_("FakeTransport is not connected.")
        if self.fail_push_with:
            raise self.fail_push_with
        if not os.path.exists(local):
            raise InstallError(f"Local file does not exist: {local}")

        self.pushed_files.append((local, remote))

    def close(self) -> None:
        self.closed = True
        self.connected = False
