"""JDK discovery follows upstream's rule: java -version says 17 AND bin/jlink exists."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys

import pytest

from cleandeploy.build import toolchain
from cleandeploy.errors import ToolchainError

pytestmark = pytest.mark.skipif(os.name == "nt" or shutil.which("sh") is None, reason="needs POSIX sh to fake a JDK")


def fake_jdk(root: Path, name: str, version: str, with_jlink: bool = True) -> str:
    home = root / name
    (home / "bin").mkdir(parents=True)
    java = home / "bin" / "java"
    java.write_text(f"#!/bin/sh\necho 'openjdk version \"{version}\" 2024-01-01' >&2\n", encoding="utf-8")
    java.chmod(0o755)
    if with_jlink:
        jlink = home / "bin" / "jlink"
        jlink.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        jlink.chmod(0o755)
    return str(home)


@pytest.fixture(autouse=True)
def hermetic(monkeypatch):
    """Do not let the developer's real JDKs leak into the test."""
    monkeypatch.delenv("JAVA_HOME", raising=False)
    monkeypatch.setattr(toolchain.sys, "platform", "linux")
    monkeypatch.setattr(toolchain.shutil, "which", lambda _name: None)


def test_accepts_a_real_jdk_17(tmp_path, monkeypatch):
    home = fake_jdk(tmp_path, "jdk17", "17.0.9")
    monkeypatch.setenv("JAVA_HOME", home)
    assert toolchain.resolve_java_home() == home


def test_rejects_a_jre_17_without_jlink(tmp_path, monkeypatch):
    monkeypatch.setenv("JAVA_HOME", fake_jdk(tmp_path, "jre17", "17.0.9", with_jlink=False))
    with pytest.raises(ToolchainError, match="jlink"):
        toolchain.resolve_java_home()


@pytest.mark.parametrize("version", ["21.0.2", "11.0.20", "1.8.0_392", "170.1"])
def test_rejects_other_java_versions(tmp_path, monkeypatch, version):
    monkeypatch.setenv("JAVA_HOME", fake_jdk(tmp_path, "other", version))
    with pytest.raises(ToolchainError):
        toolchain.resolve_java_home()


def test_bogus_java_home_falls_through_to_a_valid_candidate(tmp_path, monkeypatch):
    good = fake_jdk(tmp_path, "good", "17.0.1")
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / "does-not-exist"))
    monkeypatch.setattr(toolchain.shutil, "which", lambda _n: str(Path(good) / "bin" / "java"))
    assert Path(toolchain.resolve_java_home()).resolve() == Path(good).resolve()


def test_error_explains_that_jre_or_other_versions_are_not_enough(tmp_path):
    with pytest.raises(ToolchainError) as err:
        toolchain.resolve_java_home()
    assert "JRE" in (err.value.hint or "")
    assert "--apk" in (err.value.hint or "")
