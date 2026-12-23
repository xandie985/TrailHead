"""Write a tiny synthetic PMTiles v3 archive: one vector tile shared by every position.

The picture repeats on every tile (land, a lake, a road), which is enough to prove that
the offline basemap path reads and paints a PMTiles file without any map data download.
"""

from __future__ import annotations

import json
import struct

EXTENT = 4096
MAX_ZOOM = 14


def _varint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _field(number: int, payload: bytes | int) -> bytes:
    if isinstance(payload, int):
        return _varint(number << 3) + _varint(payload)
    return _varint(number << 3 | 2) + _varint(len(payload)) + payload


def _zigzag(value: int) -> int:
    return (value << 1) ^ (value >> 31)


def _geometry(points: list[tuple[int, int]], *, closed: bool) -> bytes:
    commands = [1 | 1 << 3]
    x = y = 0
    for i, (px, py) in enumerate(points):
        if i == 1:
            commands.append(2 | (len(points) - 1) << 3)
        commands += [_zigzag(px - x), _zigzag(py - y)]
        x, y = px, py
    if closed:
        commands.append(7 | 1 << 3)
    return b"".join(_varint(c) for c in commands)


def _layer(name: str, points: list[tuple[int, int]], *, polygon: bool, kind: str) -> bytes:
    feature = (
        _field(2, _varint(0) + _varint(0))
        + _field(3, 3 if polygon else 2)
        + _field(4, _geometry(points, closed=polygon))
    )
    return (
        _field(15, 2)
        + _field(1, name.encode())
        + _field(2, feature)
        + _field(3, b"kind")
        + _field(4, _field(1, kind.encode()))
        + _field(5, EXTENT)
    )


def _tile() -> bytes:
    full = [(0, 0), (EXTENT, 0), (EXTENT, EXTENT), (0, EXTENT)]
    lake = [(600, 700), (1900, 900), (1700, 2100), (500, 1800)]
    road = [(0, 3100), (1500, 2600), (2800, 3200), (EXTENT, 2400)]
    layers = [
        _layer("earth", full, polygon=True, kind="earth"),
        _layer("water", lake, polygon=True, kind="lake"),
        _layer("roads", road, polygon=False, kind="major_road"),
    ]
    return b"".join(_field(3, layer) for layer in layers)


def build_pmtiles(bbox: tuple[float, float, float, float]) -> bytes:
    """Return an uncompressed archive for zooms 0..MAX_ZOOM; bbox is [w, s, e, n]."""
    tile = _tile()
    tile_count = (4 ** (MAX_ZOOM + 1) - 1) // 3
    # One directory entry: id 0, run length = every tile, then length and offset + 1.
    directory = _varint(1) + _varint(0) + _varint(tile_count) + _varint(len(tile)) + _varint(1)
    metadata = json.dumps({"name": "trailhead-test"}).encode()
    root_at = 127
    metadata_at = root_at + len(directory)
    data_at = metadata_at + len(metadata)
    west, south, east, north = (round(v * 1e7) for v in bbox)
    header = b"PMTiles" + struct.pack(
        "<B11Q6B4iB2i",
        3,
        root_at,
        len(directory),
        metadata_at,
        len(metadata),
        data_at,
        0,
        data_at,
        len(tile),
        tile_count,
        1,
        1,
        1,  # clustered
        1,  # no internal compression
        1,  # no tile compression
        1,  # MVT
        0,
        MAX_ZOOM,
        west,
        south,
        east,
        north,
        12,
        (west + east) // 2,
        (south + north) // 2,
    )
    assert len(header) == root_at
    return header + directory + metadata + tile
