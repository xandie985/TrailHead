"""Shared fixtures. Every test runs offline: opening a connection fails loudly."""

from __future__ import annotations

import socket
import sys
from pathlib import Path

import pytest

# Run from a fresh clone without installing the package first.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trailhead import config
from trailhead.services import gpx_io, overpass

TRENTO_GPX = config.ROUTES_DIR / "trento-loop.gpx"


class NetworkBlocked(AssertionError):
    pass


LOOPBACK = (None, "", "localhost", "127.0.0.1", "::1", "0.0.0.0")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Allow loopback (local test servers) and nothing else."""
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def check(host):
        if host not in LOOPBACK:
            raise NetworkBlocked(f"tests must not use the network: {host}")

    def connect(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            check(address[0])
        return real_connect(sock, address)

    def connect_ex(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            check(address[0])
        return real_connect_ex(sock, address)

    def getaddrinfo(host, *args, **kwargs):
        check(host)
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    # A local HTTP proxy would slip past the loopback rule above.
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


@pytest.fixture(autouse=True)
def isolated_caches(monkeypatch, tmp_path):
    monkeypatch.setattr(gpx_io, "CACHE_DIR", tmp_path / "gpx-cache")
    overpass.clear_cache()


@pytest.fixture
def trento_route():
    return gpx_io.load_gpx(TRENTO_GPX, fetch_missing_elevation=False, fetch_pois=False)
