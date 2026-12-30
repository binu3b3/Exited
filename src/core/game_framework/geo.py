"""Geographic location resolver for game servers (GamePod / PlatformID -> Prefix DB -> GeoIP)."""
from __future__ import annotations

import json
import math
import re
import socket
import threading
import time
from typing import Any
import urllib.request

from .models import ServerLocation
from .signals import is_public_ipv4

# Major NordVPN cities and gaming hubs: city -> (lat, lon, country_code)
CITY_COORDS: dict[str, tuple[float, float, str]] = {
    'Tokyo': (35.6762, 139.6503, 'jp'),
    'Osaka': (34.6937, 135.5023, 'jp'),
    'Seoul': (37.5665, 126.9780, 'kr'),
    'Singapore': (1.3521, 103.8198, 'sg'),
    'Hong Kong': (22.3193, 114.1694, 'hk'),
    'Taipei': (25.0330, 121.5654, 'tw'),
    'Bangkok': (13.7563, 100.5018, 'th'),
    'Kuala Lumpur': (3.1390, 101.6869, 'my'),
    'Sydney': (-33.8688, 151.2093, 'au'),
    'Melbourne': (-37.8136, 144.9631, 'au'),
    'Auckland': (-36.8509, 174.7645, 'nz'),
    'Seattle': (47.6062, -122.3321, 'us'),
    'Vancouver': (49.2827, -123.1207, 'ca'),
    'San Francisco': (37.7749, -122.4194, 'us'),
    'Los Angeles': (34.0522, -118.2437, 'us'),
    'Phoenix': (33.4484, -112.0740, 'us'),
    'Salt Lake City': (40.7608, -111.8910, 'us'),
    'Denver': (39.7392, -104.9903, 'us'),
    'Dallas': (32.7767, -96.7970, 'us'),
    'Chicago': (41.8781, -87.6298, 'us'),
    'Toronto': (43.6532, -79.3832, 'ca'),
    'New York': (40.7128, -74.0060, 'us'),
    'Atlanta': (33.7490, -84.3880, 'us'),
    'Miami': (25.7617, -80.1918, 'us'),
    'Montreal': (45.5017, -73.5673, 'ca'),
    'Frankfurt': (50.1109, 8.6821, 'de'),
    'Amsterdam': (52.3676, 4.9041, 'nl'),
    'London': (51.5074, -0.1278, 'gb'),
    'Paris': (48.8566, 2.3522, 'fr'),
    'Zurich': (47.3769, 8.5417, 'ch'),
    'Stockholm': (59.3293, 18.0686, 'se'),
    'Warsaw': (52.2297, 21.0122, 'pl'),
    'Madrid': (40.4168, -3.7038, 'es'),
    'Milan': (45.4642, 9.1900, 'it'),
    'Dublin': (53.3498, -6.2603, 'ie'),
    'Sao Paulo': (-23.5505, -46.6333, 'br'),
}

# Coordinates of the 12 built-in AWS GameLift beacons (fallback latency proxy when game blocks ICMP)
BEACON_COORDS: dict[str, tuple[float, float]] = {
    'Tokyo': (35.6762, 139.6503),
    'Seoul': (37.5665, 126.9780),
    'Singapore': (1.3521, 103.8198),
    'Osaka': (34.6937, 135.5023),
    'Hong Kong': (22.3193, 114.1694),
    'Sydney': (-33.8688, 151.2093),
    'Oregon': (45.5152, -122.6784),
    'N. California': (37.3382, -121.8863),
    'Los Angeles': (34.0522, -118.2437),
    'Chicago': (41.8781, -87.6298),
    'Frankfurt': (50.1109, 8.6821),
    'London': (51.5074, -0.1278),
}

# Known single-datacenter gaming CIDR prefixes checked BEFORE generic GeoIP APIs.
# Shared multi-region Riot pools (e.g. 192.207.0.x across ALL NA VALORANT & LoL pods)
# are resolved by game adapters from exact PlatformID / preferredgamepods / GamePod metadata.
KNOWN_PREFIX_GEO: tuple[tuple[str, str, str, str, float, float], ...] = (
    ('104.160.131.', 'Chicago', 'United States', 'us', 41.8781, -87.6298),
    ('104.160.132.', 'Chicago', 'United States', 'us', 41.8781, -87.6298),
    ('192.64.170.', 'Chicago', 'United States', 'us', 41.8781, -87.6298),
    ('104.160.141.', 'Amsterdam', 'Netherlands', 'nl', 52.3676, 4.9041),
    ('104.160.142.', 'Frankfurt', 'Germany', 'de', 50.1109, 8.6821),
    ('104.160.154.', 'Tokyo', 'Japan', 'jp', 35.6762, 139.6503),
    ('104.160.156.', 'Sydney', 'Australia', 'au', -33.8688, 151.2093),
    ('110.45.191.', 'Seoul', 'South Korea', 'kr', 37.5665, 126.9780),
    ('103.240.227.', 'Seoul', 'South Korea', 'kr', 37.5665, 126.9780),
)

