#!/usr/bin/env python3
"""Mutation check: re-introduce each known defect into a TEMP COPY of the code and require the test suite to fail.

Usage: python3 scripts/mutation_check.py
Exit 0 only if every mutation is killed (suite goes red) and the unmutated baseline is green.
A surviving mutation means a test does not actually protect that behaviour. Never edits the real repository.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]

# (label, file, old text, new text)
MUTATIONS = [
    ("constant drift: compile mode changed", "src/cleandeploy/install/procedure.py",
     "cmd package compile -m speed", "cmd package compile -m quicken"),
    ("D-2: no rollback after disable", "src/cleandeploy/install/engine.py",
     "        if not disable_issued:\n            raise\n", "        if True:\n            raise\n"),
    ("D-2: disable flag set only AFTER the command", "src/cleandeploy/install/engine.py",
     "            disable_issued = True  # set BEFORE sending: a dropped link mid-command leaves the state unknown\n"
     "            _sh(transport, make_disable_stock_command(target_stock))\n",
     "            _sh(transport, make_disable_stock_command(target_stock))\n            disable_issued = True\n"),
    ("chooser accepted without set-home Success", "src/cleandeploy/install/engine.py",
     'if home_pkg == "android" and set_home_ok:', 'if home_pkg == "android":'),
    ("secure-settings ack swallowed", "src/cleandeploy/install/engine.py",
     "secure_ack = any(line.strip() == secure_marker for line in sec_out.splitlines())", "secure_ack = True"),
    ("D-6: strict Home check passes anyway", "src/cleandeploy/install/verify.py",
     'home_ok, home_detail = False, f"Home resolves to {home_comp}, expected {TARGET_PACKAGE}."',
     'home_ok, home_detail = True, "ok"'),
    ("D-6: empty Home answer passes", "src/cleandeploy/install/verify.py",
     'home_ok, home_detail = False, "The TV gave no answer', 'home_ok, home_detail = True, "The TV gave no answer'),
    ("D-7: foreground check passes on anything", "src/cleandeploy/install/verify.py",
     "fg_ok, fg_detail = False, \"Could not read the foreground", "fg_ok, fg_detail = True, \"Could not read the foreground"),
    ("recovery success judged by substring", "src/cleandeploy/install/recovery.py",
     'if home_now.startswith(f"{pkg}/"):', "if pkg in home_now:"),
    ("compat: Fire TV matched by substring", "src/cleandeploy/device/compat.py",
     'model_upper.startswith("AFT")', '"AFT" in model_upper'),
    ("compat: wizard blocks keep mode", "src/cleandeploy/device/compat.py",
     "        if disable_stock:\n            blockers.append(message +", "        if True:\n            blockers.append(message +"),
    ("CLI: disabling becomes the default", "src/cleandeploy/cli.py",
     "disable_mode = bool(args.disable_stock)", "disable_mode = True"),
    ("CLI: port timeout reported as closed", "src/cleandeploy/cli.py",
     "    except Exception:\n        return \"unknown\"", "    except Exception:\n        return \"closed\""),
    ("toolchain: any java version accepted", "src/cleandeploy/build/toolchain.py",
     "return 'version \"17.' in ((res.stderr or \"\") + (res.stdout or \"\"))", "return True"),
    ("toolchain: jlink not required", "src/cleandeploy/build/toolchain.py",
     "if not (java.is_file() and jlink.is_file()):", "if not java.is_file():"),
    ("CLI: APK hash check disabled", "src/cleandeploy/cli.py",
     "if digest != PROVIDED_APK_SHA256:", "if False:"),
    ("CLI: any stray .apk is picked up again", "src/cleandeploy/cli.py",
     "            return c.resolve()\n    return None\n",
     "            return c.resolve()\n    for p in Path.cwd().glob(\"*.apk\"):\n        return p.resolve()\n    return None\n"),
    ("CLI: confirmation for disabling skipped", "src/cleandeploy/cli.py",
     "if not args.yes and not presenter.confirm(\n                f\"Disable the stock launcher",
     "if False and not presenter.confirm(\n                f\"Disable the stock launcher"),
]


def run_tests(workdir: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(workdir / "src"), PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"],
        cwd=workdir, env=env, capture_output=True, text=True,
    )


def main() -> int:
    ignore = shutil.ignore_patterns("__pycache__", "node_modules", ".git", "*.egg-info", ".pytest_cache")
    with tempfile.TemporaryDirectory(prefix="cleandeploy-mutation-") as tmp:
        work = Path(tmp) / "repo"
        shutil.copytree(ROOT, work, ignore=ignore)

        base = run_tests(work)
        if base.returncode != 0:
            print("BASELINE FAILS: fix the suite before mutation testing.\n" + base.stdout[-1500:])
            return 2
        print("baseline: green\n")

        survived = []
        for label, rel, old, new in MUTATIONS:
            path = work / rel
            original = path.read_text(encoding="utf-8")
            if original.count(old) != 1:
                print(f"SKIPPED  {label}: target text not found exactly once in {rel} (update the mutation)")
                survived.append(label + " (target not found)")
                continue
            path.write_text(original.replace(old, new), encoding="utf-8")
            try:
                result = run_tests(work)
            finally:
                path.write_text(original, encoding="utf-8")
            if result.returncode == 0:
                print(f"SURVIVED {label}")
                survived.append(label)
            else:
                print(f"killed   {label}")

        print(f"\n{len(MUTATIONS) - len(survived)}/{len(MUTATIONS)} mutations killed")
        if survived:
            print("NOT PROTECTED BY TESTS:\n  - " + "\n  - ".join(survived))
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
