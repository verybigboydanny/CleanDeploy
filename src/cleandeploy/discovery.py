"""Device discovery helpers and IP/hostname validation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import ipaddress
import re
import socket


def validate_host(text: str) -> str:
    """Validate a user-supplied TV address or host:port string.

    Returns the clean normalized host string or raises ValueError.
    """
    cleaned = (text or "").strip()
    if not cleaned:
        raise ValueError("Host address cannot be empty.")

    if "://" in cleaned:
        raise ValueError(f"'{cleaned}' is a URL, not an IP address or hostname.")

    if "/" in cleaned:
        raise ValueError(f"'{cleaned}' contains a path separator; provide only the IP or hostname.")

    # Check for port suffix
    host_part = cleaned
    port_part: str | None = None

    if cleaned.startswith("["):
        # Bracketed IPv6: [::1]:5555 or [::1]
        closing = cleaned.find("]")
        if closing == -1:
            raise ValueError(f"Unmatched bracket in IPv6 address: '{cleaned}'")
        host_part = cleaned[1:closing]
        rest = cleaned[closing + 1 :]
        if rest.startswith(":"):
            port_part = rest[1:]
    elif cleaned.count(":") == 1:
        # IPv4:port or host:port
        host_part, port_part = cleaned.split(":", 1)
    elif ":" in cleaned:
        # Bare IPv6 address with multiple colons
        host_part = cleaned
        port_part = None

    if not host_part:
        raise ValueError(f"No host address provided before port in '{cleaned}'.")

    if port_part is not None:
        if not port_part.isdigit() or not (1 <= int(port_part) <= 65535):
            raise ValueError(f"Invalid port number '{port_part}' in '{cleaned}'; must be 1-65535.")

    # Check if valid IP
    try:
        ipaddress.ip_address(host_part)
        return cleaned
    except ValueError:
        pass

    # Validate hostname / FQDN syntax (RFC 1123)
    hostname_re = re.compile(
        r"^([a-zA-Z0-9]|[a-zA-Z0-9][a-zA-Z0-9\-]*[a-zA-Z0-9])"
        r"(\.([a-zA-Z0-9]|[a-zA-Z0-9][a-zA-Z0-9\-]*[a-zA-Z0-9]))*$"
    )
    if not hostname_re.match(host_part) or len(host_part) > 253:
        raise ValueError(f"'{host_part}' is not a valid IPv4/IPv6 address or hostname.")

    return cleaned


def _check_port(ip: str, port: int, timeout_s: float) -> str | None:
    """Test TCP connection to a specific IP:port."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout_s)
    try:
        sock.connect((ip, port))
        sock.close()
        return ip
    except Exception:
        return None


def get_local_ip() -> str | None:
    """Determine the machine's primary local LAN IP address."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Does not send actual packets; connects socket to get routing interface
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return None
    finally:
        s.close()


def find_adb_hosts(timeout_s: float = 0.3, max_hosts: int = 512) -> list[str]:
    """Scan the local /24 subnet for open ADB ports (5555)."""
    local_ip = get_local_ip()
    if not local_ip:
        return []

    try:
        net = ipaddress.ip_network(f"{local_ip}/24", strict=False)
    except ValueError:
        return []

    hosts_to_scan = [str(host) for host in net.hosts()][:max_hosts]
    discovered: list[str] = []

    with ThreadPoolExecutor(max_workers=64) as executor:
        futures = [
            executor.submit(_check_port, host, 5555, timeout_s)
            for host in hosts_to_scan
        ]
        for f in futures:
            res = f.result()
            if res:
                discovered.append(res)

    return sorted(discovered)
