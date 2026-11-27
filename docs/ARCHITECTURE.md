# CleanDeploy Architecture

Companions: `docs/RESEARCH.md` (upstream reference details), `INTERFACES.md` (module contracts), and `docs/DEVICE_TEST.md` (hardware test checklist).
Status: implemented and verified against simulations and reference audit tests; physical TV hardware testing pending.

## 1. Purpose and non-goals

Purpose: a terminal-only Python 3 CLI that installs the CleanYourTV launcher (`com.gathin.tvhome`, upstream
`Gathin23/cleanyourtv`) on a compatible Android TV / Google TV, then verifies the result **on the TV itself**.

Non-goals: GUI, AI/API calls, token-dependent operations, marketplace, community launchers,
theme management, any launcher other than CleanYourTV, replacing upstream's launcher build.

## 2. Principles

1. **Reuse upstream, never invent.** The APK is built by upstream's own Gradle project from the pinned commit
   (`7b7666ad05a3a62ba25768c51fbf06e9c4e67da5`) or supplied via `--apk` / verified bundled APK.
2. **The reference file is the authority.** `docs/reference/upstream-build-and-install.sh.7b7666a.txt` is a saved copy of
   upstream's install script. `install/procedure.py` holds the device commands; `tests/test_reference_audit.py` extracts the
   expected commands **from the reference text** and checks both the strings and the order the engine sends them.
3. **Preserve the stock launcher by default** (owner decision). Disabling it is opt-in (`--disable-stock`), confirmed, and
   always paired with a recovery mechanism.
4. **Never report what was not observed.** Success text is derived from what the TV answered. A check that gets no answer fails.
5. **Fail closed, recover loudly.** Anything that goes wrong after the stock launcher is disabled triggers recovery before the
   error is shown, and the final message states the TV's actual state.
6. Safe ordering on every OS: start the new launcher, then disable stock, then set Home, then verify (upstream's PowerShell
   script differs; we follow the shell script).

## 3. User flow (state machine, `cli.run`)

```
PREFLIGHT -> CONNECT -> PROBE -> VALIDATE -> PLAN/CONFIRM -> OBTAIN_APK -> INSTALL -> VERIFY -> REPORT
```

| State | What it does | Fails with (exit code) |
|---|---|---|
| (args) | Contradictory options are rejected before anything runs | UsageError (2) |
| PREFLIGHT | Python, `adb_shell`, and (unless `--apk`) git, a verified JDK 17 **with jlink**, Android SDK directory | ToolchainError (5) |
| CONNECT | ADB over TCP via `adb_shell`; the user is told to accept "Allow USB debugging?"; 120 s auth timeout | ConnectionError_ (4) |
| PROBE | Model/maker/device, Android release + SDK, Home owner and claimants, stock launcher, our package present, `ro.adb.secure` | ConnectionError_ (4) |
| VALIDATE | `compat.evaluate(info, min_sdk, stock_launcher_override, disable_stock)`: pure function, section 6 | UnsupportedDeviceError (3) |
| PLAN/CONFIRM | Lists the real steps. Default: "stock launcher LEFT ENABLED", one "Proceed?" prompt. With `--disable-stock`: a risk warning with the exact `--restore-stock` command and a separate "Disable the stock launcher?" prompt (skipped under `-y`: the flag is the consent) | UserAbort |
| OBTAIN_APK | `--apk`: use it (minSdk/content not checkable). Else clone the pinned commit, **compare the real `minSdk` with the TV's API before anything is pushed**, build with Gradle | ToolchainError / BuildError (5) |
| INSTALL | `install_launcher(...)` returns an `InstallOutcome`; protected region with recovery, section 8 | InstallError (6) |
| VERIFY | `verify_installation(...)`, section 7. If Home verification fails while a stock launcher is disabled, the CLI restores it | VerificationError (7) |
| REPORT | Completion text from `report.home_is_cleanyourtv` and `outcome`; undo command; ADB-closing advice | - |

Exit codes: 0 verified success; 1 other failure; 2 usage; 3 unsupported device; 4 connection; 5 toolchain/build;
6 install failed (state described, recovery attempted); 7 installed but verification failed; 130 interrupted.
Standalone modes: `--check-adb-closed` (0 only if the connection was actively refused) and `--restore-stock PKG`.

