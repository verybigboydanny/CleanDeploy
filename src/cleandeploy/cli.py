"""Command line interface and state machine runner for CleanDeploy."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import socket
import sys

from cleandeploy.config import PROVIDED_APK_NAME, PROVIDED_APK_SHA256
from cleandeploy.errors import BuildError
from cleandeploy.adb.session import AdbSession
from cleandeploy.adb.transport import AdbShellTransport, AdbTransport
from cleandeploy.build.builder import build_launcher_apk, validate_apk_path
from cleandeploy.build.source import fetch_upstream_source
from cleandeploy.build.toolchain import check_preflight, check_toolchain_for_build
from cleandeploy.config import (
    CLEANDEPLOY_DIR,
    DEFAULT_ADB_PORT,
    MIN_SDK_FALLBACK,
    TARGET_PACKAGE,
)
from cleandeploy.device.apps import disable_app, enable_app, list_apps
from cleandeploy.device.compat import evaluate
from cleandeploy.device.probe import probe
from cleandeploy.discovery import find_adb_hosts, validate_host
from cleandeploy.errors import (
    CleanDeployError,
    EXIT_FAILURE,
    EXIT_INTERRUPTED,
    EXIT_SUCCESS,
    EXIT_USAGE,
    UnsupportedDeviceError,
    UsageError,
    UserAbort,
    VerificationError,
)
from cleandeploy.install.engine import install_launcher
from cleandeploy.install.procedure import require_package_name
from cleandeploy.install.recovery import (
    auto_detect_stock_launcher,
    restore_stock,
    uninstall_cleanyourtv,
)
from cleandeploy.install.verify import verify_installation
from cleandeploy.logs import setup_logging
from cleandeploy.ui import Presenter, TerminalPresenter


def build_parser() -> argparse.ArgumentParser:
    """Create command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="cleandeploy",
        description="CleanDeploy: installer for the CleanYourTV launcher on Android TV / Google TV. "
        "By default your stock launcher is left enabled.",
    )
    parser.add_argument(
        "host",
        nargs="?",
        metavar="TV_HOST",
        help="IP address or hostname of the TV (e.g. 192.168.1.50 or 192.168.1.50:5555)",
    )
    parser.add_argument(
        "--apk",
        metavar="PATH",
        help="Path to a pre-built CleanYourTV APK (skips JDK and Android SDK requirements)",
    )
    parser.add_argument(
        "--disable-stock",
        action="store_true",
        help="Also disable the stock launcher (pm disable-user). Off by default. Asks for confirmation; "
        "recovery script and --restore-stock are provided.",
    )
    parser.add_argument(
        "--stock-launcher",
        metavar="PKG",
        help="With --disable-stock: exact package to disable (must claim Home on the TV). "
        "Without --disable-stock only 'none' is accepted.",
    )
    parser.add_argument(
        "--keep-stock",
        action="store_true",
        help="Leave the stock launcher enabled. This is already the default; the flag is kept for clarity.",
    )
    parser.add_argument(
        "--restore-stock",
        metavar="PKG",
        help="Recovery: re-enable PKG on the TV, make it Home again and verify. Use after an interrupted install.",
    )
    parser.add_argument(
        "--recover",
        nargs="?",
        const="auto",
        metavar="PKG",
        help="Recovery: re-enable PKG (or auto-detect if omitted) on the TV, make it Home again and verify.",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Uninstall CleanYourTV from TV and restore the stock launcher.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Query TV properties, active launcher, and compatibility without modifying anything.",
    )
    parser.add_argument(
        "--list-apps",
        action="store_true",
        help="List installed apps on the TV (third-party by default).",
    )
    parser.add_argument(
        "--all-apps",
        action="store_true",
        help="With --list-apps: include system/preinstalled apps.",
    )
    parser.add_argument(
        "--disabled-apps",
        action="store_true",
        help="With --list-apps: show only disabled apps.",
    )
    parser.add_argument(
        "--disable-app",
        metavar="PKG",
        help="Disable an app on the TV (pm disable-user --user 0 PKG).",
    )
    parser.add_argument(
        "--enable-app",
        metavar="PKG",
        help="Re-enable a disabled app on the TV (pm enable --user 0 PKG).",
    )
    parser.add_argument(
        "--input-key-service",
        action="store_true",
        help="Enable InputKeyService (handles remote TV/Input button on Google TV)",
    )
    parser.add_argument(
        "--home-key-service",
        action="store_true",
        help="Enable HomeKeyService (handles remote Home key on remotes sending KEYCODE_ALL_APPS)",
    )
    parser.add_argument(
        "--restore-key-services",
        action="store_true",
        help="Grant WRITE_SECURE_SETTINGS so key helpers can be restored after launcher restart",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Skip the final 'Proceed?' prompt. With --disable-stock the flag itself is your explicit consent.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable verbose debug logging")
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_ADB_PORT,
        help=f"Target ADB port (default: {DEFAULT_ADB_PORT})",
    )
    parser.add_argument(
        "--check-adb-closed",
        action="store_true",
        help="Check whether the TV's ADB port is closed (only a refused connection counts as closed)",
    )
    return parser