_PTR_REGION_HINTS: tuple[tuple[re.Pattern[str], str, str, str, float, float, str], ...] = (
    (re.compile(r'(?:us-west-1|[.-](?:sjc|sfo|norcal)[0-9.-])', re.I), 'N. California', 'United States', 'us', 37.3382, -121.8863, 'N. California'),
    (re.compile(r'(?:us-west-2|[.-](?:pdx|sea|oregon)[0-9.-])', re.I), 'Oregon', 'United States', 'us', 45.5152, -122.6784, 'Oregon'),
    (re.compile(r'(?:[.-](?:lax|losangeles)[0-9.-])', re.I), 'Los Angeles', 'United States', 'us', 34.0522, -118.2437, 'Los Angeles'),
    (re.compile(r'(?:[.-](?:ord|chi|chicago)[0-9.-])', re.I), 'Chicago', 'United States', 'us', 41.8781, -87.6298, 'Chicago'),
    (re.compile(r'(?:[.-](?:dfw|dallas)[0-9.-])', re.I), 'Dallas', 'United States', 'us', 32.7767, -96.7970, 'Chicago'),
    (re.compile(r'(?:[.-](?:atl|atlanta)[0-9.-])', re.I), 'Atlanta', 'United States', 'us', 33.7490, -84.3880, 'Chicago'),
    (re.compile(r'(?:us-east-1|[.-](?:iad|ashburn|ewr|jfk)[0-9.-])', re.I), 'New York', 'United States', 'us', 39.0438, -77.4874, 'Chicago'),
    (re.compile(r'(?:ap-northeast-1|[.-](?:nrt|tyo|tokyo)[0-9.-])', re.I), 'Tokyo', 'Japan', 'jp', 35.6762, 139.6503, 'Tokyo'),
    (re.compile(r'(?:ap-northeast-3|[.-](?:kix|osa|osaka)[0-9.-])', re.I), 'Osaka', 'Japan', 'jp', 34.6937, 135.5023, 'Osaka'),
    (re.compile(r'(?:ap-northeast-2|[.-](?:icn|sel|seoul)[0-9.-])', re.I), 'Seoul', 'South Korea', 'kr', 37.5665, 126.9780, 'Seoul'),
    (re.compile(r'(?:ap-southeast-1|[.-](?:sin|singapore)[0-9.-])', re.I), 'Singapore', 'Singapore', 'sg', 1.3521, 103.8198, 'Singapore'),
    (re.compile(r'(?:ap-east-1|[.-](?:hkg|hongkong)[0-9.-])', re.I), 'Hong Kong', 'Hong Kong', 'hk', 22.3193, 114.1694, 'Hong Kong'),
    (re.compile(r'(?:ap-southeast-2|[.-](?:syd|sydney)[0-9.-])', re.I), 'Sydney', 'Australia', 'au', -33.8688, 151.2093, 'Sydney'),
    (re.compile(r'(?:eu-central-1|[.-](?:fra|frankfurt)[0-9.-])', re.I), 'Frankfurt', 'Germany', 'de', 50.1109, 8.6821, 'Frankfurt'),
    (re.compile(r'(?:eu-west-2|[.-](?:lhr|lon|london)[0-9.-])', re.I), 'London', 'United Kingdom', 'gb', 51.5074, -0.1278, 'London'),
    (re.compile(r'(?:[.-](?:ams|amsterdam)[0-9.-])', re.I), 'Amsterdam', 'Netherlands', 'nl', 52.3676, 4.9041, 'Frankfurt'),
)


