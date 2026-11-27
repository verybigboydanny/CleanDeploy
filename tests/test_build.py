"""Unit tests for toolchain and build helpers."""

from pathlib import Path
import pytest

from cleandeploy.build.builder import validate_apk_path
from cleandeploy.build.source import extract_min_sdk
from cleandeploy.build.toolchain import check_adb_shell_import, check_python_version
from cleandeploy.errors import BuildError


def test_check_python_version():
    check_python_version()  # should not raise on current Python 3.9+


def test_check_adb_shell_import():
    check_adb_shell_import()  # should not raise


def test_validate_apk_path_success(tmp_path: Path):
    apk = tmp_path / "test.apk"
    apk.write_bytes(b"dummy")
    validated = validate_apk_path(apk)
    assert validated == apk.resolve()


def test_validate_apk_path_nonexistent(tmp_path: Path):
    with pytest.raises(BuildError, match="does not exist"):
        validate_apk_path(tmp_path / "nonexistent.apk")


def test_validate_apk_path_not_apk(tmp_path: Path):
    txt = tmp_path / "test.txt"
    txt.write_text("hello", encoding="utf-8")
    with pytest.raises(BuildError, match="expected .apk extension"):
        validate_apk_path(txt)


def test_extract_min_sdk(tmp_path: Path):
    launcher_dir = tmp_path / "launcher" / "app"
    launcher_dir.mkdir(parents=True)
    gradle = launcher_dir / "build.gradle"
    gradle.write_text("android {\n    defaultConfig {\n        minSdk 28\n    }\n}\n", encoding="utf-8")

    min_sdk = extract_min_sdk(tmp_path)
    assert min_sdk == 28
