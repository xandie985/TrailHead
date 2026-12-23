"""Spherical geodesy, a local flat projection and coordinate formatting.

Distances use the haversine formula on a sphere, see Sinnott (1984). The UTM conversion is the
third-order Krueger series on the WGS84 ellipsoid (sub-millimetre inside a zone).
"""

from __future__ import annotations

import math

EARTH_RADIUS_M = 6_371_008.8
"""IUGG mean Earth radius."""

_COMPASS = (
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
)  # fmt: skip

_WGS84_A = 6_378_137.0
_WGS84_F = 1 / 298.257223563
_UTM_K0 = 0.9996
_UTM_BANDS = "CDEFGHJKLMNPQRSTUVWX"


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    half_dphi = (phi2 - phi1) / 2
    half_dlam = math.radians(lon2 - lon1) / 2
    h = math.sin(half_dphi) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(half_dlam) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial great-circle bearing from point 1 to point 2, clockwise from north, [0, 360)."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dlam = math.radians(lon2 - lon1)
    east = math.sin(dlam) * math.cos(phi2)
    north = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlam)
    return math.degrees(math.atan2(east, north)) % 360.0 % 360.0


def compass_point(bearing: float) -> str:
    """16-wind compass name of a bearing in degrees."""
    return _COMPASS[int((bearing % 360.0) / 22.5 + 0.5) % 16]


class LocalProjection:
    """Equirectangular tangent projection: x east, y north, in metres from (lat0, lon0).

    Accurate enough for hiking routes spanning less than about 50 km. The methods accept floats or
    numpy arrays.
    """

    def __init__(self, lat0: float, lon0: float) -> None:
        self.lat0 = lat0
        self.lon0 = lon0
        self._m_per_deg_lat = math.radians(EARTH_RADIUS_M)
        self._m_per_deg_lon = self._m_per_deg_lat * math.cos(math.radians(lat0))

    def to_xy(self, lat, lon):
        dlon = (lon - self.lon0 + 180.0) % 360.0 - 180.0
        return dlon * self._m_per_deg_lon, (lat - self.lat0) * self._m_per_deg_lat

    def to_latlon(self, x, y):
        lat = self.lat0 + y / self._m_per_deg_lat
        lon = self.lon0 + x / self._m_per_deg_lon
        return lat, (lon + 180.0) % 360.0 - 180.0


def format_decimal(lat: float, lon: float) -> str:
    """Decimal degrees with about 1 m resolution."""
    return f"{lat:.5f}, {lon:.5f}"


def _dms(value: float, positive: str, negative: str) -> str:
    # Round once in tenths of an arc second so 59.95" carries into the minute.
    tenths = round(abs(value) * 36000)
    degrees, rest = divmod(tenths, 36000)
    minutes, seconds_tenths = divmod(rest, 600)
    hemisphere = negative if value < 0 and tenths else positive
    return f"{degrees}\u00b0{minutes:02d}'{seconds_tenths / 10:04.1f}\"{hemisphere}"


def format_dms(lat: float, lon: float) -> str:
    """Degrees, minutes, seconds with hemisphere letters."""
    return f"{_dms(lat, 'N', 'S')} {_dms(lon, 'E', 'W')}"


def utm_zone(lat: float, lon: float) -> int:
    """UTM zone number, including the Norway and Svalbard exceptions."""
    lon = (lon + 180.0) % 360.0 - 180.0
    if 56 <= lat < 64 and 3 <= lon < 12:
        return 32
    if 72 <= lat <= 84 and 0 <= lon < 42:
        return 31 if lon < 9 else 33 if lon < 21 else 35 if lon < 33 else 37
    return int((lon + 180.0) // 6) + 1


def utm(lat: float, lon: float) -> tuple[int, str, float, float]:
    """(zone, latitude band, easting_m, northing_m). UTM is undefined outside 80S..84N."""
    if not -80.0 <= lat <= 84.0:
        raise ValueError(f"latitude {lat} is outside the UTM range -80..84")
    zone = utm_zone(lat, lon)
    band = _UTM_BANDS[min(int((lat + 80) // 8), len(_UTM_BANDS) - 1)]
    dlon = math.radians((lon - (zone * 6 - 183) + 180.0) % 360.0 - 180.0)
    n = _WGS84_F / (2 - _WGS84_F)
    radius = _WGS84_A / (1 + n) * (1 + n**2 / 4 + n**4 / 64)
    alpha = (
        n / 2 - 2 * n**2 / 3 + 5 * n**3 / 16,
        13 * n**2 / 48 - 3 * n**3 / 5,
        61 * n**3 / 240,
    )
    ecc = 2 * math.sqrt(n) / (1 + n)
    sin_phi = math.sin(math.radians(lat))
    t = math.sinh(math.atanh(sin_phi) - ecc * math.atanh(ecc * sin_phi))
    xi = math.atan2(t, math.cos(dlon))
    eta = math.atanh(math.sin(dlon) / math.hypot(1.0, t))
    easting, northing = eta, xi
    for j, a in enumerate(alpha, start=1):
        easting += a * math.cos(2 * j * xi) * math.sinh(2 * j * eta)
        northing += a * math.sin(2 * j * xi) * math.cosh(2 * j * eta)
    easting = 500_000.0 + _UTM_K0 * radius * easting
    northing = _UTM_K0 * radius * northing + (10_000_000.0 if lat < 0 else 0.0)
    return zone, band, easting, northing


def format_utm(lat: float, lon: float) -> str:
    """WGS84 UTM as "32T 668000 5104000" (zone and band, easting, northing)."""
    zone, band, easting, northing = utm(lat, lon)
    return f"{zone}{band} {easting:.0f} {northing:.0f}"