def resolve_location_from_ptr(ip: str, timeout: float = 0.6) -> ServerLocation | None:
    """Fast reverse-DNS (PTR) lookup to detect cloud/AWS/IATA datacenter codes in hostnames."""
    box: list[str] = []

    def _lookup() -> None:
        try:
            host, _aliases, _addrs = socket.gethostbyaddr(ip)
            if host:
                box.append(host)
        except OSError:
            pass

    t = threading.Thread(target=_lookup, daemon=True)
    t.start()
    t.join(timeout=timeout)
    if not box:
        return None
    hostname = box[0]
    for pat, city, country, cc, lat, lon, beacon in _PTR_REGION_HINTS:
        if pat.search(hostname):
            return location_from_coords(
                ip, city, country, cc, lat, lon,
                isp=hostname,
                source='ptr_dns',
                nearest_beacon=beacon,
            )
    return None

_GEO_CACHE: dict[str, tuple[float, ServerLocation]] = {}
_GEO_CACHE_LOCK = threading.Lock()
_GEO_CACHE_TTL = 1800.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def nearest_cities_for_coords(lat: float, lon: float) -> tuple[tuple[str, ...], tuple[str, ...], str]:
    city_dists = sorted(
        ((haversine_km(lat, lon, clat, clon), city) for city, (clat, clon, _cc) in CITY_COORDS.items()),
        key=lambda x: x[0],
    )
    closest_km = city_dists[0][0]
    primary: list[str] = [city_dists[0][1]]
    for dist, city in city_dists[1:3]:
        if dist <= max(750.0, closest_km + 500.0):
            primary.append(city)
    primary_set = set(primary)
    relays = [city for _d, city in city_dists if city not in primary_set][:5]

    nearest_beacon = min(
        BEACON_COORDS.items(),
        key=lambda kv: haversine_km(lat, lon, kv[1][0], kv[1][1]),
    )[0]
    return tuple(primary), tuple(relays), nearest_beacon


def location_from_coords(
    ip: str,
    city: str,
    country: str,
    cc: str,
    lat: float,
    lon: float,
    *,
    isp: str = '',
    source: str = 'geoip',
    primary_cities: tuple[str, ...] | None = None,
    relay_cities: tuple[str, ...] | None = None,
    nearest_beacon: str | None = None,
) -> ServerLocation:
    auto_p, auto_r, auto_b = nearest_cities_for_coords(lat, lon)
    return ServerLocation(
        ip=ip,
        city=city or auto_p[0],
        country=country or cc.upper(),
        cc=(cc or 'us').lower(),
        lat=float(lat),
        lon=float(lon),
        isp=isp,
        primary_cities=primary_cities or auto_p,
        relay_cities=relay_cities or auto_r,
        nearest_beacon=nearest_beacon or auto_b,
        source=source,
    )


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _fetch_json(url: str, timeout: float = 2.5) -> dict[str, Any] | None:
    req = urllib.request.Request(
        url,
        headers={'Accept': 'application/json', 'User-Agent': 'Exited'},
    )
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as resp:
            raw = resp.read(32768)
        data = json.loads(raw.decode('utf-8'))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def geolocate_ip(ip: str, timeout: float = 2.5) -> ServerLocation | None:
    """Resolve physical location for any public IPv4 address."""
    if not is_public_ipv4(ip):
        return None

    for prefix, city, country, cc, lat, lon in KNOWN_PREFIX_GEO:
        if ip.startswith(prefix):
            return location_from_coords(
                ip, city, country, cc, lat, lon,
                isp='Known Game Server Network',
                source='prefix_db',
            )

    now = time.time()
    with _GEO_CACHE_LOCK:
        cached = _GEO_CACHE.get(ip)
        if cached and (now - cached[0]) < _GEO_CACHE_TTL:
            return cached[1]

    info: ServerLocation | None = resolve_location_from_ptr(ip, timeout=min(0.6, timeout))

    if info is None:
        data = _fetch_json(f'https://ipwho.is/{ip}', timeout=timeout)
        if not data or data.get('success') is not True:
            return None
        try:
            lat, lon = float(data['latitude']), float(data['longitude'])
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return None
        connection = data.get('connection') if isinstance(data.get('connection'), dict) else {}
        info = location_from_coords(
            ip, str(data.get('city') or ''), str(data.get('country') or ''),
            str(data.get('country_code') or 'us'), lat, lon,
            isp=str(connection.get('isp') or connection.get('org') or ''), source='geoip',
        )

    if info is not None:
        with _GEO_CACHE_LOCK:
            _GEO_CACHE[ip] = (now, info)
    return info
