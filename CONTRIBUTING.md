# Contributing to CleanDeploy

## Development setup

```bash
git clone <repository-url>
cd CleanDeploy
python3 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## Running tests

CleanDeploy includes unit tests, stateful TV simulation tests, and a reference-audit suite against the pinned upstream script (`docs/reference/upstream-build-and-install.sh.7b7666a.txt`):

```bash
python3 -m pytest -q
```

To verify that all safety invariants are still covered, run the mutation check:

```bash
python3 scripts/mutation_check.py
```

All 18 mutations must be killed before submitting a change.

## Guidelines

- The stock launcher must stay enabled by default. Disabling it requires `--disable-stock`, explicit confirmation, and a pre-written recovery script.
- All device commands in `src/cleandeploy/install/procedure.py` must stay consistent with the pinned upstream reference (`docs/reference/upstream-build-and-install.sh.7b7666a.txt`).
- Verification checks must fail closed. Never report unverified device state as passing.
- Package names interpolated into shell commands must always pass `require_package_name()`.
- Keep dependencies minimal. CleanDeploy is a lightweight terminal-only Python 3 tool; avoid adding unnecessary third-party packages.
- If you test on a physical Android TV or Google TV device, record your findings in [docs/DEVICE_TEST.md](docs/DEVICE_TEST.md).
