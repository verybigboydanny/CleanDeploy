"""ADB transport interfaces and implementations."""

from __future__ import annotations

import base64
import errno
import hashlib
import os
import re
import socket
import sys
from typing import Protocol, runtime_checkable

from cleandeploy.config import (
    B64_CHUNK_SIZE,
    DEFAULT_ADB_PORT,
    DEFAULT_AUTH_TIMEOUT_S,
    DEFAULT_CONNECT_TIMEOUT_S,
    DEFAULT_PUSH_TIMEOUT_S,
    DEFAULT_SHELL_TIMEOUT_S,
    SHELL_COMMAND_LIMIT,
)
from cleandeploy.errors import ConnectionError_, InstallError


@runtime_checkable
class AdbTransport(Protocol):
    """Protocol for communicating with an Android device over ADB."""

    def connect(self) -> None:
        """Establish connection and authenticate with the TV."""
        ...

    def shell(self, command: str, timeout_s: float = DEFAULT_SHELL_TIMEOUT_S) -> str:
        """Execute a single shell command on the TV and return the output."""
        ...

    def push_file(
        self,
        local: str,
        remote: str,
        timeout_s: float = DEFAULT_PUSH_TIMEOUT_S,
    ) -> None:
        """Push a local file to the TV and verify its MD5 checksum."""
        ...

    def close(self) -> None:
        """Close the underlying connection."""
        ...


REMOTE_SAFE_RE = re.compile(r"/[A-Za-z0-9._/-]+")


def is_safe_remote_path(path: str) -> bool:
    """Validate remote path safety for shell interpolation."""
    return bool(REMOTE_SAFE_RE.fullmatch(path)) and ".." not in path and not path.endswith("/")


def quote_remote(path: str) -> str:
    """Quote a validated remote path for remote shell commands."""
    if not is_safe_remote_path(path):
        raise ValueError(f"Unsafe remote path: {path!r}")
    return f"'{path}'"


