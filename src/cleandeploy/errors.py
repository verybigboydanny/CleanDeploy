"""Exception hierarchy and exit codes for CleanDeploy."""

from __future__ import annotations


EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2
EXIT_UNSUPPORTED = 3
EXIT_CONNECTION = 4
EXIT_TOOLCHAIN = 5
EXIT_INSTALL = 6
EXIT_VERIFICATION = 7
EXIT_INTERRUPTED = 130


class CleanDeployError(Exception):
    """Base exception for all CleanDeploy errors."""

    exit_code: int = EXIT_FAILURE

    def __init__(self, message: str, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def __str__(self) -> str:
        if self.hint:
            return f"{self.message}\nHint: {self.hint}"
        return self.message


class UsageError(CleanDeployError):
    """Invalid command line arguments or usage."""
    exit_code = EXIT_USAGE


class UnsupportedDeviceError(CleanDeployError):
    """Target device does not meet requirements or has incompatible firmware."""
    exit_code = EXIT_UNSUPPORTED


class ConnectionError_(CleanDeployError):
    """Failed to reach, authenticate, or maintain connection with the TV."""
    exit_code = EXIT_CONNECTION


class ToolchainError(CleanDeployError):
    """Missing or incompatible local tools (Java, Android SDK, Git)."""
    exit_code = EXIT_TOOLCHAIN


class BuildError(CleanDeployError):
    """Building the CleanYourTV launcher APK failed."""
    exit_code = EXIT_TOOLCHAIN


class InstallError(CleanDeployError):
    """Command failed during the installation sequence."""
    exit_code = EXIT_INSTALL


class VerificationError(CleanDeployError):
    """Post-install checks failed (Home not active or verification unsuccessful)."""
    exit_code = EXIT_VERIFICATION


class UserAbort(CleanDeployError):
    """User declined to proceed or aborted the operation."""
    exit_code = EXIT_INTERRUPTED
