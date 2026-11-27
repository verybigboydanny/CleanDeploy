"""The provided launcher APK is installed by default only if it is exactly the approved file."""

from __future__ import annotations

from pathlib import Path

import pytest

from cleandeploy import cli
from cleandeploy.config import PROVIDED_APK_NAME, PROVIDED_APK_SHA256
from cleandeploy.errors import BuildError

REAL = Path(__file__).resolve().parents[1] / PROVIDED_APK_NAME


@pytest.fixture
def isolated_cli(tmp_path, monkeypatch):
    """Make cli.py believe it lives in an empty tree so the repo's real APK is not found."""
    fake = tmp_path / "pkg" / "src" / "cleandeploy"
    fake.mkdir(parents=True)
    monkeypatch.setattr(cli, "__file__", str(fake / "cli.py"))
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    return work


def test_a_stray_apk_in_the_working_directory_is_never_picked_up(isolated_cli):
    (isolated_cli / "something-else.apk").write_bytes(b"PK\x03\x04not the launcher")
    assert cli.find_default_apk() is None


def test_a_file_with_the_approved_name_but_different_bytes_is_refused(isolated_cli):
    (isolated_cli / PROVIDED_APK_NAME).write_bytes(b"PK\x03\x04tampered")
    with pytest.raises(BuildError, match="does not match the approved"):
        cli.find_default_apk()


def test_nothing_provided_means_no_default(isolated_cli):
    assert cli.find_default_apk() is None


@pytest.mark.skipif(not REAL.is_file(), reason="provided APK not present in this checkout")
def test_the_real_provided_apk_matches_the_approved_hash(isolated_cli, monkeypatch):
    import hashlib

    assert hashlib.sha256(REAL.read_bytes()).hexdigest() == PROVIDED_APK_SHA256
    monkeypatch.chdir(REAL.parent)
    assert cli.find_default_apk() == REAL.resolve()