class AdbShellTransport:
    """Pure-Python ADB transport using adb_shell."""

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_ADB_PORT,
        connect_timeout_s: float = DEFAULT_CONNECT_TIMEOUT_S,
        auth_timeout_s: float = DEFAULT_AUTH_TIMEOUT_S,
        key_dir: str | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.connect_timeout_s = connect_timeout_s
        self.auth_timeout_s = auth_timeout_s
        self.key_dir = (
            key_dir
            if key_dir is not None
            else os.path.join(os.path.expanduser("~"), ".cleandeploy", "adbkey")
        )
        self._device: object | None = None
        self._connected = False

    def _get_signers(self) -> list:
        try:
            from adb_shell.auth.keygen import keygen
            from adb_shell.auth.sign_pythonrsa import PythonRSASigner
        except ImportError as exc:
            raise ConnectionError_(
                "adb_shell is not installed or missing required crypto dependencies.",
                hint="Install with `pip install adb-shell`.",
            ) from exc

        signers = []
        os.makedirs(self.key_dir, mode=0o700, exist_ok=True)
        key_file = os.path.join(self.key_dir, "adbkey")

        # Reuse ~/.android/adbkey if available
        stock_key = os.path.join(os.path.expanduser("~"), ".android", "adbkey")
        stock_pub = stock_key + ".pub"
        has_stock = os.path.exists(stock_key) and os.path.exists(stock_pub)

        if not os.path.exists(key_file):
            if has_stock:
                key_file = stock_key
            else:
                old_umask = os.umask(0o077)
                try:
                    keygen(key_file)
                finally:
                    os.umask(old_umask)

        if os.name != "nt" and key_file != stock_key:
            try:
                os.chmod(key_file, 0o600)
            except OSError:
                pass

        with open(key_file, "r", encoding="utf-8") as f:
            priv = f.read()
        with open(key_file + ".pub", "r", encoding="utf-8") as f:
            pub = f.read()
        signers.append(PythonRSASigner(pub, priv))

        if key_file != stock_key and has_stock:
            try:
                with open(stock_key, "r", encoding="utf-8") as f:
                    s_priv = f.read()
                with open(stock_pub, "r", encoding="utf-8") as f:
                    s_pub = f.read()
                signers.append(PythonRSASigner(s_pub, s_priv))
            except Exception:
                pass

        return signers

    def connect(self) -> None:
        try:
            from adb_shell.adb_device import AdbDeviceTcp
            from adb_shell.exceptions import (
                AdbTimeoutError,
                InvalidCommandError,
                TcpTimeoutException,
            )
        except ImportError as exc:
            raise ConnectionError_(
                "adb_shell is required for connecting to the TV.",
                hint="Run `pip install adb-shell`.",
            ) from exc

        endpoint = f"{self.host}:{self.port}"
        try:
            signers = self._get_signers()
            dev = AdbDeviceTcp(
                self.host,
                self.port,
                default_transport_timeout_s=self.connect_timeout_s,
            )
            dev.connect(
                rsa_keys=signers,
                transport_timeout_s=self.connect_timeout_s,
                auth_timeout_s=self.auth_timeout_s,
            )
            self._device = dev
            self._connected = True
        except ConnectionRefusedError as exc:
            raise ConnectionError_(
                f"{endpoint} refused the connection: ADB debugging is off or on another port.",
                hint="Enable USB/Network debugging in TV Developer Options, or check the port.",
            ) from exc
        except (TcpTimeoutException, AdbTimeoutError) as exc:
            raise ConnectionError_(
                f"Connection to {endpoint} timed out during handshake.",
                hint="Check if the TV is prompting 'Allow USB debugging?' on screen and accept it.",
            ) from exc
        except Exception as exc:
            err_msg = str(exc)
            if "STLS" in err_msg:
                raise ConnectionError_(
                    f"{endpoint} is a Wireless debugging port requiring TLS.",
                    hint="Pair the TV first or connect via standard ADB tcpip: `adb tcpip 5555`.",
                ) from exc
            if isinstance(exc, OSError) and exc.errno == errno.EHOSTUNREACH:
                hint = "Is the TV on and on the same Wi-Fi?"
                if sys.platform == "darwin":
                    hint += " On macOS, ensure your terminal has 'Local Network' privacy permission."
                raise ConnectionError_(f"Could not reach {endpoint}: Host is unreachable.", hint=hint) from exc
            raise ConnectionError_(f"Failed to connect to {endpoint}: {exc}") from exc

    def shell(self, command: str, timeout_s: float = DEFAULT_SHELL_TIMEOUT_S) -> str:
        if not self._connected or self._device is None:
            raise ConnectionError_("Not connected to TV. Call connect() first.")
        try:
            out = self._device.shell(command, read_timeout_s=timeout_s)  # type: ignore
            return out or ""
        except Exception as exc:
            raise ConnectionError_(
                f"Connection dropped or failed while executing shell command: {exc}",
                hint="Check TV network connection and verify it did not sleep or reboot.",
            ) from exc

    def push_file(
        self,
        local: str,
        remote: str,
        timeout_s: float = DEFAULT_PUSH_TIMEOUT_S,
    ) -> None:
        if not self._connected or self._device is None:
            raise ConnectionError_("Not connected to TV. Call connect() first.")
        if not is_safe_remote_path(remote):
            raise InstallError(f"Refusing unsafe remote path: {remote!r}")
        if not os.path.isfile(local):
            raise InstallError(f"Local file not found: {local}")

        try:
            with open(local, "rb") as f:
                data = f.read()
        except OSError as exc:
            raise InstallError(f"Cannot read local file {local}: {exc}") from exc

        local_md5 = hashlib.md5(data).hexdigest()
        b64_part = f"{remote}.b64.part"
        part_file = f"{remote}.part"

        q_remote = quote_remote(remote)
        q_b64 = quote_remote(b64_part)
        q_part = quote_remote(part_file)

        # Budget calculation
        command_limit = SHELL_COMMAND_LIMIT
        chunk = min(B64_CHUNK_SIZE, (command_limit - 100 - len(b64_part)) * 3 // 4)
        chunk -= chunk % 3
        if chunk < 256:
            raise InstallError(f"Remote path {remote!r} too long for base64 transfer buffer.")

        verify_cmd = f"base64 -d < {q_b64} > {q_part} && md5sum {q_part}; rm -f {q_b64}"

        try:
            # Clean staging
            self.shell(f"rm -f {q_b64} {q_part} && : > {q_b64}", timeout_s=60.0)
            n_chunks = (len(data) + chunk - 1) // chunk
            for i in range(n_chunks):
                piece = base64.b64encode(data[i * chunk : (i + 1) * chunk]).decode("ascii")
                res = self.shell(f"echo '{piece}' >> {q_b64} && echo ok{i}", timeout_s=60.0)
                if f"ok{i}" not in res:
                    self.shell(f"rm -f {q_b64} {q_part}", timeout_s=30.0)
                    raise InstallError(f"Chunk {i + 1}/{n_chunks} failed to transfer to TV.")

            out = self.shell(verify_cmd, timeout_s=120.0)
            remote_md5 = out.split()[0] if out.strip() else ""
            if remote_md5 != local_md5:
                self.shell(f"rm -f {q_part}", timeout_s=30.0)
                raise InstallError(
                    f"Checksum mismatch: local MD5 ({local_md5}) != remote MD5 ({remote_md5}).",
                    hint="The file transfer was corrupted or interrupted. Try again.",
                )

            # Move or fallback to copy
            mv_res = self.shell(f"mv -f {q_part} {q_remote} && echo moved", timeout_s=60.0)
            if "moved" not in mv_res:
                cp_res = self.shell(f"cp -f {q_part} {q_remote} && md5sum {q_remote}", timeout_s=120.0)
                cp_md5 = cp_res.split()[0] if cp_res.strip() else ""
                self.shell(f"rm -f {q_part}", timeout_s=30.0)
                if cp_md5 != local_md5:
                    raise InstallError(f"Failed to move or copy verified file to {remote}.")
        finally:
            try:
                self.shell(f"rm -f {q_b64} {q_part}", timeout_s=30.0)
            except Exception:
                pass

    def close(self) -> None:
        if self._device is not None:
            try:
                self._device.close()  # type: ignore
            except Exception:
                pass
            self._device = None
            self._connected = False
