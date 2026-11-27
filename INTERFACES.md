# CleanDeploy Interfaces & Protocol Contracts

This document specifies the internal module interfaces and data structures implemented across CleanDeploy.

## 1. ADB Transport (`cleandeploy.adb.transport`)

```python
@runtime_checkable
class AdbTransport(Protocol):
    def connect(self) -> None:
        """Connect and authenticate with the TV."""
        ...

    def shell(self, command: str, timeout_s: float = 120.0) -> str:
        """Execute a single shell command on the TV and return the output."""
        ...

    def push_file(self, local: str, remote: str, timeout_s: float = 300.0) -> None:
        """Push a local file to the TV and verify its MD5 checksum."""
        ...

    def close(self) -> None:
        """Close the underlying connection."""
        ...
```

Implementation: `AdbShellTransport` (pure Python via `adb_shell`).
Test mock: `tests.fakes.FakeTransport`.

---

## 2. Device Probing & Compatibility (`cleandeploy.device`)

### `DeviceInfo`
```python
@dataclass(frozen=True)
class DeviceInfo:
    model: str
    device: str
    manufacturer: str
    android_release: str
    sdk: int
    build_id: str
    home_package: str | None
    home_claimants: tuple[str, ...]
    stock_launcher: str | None
    launcher_installed: bool
    adb_secure: str | None
```

### `Verdict` & `evaluate`
```python
@dataclass(frozen=True)
class Verdict:
    ok: bool
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]

def evaluate(
    info: DeviceInfo,
    min_sdk: int = 26,
    stock_launcher_override: str | None = None,
) -> Verdict: ...
```

---

## 3. UI Presenter (`cleandeploy.ui`)

```python
@runtime_checkable
class Presenter(Protocol):
    def banner(self) -> None: ...
    def show_menu(self) -> str: ...
    def ask_tv_address(self, default: str | None = None) -> str: ...
    def ask_package_name(self, prompt_text: str) -> str: ...
    def step(self, index: int, total: int, title: str) -> None: ...
    def info(self, msg: str) -> None: ...
    def warn(self, msg: str) -> None: ...
    def error(self, msg: str, hint: str | None = None) -> None: ...
    def confirm(self, question: str, default: bool = False) -> bool: ...
    def show_device(self, info: DeviceInfo, verdict: Verdict) -> None: ...
    def show_apps(self, apps: list[AppInfo]) -> None: ...
    def show_plan(self, lines: list[str]) -> None: ...
    def show_report(self, report: VerificationReport) -> None: ...
    def show_completion(self, lines: list[str]) -> None: ...
```

Implementation: `TerminalPresenter` in `src/cleandeploy/ui.py`.

---

## 4. Verification (`cleandeploy.install.verify`)

```python
@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str

@dataclass(frozen=True)
class VerificationReport:
    checks: tuple[Check, ...]
    passed: bool

def verify_installation(
    transport: AdbTransport,
    stock_launcher_disabled: str | None = None,
    keep_stock: bool = False,
) -> VerificationReport: ...
```

---

## 5. Errors and Exit Codes (`cleandeploy.errors`)

- `EXIT_SUCCESS = 0`: Verified successful installation.
- `EXIT_FAILURE = 1`: General unexpected error.
- `EXIT_USAGE = 2`: Command line usage error.
- `EXIT_UNSUPPORTED = 3`: Device unsupported (SDK too low, non-Android OS, active setup wizard).
- `EXIT_CONNECTION = 4`: Connection failure (timeout, refused, unreachable).
- `EXIT_TOOLCHAIN = 5`: Build or toolchain failure (missing JDK/SDK when building).
- `EXIT_INSTALL = 6`: Installation command failure (rollback attempted).
- `EXIT_VERIFICATION = 7`: Post-install verification failed.
- `EXIT_INTERRUPTED = 130`: User aborted or interrupted.
