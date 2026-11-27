"""Unit tests for ADB transport and session helpers."""

import pytest

from cleandeploy.adb.session import AdbSession
from cleandeploy.adb.transport import is_safe_remote_path, quote_remote
from cleandeploy.errors import ConnectionError_
from tests.fakes import FakeTransport


def test_safe_remote_path():
    assert is_safe_remote_path("/data/local/tmp/tvhome.apk") is True
    assert is_safe_remote_path("/sdcard/Download/app.apk") is True
    assert is_safe_remote_path("relative/path.apk") is False
    assert is_safe_remote_path("/data/local/tmp/../bad.apk") is False
    assert is_safe_remote_path("/data/local/tmp/") is False
    assert is_safe_remote_path("/data/local/tmp/app;rm -rf.apk") is False


def test_quote_remote():
    assert quote_remote("/data/local/tmp/tvhome.apk") == "'/data/local/tmp/tvhome.apk'"
    with pytest.raises(ValueError):
        quote_remote("invalid path")


def test_adb_session_enforces_one_command():
    transport = FakeTransport()
    session = AdbSession(transport)
    session.open()

    with pytest.raises(ValueError, match="newline found"):
        session.run("cmd1\ncmd2")

    with pytest.raises(ValueError, match="newline found"):
        session.run("cmd1\rcmd2")


def test_adb_session_normalizes_crlf():
    transport = FakeTransport()
    transport.expect("getprop test", "value\r\nline2\r\n")
    with AdbSession(transport) as session:
        out = session.run("getprop test")
        assert "\r" not in out
        assert out == "value\nline2\n"


def test_adb_session_not_opened():
    transport = FakeTransport()
    session = AdbSession(transport)
    with pytest.raises(ConnectionError_, match="Session is not open"):
        session.run("echo test")