def probe_adb_port(host: str, port: int, timeout_s: float = 2.0) -> str:
    """Return 'open', 'closed' (connection actively refused) or 'unknown' (timeout, unreachable, other)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout_s)
    try:
        s.connect((host, port))
        return "open"
    except ConnectionRefusedError:
        return "closed"
    except Exception:
        return "unknown"
    finally:
        s.close()


def check_port_closed(host: str, port: int) -> bool:
    """True only if the TV actively refused the connection. A timeout is NOT proof of a closed port."""
    return probe_adb_port(host, port) == "closed"


def _validate_args(args: argparse.Namespace) -> None:
    """Reject contradictory options before anything touches the TV."""
    named = args.stock_launcher not in (None, "none")
    if args.disable_stock and args.keep_stock:
        raise UsageError("--disable-stock and --keep-stock contradict each other.")
    if args.disable_stock and args.stock_launcher == "none":
        raise UsageError("--disable-stock contradicts --stock-launcher none.")
    if named and not args.disable_stock and not getattr(args, "uninstall", False):
        raise UsageError(
            f"--stock-launcher {args.stock_launcher} only names which launcher to disable; "
            "add --disable-stock if you really want it disabled.",
            hint="Without --disable-stock your stock launcher is left alone.",
        )
    if named:
        try:
            require_package_name(args.stock_launcher)
        except ValueError as exc:
            raise UsageError(str(exc)) from exc
    if args.restore_stock:
        try:
            require_package_name(args.restore_stock)
        except ValueError as exc:
            raise UsageError(str(exc)) from exc
        if args.disable_stock or args.apk:
            raise UsageError("--restore-stock is a recovery command and cannot be combined with an install.")
    if getattr(args, "recover", None) and args.recover != "auto":
        try:
            require_package_name(args.recover)
        except ValueError as exc:
            raise UsageError(str(exc)) from exc
    if getattr(args, "recover", None) and (args.disable_stock or args.apk):
        raise UsageError("--recover is a recovery command and cannot be combined with an install.")
    if getattr(args, "uninstall", False) and (args.disable_stock or args.apk):
        raise UsageError("--uninstall cannot be combined with an install.")
    if getattr(args, "status", False) and (
        args.disable_stock or args.apk or getattr(args, "uninstall", False) or getattr(args, "recover", None)
    ):
        raise UsageError("--status only probes device state and cannot be combined with modification commands.")
    if (getattr(args, "all_apps", False) or getattr(args, "disabled_apps", False)) and not getattr(
        args, "list_apps", False
    ):
        raise UsageError("--all-apps and --disabled-apps require --list-apps.")
    if getattr(args, "disable_app", None):
        try:
            require_package_name(args.disable_app)
        except ValueError as exc:
            raise UsageError(str(exc)) from exc
        if args.disable_stock or args.apk or getattr(args, "uninstall", False) or getattr(args, "recover", None):
            raise UsageError("--disable-app cannot be combined with install, uninstall, or recover commands.")
    if getattr(args, "enable_app", None):
        try:
            require_package_name(args.enable_app)
        except ValueError as exc:
            raise UsageError(str(exc)) from exc
        if args.disable_stock or args.apk or getattr(args, "uninstall", False) or getattr(args, "recover", None):
            raise UsageError("--enable-app cannot be combined with install, uninstall, or recover commands.")
    if getattr(args, "disable_app", None) and getattr(args, "enable_app", None):
        raise UsageError("--disable-app and --enable-app contradict each other.")
    if getattr(args, "list_apps", False) and (
        args.disable_stock
        or args.apk
        or getattr(args, "uninstall", False)
        or getattr(args, "recover", None)
        or getattr(args, "disable_app", None)
        or getattr(args, "enable_app", None)
    ):
        raise UsageError("--list-apps cannot be combined with install or modification commands.")


def _split_host_port(target_host: str, default_port: int) -> tuple[str, int]:
    port = default_port
    host = target_host
    if ":" in target_host and not target_host.startswith("["):
        host, port_s = target_host.split(":", 1)
        if port_s.isdigit():
            port = int(port_s)
    return host, port


def _resolve_target_host(args: argparse.Namespace, presenter: Presenter) -> tuple[str, int]:
    target_host = args.host
    if not target_host:
        presenter.info("Scanning local network for Android TV devices with open ADB...")
        found_hosts = find_adb_hosts(timeout_s=0.3)
        default_choice = found_hosts[0] if found_hosts else None
        if found_hosts:
            presenter.info(f"Found active ADB device(s): {', '.join(found_hosts)}")
        target_host = presenter.ask_tv_address(default=default_choice)
    else:
        target_host = validate_host(target_host)
    return _split_host_port(target_host, args.port)


def _require_target_host(
    args: argparse.Namespace,
    presenter: Presenter,
    cmd_name: str,
) -> tuple[str, int] | None:
    if not args.host:
        if getattr(presenter, "non_interactive", False):
            presenter.error(f"Host is required for {cmd_name}.")
            return None
        return _resolve_target_host(args, presenter)
    return _split_host_port(validate_host(args.host), args.port)


def find_default_apk() -> Path | None:
    """Return the launcher APK provided with CleanDeploy, or None.

    Only the approved file name is considered (never "any .apk in the folder") and its SHA-256 must match
    the approved value. A different file is refused instead of being silently installed.
    """
    candidates = [
        Path.cwd() / PROVIDED_APK_NAME,
        Path(__file__).resolve().parent / PROVIDED_APK_NAME,
        Path(__file__).resolve().parents[2] / PROVIDED_APK_NAME,
    ]
    for c in candidates:
        if c.is_file():
            digest = hashlib.sha256(c.read_bytes()).hexdigest()
            if digest != PROVIDED_APK_SHA256:
                raise BuildError(
                    f"{c.name} does not match the approved launcher file "
                    f"(SHA-256 {digest[:12]}..., expected {PROVIDED_APK_SHA256[:12]}...).",
                    hint="Refusing to install an unapproved binary. Restore the original file, "
                    "or pass --apk PATH to install a different one knowingly.",
                )
            return c.resolve()
    return None


def run(
    args: argparse.Namespace,
    presenter: Presenter | None = None,
    transport_factory: type[AdbTransport] | None = None,
) -> int:
    """Execute the CleanDeploy state machine workflow."""
    if presenter is None:
        presenter = TerminalPresenter(non_interactive=args.yes)

    _validate_args(args)

    log_dir = Path.home() / CLEANDEPLOY_DIR / "logs"
    log_file = setup_logging(verbose=args.verbose, log_dir=log_dir)

    presenter.banner()

    is_interactive = not getattr(presenter, "non_interactive", False) and not getattr(args, "yes", False)
    no_actions = not any([
        args.host,
        args.apk,
        args.disable_stock,
        args.stock_launcher,
        args.restore_stock,
        getattr(args, "recover", None),
        getattr(args, "uninstall", False),
        getattr(args, "status", False),
        getattr(args, "list_apps", False),
        getattr(args, "disable_app", None),
        getattr(args, "enable_app", None),
        args.check_adb_closed,
    ])
    if no_actions:
        if not is_interactive:
            presenter.error(
                "Host or command is required in non-interactive mode.",
                hint="Run 'cleandeploy --help' or run interactively to see available actions.",
            )
            return EXIT_USAGE
        if hasattr(presenter, "show_menu"):
            choice = presenter.show_menu()
            if choice == "q":
                return EXIT_SUCCESS
            elif choice == "1":
                pass
            elif choice == "2":
                args.disable_stock = True
            elif choice == "3":
                args.uninstall = True
            elif choice == "4":
                args.recover = "auto"
            elif choice == "5":
                args.status = True
            elif choice == "6":
                args.check_adb_closed = True
            elif choice == "7":
                args.list_apps = True
            elif choice == "8":
                args.disable_app = presenter.ask_package_name("Enter package name to disable")
            elif choice == "9":
                args.enable_app = presenter.ask_package_name("Enter package name to enable")

    # Standalone port check
    if args.check_adb_closed:
        res = _require_target_host(args, presenter, "--check-adb-closed")
        if not res:
            return EXIT_USAGE
        host, port = res
        state = probe_adb_port(host, port)
        if state == "closed":
            presenter.info(f"Port {port} on {host} actively refused the connection: ADB is closed.")
            return EXIT_SUCCESS
        if state == "open":
            presenter.warn(f"Port {port} on {host} is OPEN. Turn off USB/network debugging in the TV settings.")
        else:
            presenter.warn(
                f"Port {port} on {host} did not answer (timeout or unreachable). That does NOT prove ADB is off: "
                "the TV may be asleep, or a firewall may be dropping packets."
            )
        return EXIT_FAILURE

    # Status check
    if getattr(args, "status", False):
        res = _require_target_host(args, presenter, "--status")
        if not res:
            return EXIT_USAGE
        host, port = res
        factory = transport_factory if transport_factory is not None else AdbShellTransport
        with AdbSession(factory(host=host, port=port)) as session:
            device_info = probe(session.transport)
            verdict = evaluate(device_info, min_sdk=MIN_SDK_FALLBACK)
            presenter.show_device(device_info, verdict)
            if verdict.ok:
                presenter.info("TV is compatible with CleanYourTV.")
                return EXIT_SUCCESS
            presenter.warn("TV has compatibility warnings or blockers.")
            return EXIT_FAILURE

    # Recovery command: needs host (or prompts)
    recover_target = getattr(args, "recover", None) or args.restore_stock
    if recover_target:
        cmd_flag = "--recover" if getattr(args, "recover", None) else "--restore-stock"
        res = _require_target_host(args, presenter, cmd_flag)
        if not res:
            return EXIT_USAGE
        host, port = res
        factory = transport_factory if transport_factory is not None else AdbShellTransport
        with AdbSession(factory(host=host, port=port)) as session:
            pkg_to_restore = recover_target
            if pkg_to_restore == "auto":
                presenter.info("Auto-detecting stock launcher on TV...")
                detected = auto_detect_stock_launcher(session.transport)
                if not detected:
                    presenter.error(
                        "Could not auto-detect a stock launcher on this TV.",
                        hint="Specify package explicitly: cleandeploy HOST --recover <package_name>",
                    )
                    return EXIT_FAILURE
                pkg_to_restore = detected
                presenter.info(f"Detected stock launcher: {pkg_to_restore}")

            result = restore_stock(session.transport, pkg_to_restore, presenter.info)
        if result.ok:
            presenter.info(result.detail)
            return EXIT_SUCCESS
        presenter.error(result.detail, hint="Check the TV is on and debugging is enabled, then run this command again.")
        return EXIT_FAILURE

    # Uninstall command
    if getattr(args, "uninstall", False):
        res = _require_target_host(args, presenter, "--uninstall")
        if not res:
            return EXIT_USAGE
        host, port = res
        factory = transport_factory if transport_factory is not None else AdbShellTransport
        with AdbSession(factory(host=host, port=port)) as session:
            result = uninstall_cleanyourtv(
                session.transport,
                stock_package=args.stock_launcher,
                notify=presenter.info,
            )
        if result.ok:
            presenter.info(result.detail)
            return EXIT_SUCCESS
        presenter.error(result.detail, hint="Check device connection and permissions, then retry.")
        return EXIT_FAILURE

    # List apps command
    if getattr(args, "list_apps", False):
        res = _require_target_host(args, presenter, "--list-apps")
        if not res:
            return EXIT_USAGE
        host, port = res
        factory = transport_factory if transport_factory is not None else AdbShellTransport
        with AdbSession(factory(host=host, port=port)) as session:
            apps = list_apps(
                session.transport,
                include_system=bool(getattr(args, "all_apps", False)),
                only_disabled=bool(getattr(args, "disabled_apps", False)),
            )
        presenter.show_apps(apps)
        return EXIT_SUCCESS

    # Disable app command
    if getattr(args, "disable_app", None):
        res = _require_target_host(args, presenter, "--disable-app")
        if not res:
            return EXIT_USAGE
        host, port = res
        pkg = args.disable_app
        if not args.yes and not presenter.confirm(f"Disable {pkg} on {host}?", default=False):
            raise UserAbort(f"Cancelled: {pkg} was not disabled.")
        factory = transport_factory if transport_factory is not None else AdbShellTransport
        with AdbSession(factory(host=host, port=port)) as session:
            ok, detail = disable_app(session.transport, pkg)
        if ok:
            presenter.info(detail)
            presenter.info(f"To re-enable later: cleandeploy {host} --port {port} --enable-app {pkg}")
            return EXIT_SUCCESS
        presenter.error(detail)
        return EXIT_FAILURE

    # Enable app command
    if getattr(args, "enable_app", None):
        res = _require_target_host(args, presenter, "--enable-app")
        if not res:
            return EXIT_USAGE
        host, port = res
        pkg = args.enable_app
        factory = transport_factory if transport_factory is not None else AdbShellTransport
        with AdbSession(factory(host=host, port=port)) as session:
            ok, detail = enable_app(session.transport, pkg)
        if ok:
            presenter.info(detail)
            return EXIT_SUCCESS
        presenter.error(detail)
        return EXIT_FAILURE

    total_steps = 8

    provided_apk = validate_apk_path(args.apk) if args.apk else find_default_apk()

    # --- STEP 1: PREFLIGHT ---
    presenter.step(1, total_steps, "PREFLIGHT: Verifying local environment")
    check_preflight(require_build_tools=provided_apk is None)
    presenter.info(f"Log file: {log_file}")
    if args.apk:
        apk_path = validate_apk_path(args.apk)
        presenter.info(f"Using pre-built APK: {apk_path}")
        presenter.warn(
            f"--apk: CleanDeploy cannot check this APK's minSdk or contents; assuming minSdk {MIN_SDK_FALLBACK}. "
            "Only use an APK you built yourself from the official source."
        )
    elif provided_apk:
        presenter.info(f"Using provided launcher APK: {provided_apk} (SHA-256 {PROVIDED_APK_SHA256[:16]}...)")
        presenter.warn(
            "This APK was built by the CleanDeploy owner and is supplied with it. CleanDeploy cannot show which upstream "
            "source it was built from; only its SHA-256 is checked against the approved value."
        )
    else:
        presenter.info("Local toolchains (Git, JDK 17, Android SDK) verified for source build.")

    # --- RESOLVE TV HOST ---
    clean_host, target_port = _resolve_target_host(args, presenter)

    # --- STEP 2: CONNECT ---
    presenter.step(2, total_steps, f"CONNECT: Establishing ADB connection to {clean_host}:{target_port}")
    presenter.info("If the TV prompts 'Allow USB debugging?', select 'Always allow' and 'Allow'.")
    transport = (
        transport_factory(host=clean_host, port=target_port)
        if transport_factory is not None
        else AdbShellTransport(host=clean_host, port=target_port)
    )

    with AdbSession(transport) as session:
        # --- STEP 3: PROBE ---
        presenter.step(3, total_steps, "PROBE: Querying TV device properties and launcher state")
        device_info = probe(session.transport)

        # --- STEP 4: VALIDATE ---
        presenter.step(4, total_steps, "VALIDATE: Evaluating compatibility")
        disable_mode = bool(args.disable_stock)
        verdict = evaluate(
            device_info,
            min_sdk=MIN_SDK_FALLBACK,
            stock_launcher_override=args.stock_launcher if disable_mode else None,
            disable_stock=disable_mode,
        )
        presenter.show_device(device_info, verdict)
        if not verdict.ok:
            for blocker in verdict.blockers:
                presenter.error(blocker)
            raise UnsupportedDeviceError(
                "Device failed compatibility checks.",
                hint="See the messages above. Nothing was changed on the TV.",
            )

        stock_to_disable: str | None = None
        if disable_mode:
            named = args.stock_launcher if args.stock_launcher not in (None, "none") else None
            stock_to_disable = named or device_info.stock_launcher
            if stock_to_disable is None:
                raise UnsupportedDeviceError(
                    "--disable-stock was given but no stock launcher could be identified on this TV.",
                    hint="Name it with --stock-launcher <package>, or omit --disable-stock to keep it. Nothing was changed.",
                )

        # --- STEP 5: PLAN / CONFIRM ---
        presenter.step(5, total_steps, "PLAN: Review planned actions")
        plan_lines = [
            f"1. Push the APK to the TV and install {TARGET_PACKAGE} (pm install -r)",
            "2. Start CleanYourTV and check that it launches, before anything else changes",
            "3. Grant the location permission and compile the speed profile",
            (
                f"4. DISABLE the stock launcher {stock_to_disable} (reversible)"
                if stock_to_disable
                else "4. Stock launcher: LEFT ENABLED (nothing is disabled)"
            ),
            "5. Ask Android to make CleanYourTV the default Home, then check where Home really points",
        ]
        if args.input_key_service:
            plan_lines.append("6. Enable the InputKeyService accessibility helper")
        if args.home_key_service:
            plan_lines.append("7. Enable the HomeKeyService accessibility helper")
        presenter.show_plan(plan_lines)

        if stock_to_disable:
            presenter.warn(
                f"{stock_to_disable} will be disabled. If anything fails afterwards CleanDeploy tries to re-enable it "
                f"automatically. Manual undo: cleandeploy {clean_host} --port {target_port} --restore-stock {stock_to_disable}"
            )
            if not args.yes and not presenter.confirm(
                f"Disable the stock launcher {stock_to_disable}?", default=False
            ):
                raise UserAbort("Cancelled: the stock launcher was not disabled and nothing was changed.")
        if not presenter.confirm("Proceed with installation on TV?", default=True):
            raise UserAbort("Installation cancelled by user.")

        # --- STEP 6: OBTAIN APK ---
        presenter.step(6, total_steps, "OBTAIN APK: Preparing CleanYourTV binary")
        if provided_apk:
            apk_to_install = validate_apk_path(provided_apk)
            if not args.apk:
                presenter.info(f"Using provided launcher APK: {apk_to_install.name}")
        else:
            presenter.info("Fetching pinned upstream repository...")
            repo_dir, detected_min_sdk = fetch_upstream_source()
            if device_info.sdk < detected_min_sdk:
                raise UnsupportedDeviceError(
                    f"This TV runs API {device_info.sdk}; the pinned launcher needs minSdk {detected_min_sdk}.",
                    hint="Nothing was built, pushed or disabled.",
                )
            java_h, android_h = check_toolchain_for_build()
            presenter.info("Building CleanYourTV APK using Gradle (this can take a few minutes)...")
            apk_to_install = build_launcher_apk(repo_dir, java_h, android_h)

        # --- STEP 7: INSTALL ---
        presenter.step(7, total_steps, "INSTALL: Deploying CleanYourTV to TV")
        outcome = install_launcher(
            transport=session.transport,
            apk_path=apk_to_install,
            device_info=device_info,
            stock_launcher=stock_to_disable,
            keep_stock=stock_to_disable is None,
            input_key_service=args.input_key_service,
            home_key_service=args.home_key_service,
            restore_key_services=args.restore_key_services,
            progress_cb=presenter.info,
            host=clean_host,
            port=target_port,
        )

        # --- STEP 8: VERIFY & REPORT ---
        presenter.step(8, total_steps, "VERIFY: Running independent post-install checks")
        report = verify_installation(
            session.transport,
            stock_launcher_disabled=outcome.stock_disabled,
            keep_stock=outcome.stock_disabled is None,
            stock_launcher_kept=device_info.stock_launcher if outcome.stock_disabled is None else None,
            set_home_ok=outcome.set_home_ok,
            secure_ack=outcome.secure_ack,
            secure_marker=outcome.secure_marker,
        )
        presenter.show_report(report)

        if not report.passed:
            home_check = next((c for c in report.checks if c.name == "Home resolution"), None)
            recovered_note = ""
            if outcome.stock_disabled and home_check is not None and not home_check.passed:
                result = restore_stock(session.transport, outcome.stock_disabled, presenter.info)
                recovered_note = f" {result.detail}"
            failed = "; ".join(f"{c.name}: {c.detail}" for c in report.checks if not c.passed)
            raise VerificationError(
                f"Post-installation verification failed. {failed}{recovered_note}",
                hint=(
                    "The launcher may be installed but could not be fully confirmed. Look at the TV. "
                    + (f"To restore your stock launcher: cleandeploy {clean_host} --port {target_port} "
                       f"--restore-stock {outcome.stock_disabled}" if outcome.stock_disabled else "")
                ).strip(),
            )

        # Completion guidance: derived from what the TV reported, never assumed
        if report.home_is_cleanyourtv:
            completion_lines = [
                "CleanYourTV is installed and the TV reports it as the default Home.",
                "Press the HOME button on your remote to see it.",
            ]
        else:
            completion_lines = [
                "CleanYourTV is installed and verified, but it is NOT the default Home: "
                f"the TV reports Home as {report.home_component}.",
                "Your stock launcher was kept as requested. Open CleanYourTV from the app list, or choose it "
                "as the Home app in the TV's settings.",
            ]
        if outcome.stock_disabled:
            completion_lines += [
                "",
                f"The stock launcher {outcome.stock_disabled} is DISABLED. To undo:",
                f"  cleandeploy {clean_host} --port {target_port} --restore-stock {outcome.stock_disabled}",
            ]
            if outcome.recovery_script:
                completion_lines.append(f"  or (needs adb): sh {outcome.recovery_script}")
        completion_lines += [
            "",
            "SECURITY RECOMMENDATION:",
            "1. Open Settings -> Developer Options on the TV.",
            "2. Turn OFF 'USB debugging' and 'Network debugging'.",
            "3. Revoke USB debugging authorizations and reboot the TV.",
            f"4. Check the port: cleandeploy {clean_host} --port {target_port} --check-adb-closed",
        ]
        presenter.show_completion(completion_lines)

    return EXIT_SUCCESS


def main() -> None:
    """Main CLI entry point."""
    parser = build_parser()
    args = parser.parse_args()

    try:
        code = run(args)
        sys.exit(code)
    except CleanDeployError as err:
        TerminalPresenter(use_color=True).error(err.message, hint=err.hint)
        sys.exit(err.exit_code)
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        sys.exit(EXIT_INTERRUPTED)
    except Exception as exc:
        TerminalPresenter(use_color=True).error(f"Unexpected error: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