## 4. Repository layout

```
CleanDeploy/
  pyproject.toml                     packaging; deps pinned to upstream's (adb-shell==0.4.4, rsa==4.9.1, cryptography>=46.0.7)
  README.md  INTERFACES.md  CONTRIBUTING.md  CHANGELOG.md
  docs/RESEARCH.md  ARCHITECTURE.md  DEVICE_TEST.md
  docs/reference/upstream-build-and-install.sh.7b7666a.txt     pinned upstream script (authority)
  scripts/mutation_check.py          re-introduces known defects into a temp copy; every one must fail the suite
  src/cleandeploy/
    cli.py                           argument validation, interactive menu, state machine, port probe
    errors.py  config.py             exceptions/exit codes; constants (pinned commit, packages, known stock launchers)
    ui.py  logs.py  discovery.py     terminal UI, logging (redaction), host validation + LAN scan
    adb/transport.py                 AdbTransport Protocol + AdbShellTransport (adb_shell; md5-verified chunked push)
    adb/session.py                   connection context manager
    device/apps.py                   installed app listing and safe package enable/disable helpers
    device/probe.py                  DeviceInfo + probe()
    device/compat.py                 evaluate() -> Verdict (mode-aware)
    build/toolchain.py               preflight; JDK rule = `java -version` says 17 AND bin/jlink exists
    build/source.py  build/builder.py  pinned clone + Gradle build + APK validation
    install/procedure.py             device command constants/generators + package-name validation
    install/engine.py                install_launcher() -> InstallOutcome; protected region; rollback
    install/recovery.py              restore_stock(), recovery script builder/writer
    install/verify.py                verify_installation() -> VerificationReport
  tests/
    fakes.py                         FakeTransport (strict mode, failure injection)
    sim_tv.py                        stateful TV simulator (models launcher/Home state; raises on unknown commands)
    conftest.py                      isolates HOME so tests never touch ~/.cleandeploy
    test_reference_audit.py          commands + order vs the reference file
    test_engine_safety.py test_recovery.py test_verify_strict.py test_cli.py test_compat.py test_toolchain.py ...
```

## 5. Interfaces (changed contracts in bold)

```python
# install/engine.py
def install_launcher(transport, apk_path, device_info, stock_launcher=None, keep_stock=False,
                     input_key_service=False, home_key_service=False, restore_key_services=False,
                     progress_cb=None, host="tv", port=5555) -> InstallOutcome   # was None
@dataclass(frozen=True)
class InstallOutcome:        # everything read from the TV, nothing defaulted
    home_state: str          # "ours" | "chooser_handover" | "stock_kept"
    home_component: str      # the TV's own answer, non-empty on success
    set_home_ok: bool; stock_disabled: str | None
    secure_marker: str; secure_ack: bool; recovery_script: Path | None

# install/recovery.py
def restore_stock(transport, stock_package, notify=None) -> RestoreResult   # never raises; ok only if Home starts with "<pkg>/"
def build_recovery_script(host, port, stock_package) -> str                 # validated, quoted, real port
def write_recovery_script(host, stock_package, original_home=None, port=5555) -> Path   # ValueError if nothing to recover

# install/verify.py
def verify_installation(transport, stock_launcher_disabled=None, keep_stock=False, *,
                        stock_launcher_kept=None, set_home_ok=None, secure_ack=None, secure_marker="") -> VerificationReport
@dataclass(frozen=True)
class VerificationReport:    # checks, passed  + home_component, home_is_cleanyourtv

# device/compat.py
def evaluate(info, min_sdk=26, stock_launcher_override=None, disable_stock=False) -> Verdict   # disable_stock is new

# install/procedure.py: require_package_name(pkg), make_enable_stock_command, make_restore_home_command, CMD_QUERY_HOME_CLAIMANTS
```
Unchanged: `AdbTransport` (`connect`, `shell`, `push_file`, `close`), `DeviceInfo`, `Verdict`, `Check`, and the `Presenter` protocol
(`ui.py` is the only module that prints or reads input).

## 6. Compatibility evaluation (`compat.evaluate`)

