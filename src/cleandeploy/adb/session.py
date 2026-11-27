"""ADB session management and command execution helpers."""

from __future__ import annotations

import logging
from types import TracebackType
from typing import Iterator

from cleandeploy.adb.transport import AdbTransport
from cleandeploy.config import DEFAULT_SHELL_TIMEOUT_S
from cleandeploy.errors import ConnectionError_

logger = logging.getLogger("cleandeploy.adb.session")


class AdbSession:
    """Manages an active ADB session over an AdbTransport."""

    def __init__(self, transport: AdbTransport) -> None:
        self.transport = transport
        self._is_open = False

    def __enter__(self) -> AdbSession:
        self.open()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()

    def open(self) -> None:
        """Connect to the device."""
        if not self._is_open:
            logger.info("Opening ADB connection...")
            self.transport.connect()
            self._is_open = True
            logger.info("ADB connection established.")

    def close(self) -> None:
        """Close the device connection."""
        if self._is_open:
            logger.info("Closing ADB connection.")
            try:
                self.transport.close()
            finally:
                self._is_open = False

    def run(self, command: str, timeout_s: float = DEFAULT_SHELL_TIMEOUT_S) -> str:
        """Execute a single command on the device.

        Enforces one command per call. Normalizes line endings (removes \\r).
        """
        if not self._is_open:
            raise ConnectionError_("Session is not open. Call open() first.")

        # Disallow newline injection or multiple chained commands
        if "\n" in command or "\r" in command:
            raise ValueError(f"Single command expected, newline found in: {command!r}")

        logger.debug("Executing shell command: %s", command)
        output = self.transport.shell(command, timeout_s=timeout_s)
        # Normalize CRLF -> LF
        normalized = output.replace("\r\n", "\n").replace("\r", "\n")
        logger.debug("Command result (%d bytes)", len(normalized))
        return normalized
