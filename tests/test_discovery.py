"""Unit tests for discovery and host validation."""

import pytest

from cleandeploy.discovery import validate_host


def test_validate_host_valid_ipv4():
    assert validate_host("192.168.1.100") == "192.168.1.100"
    assert validate_host("10.0.0.1") == "10.0.0.1"
    assert validate_host("127.0.0.1:5555") == "127.0.0.1:5555"


def test_validate_host_valid_hostname():
    assert validate_host("android-tv.local") == "android-tv.local"
    assert validate_host("living-room-tv:5555") == "living-room-tv:5555"


def test_validate_host_valid_ipv6():
    assert validate_host("[::1]:5555") == "[::1]:5555"
    assert validate_host("::1") == "::1"


def test_validate_host_empty():
    with pytest.raises(ValueError, match="Host address cannot be empty"):
        validate_host("")
    with pytest.raises(ValueError, match="Host address cannot be empty"):
        validate_host("   ")


def test_validate_host_url_rejected():
    with pytest.raises(ValueError, match="is a URL"):
        validate_host("http://192.168.1.50")
    with pytest.raises(ValueError, match="is a URL"):
        validate_host("adb://192.168.1.50:5555")


def test_validate_host_path_rejected():
    with pytest.raises(ValueError, match="contains a path separator"):
        validate_host("192.168.1.50/")
    with pytest.raises(ValueError, match="contains a path separator"):
        validate_host("/dev/null")


def test_validate_host_invalid_port():
    with pytest.raises(ValueError, match="Invalid port number"):
        validate_host("192.168.1.50:99999")
    with pytest.raises(ValueError, match="Invalid port number"):
        validate_host("192.168.1.50:abc")


def test_validate_host_invalid_characters():
    with pytest.raises(ValueError, match="not a valid"):
        validate_host("invalid host with spaces")