Blockers (always): `sdk < min_sdk`; Amazon Fire TV (maker Amazon or model prefix `AFT`); non-Android platforms (when no SDK is reported).
Blockers only when **disabling** a stock launcher (`disable_stock=True`):
- the Google TV setup wizard owns or claims Home (in keep mode this is only a warning);
- Home is not a recognised stock launcher and no package was named; Android's chooser with zero or several known stock claimants;
- the named package is not a valid package name, is our package or the wizard, or does not claim Home on this TV.
Warnings: CVTE board; `ro.adb.secure` 0/unset; launcher already installed (this run reinstalls it with `pm install -r`).
Compatibility comes from the device's own properties, never from the brand. No device has been tested yet.

## 7. Verification

Independent of the engine; every check reads fresh state; a check with no answer fails.
1. Package installed (`pm path` returns `package:`).
2. Home resolution. After a disable: Home must be ours, or Android's chooser with set-home `Success` **and** our package a HOME candidate.
   In keep mode any non-empty owner is accepted but reported; an empty answer fails. `home_is_cleanyourtv` carries the truth to the CLI.
3. Launcher is the resumed activity (parsed from `ResumedActivity` lines; unreadable output fails, with a note that the TV may be asleep).
4. Stock launcher state matches intent (disabled when we disabled it, still enabled when kept).
5. Staging file removed.
6. `WRITE_SECURE_SETTINGS` marker confirmed as a line of its own (present when the engine reports it).
The suite is mutation-checked against passing-anyway variants of 2 and 3.

## 8. Rollback and recovery

- **Protected region** in `install_launcher`: from the `pm disable-user` onward, any exception (including `KeyboardInterrupt` and a dropped
  connection) triggers `restore_stock` before it is re-raised. The "disable issued" flag is set **before** the command is sent, because a
  drop mid-command leaves the state unknown. The final message says whether the stock launcher owns Home again; if not, it prints
  `cleandeploy HOST --port PORT --restore-stock PKG` and the script path.
- `restore_stock`: `pm enable`, `set-home-activity` with the component resolved on the TV, read Home back, success only if it starts with `<stock>/`.
  One reconnect attempt per command. Same rule as upstream's `rollback_home`.
- **Recovery script**: written before the disable, only when a launcher will be disabled, from the validated package; no guessed fallback.
  Needs the `adb` binary. `--restore-stock` needs only Python.
- Post-install helpers and the `WRITE_SECURE_SETTINGS` step run **outside** the protected region on purpose: the launcher is already Home,
  and undoing the handover because a helper failed would make things worse.
- Status: tested on a simulated TV only. No physical hardware test recorded yet; see `docs/DEVICE_TEST.md`.

## 9. Dependencies

Runtime: `adb-shell==0.4.4`, `rsa==4.9.1`, `cryptography>=46.0.7` (upstream's pins). Standard library otherwise. Dev: pytest.
Git, JDK 17 with jlink and the Android SDK are external tools checked in PREFLIGHT, never vendored. Pairing-code wireless debugging is
unsupported by `adb_shell`; the README gives upstream's manual steps.

## 10. Security and safety

Talk only to the user-specified host. Never log private keys (redaction filter). Reuse `~/.android/adbkey` if present, else
`~/.cleandeploy/adbkey` (0600). Nothing is interpolated into a TV shell command unless it passes `require_package_name`; hosts in generated
scripts match a strict pattern and are shell-quoted; `subprocess` is always called with argument lists. The recovery script is mode 0700.
`--check-adb-closed` returns "closed" only for an actively refused connection.

## 11. Testing strategy

1. **Reference audit** (`test_reference_audit.py`): commands extracted from the saved upstream script compared with ours; engine order compared
   with the order in the script for three scenarios.
2. **Stateful simulation** (`sim_tv.py`): outcomes (which launcher is enabled, who owns Home) are asserted, not canned strings; unknown commands raise.
3. **Strict fakes** (`FakeTransport.strict`) and **failure injection** (`fail_on`) for drops and Ctrl+C after the disable.
4. **Mutation check** (`scripts/mutation_check.py`): 16 re-introduced defects must each turn the suite red.
5. **Hardware** (`docs/DEVICE_TEST.md`): the only evidence of real behaviour. None recorded. Until it is, README and every status line say
   "not yet verified on hardware".
Run: `python3 -m pytest -q` and `python3 scripts/mutation_check.py`.
