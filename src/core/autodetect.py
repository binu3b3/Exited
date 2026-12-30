"""Auto Mode match detection, GeoIP server locator, OS locale detection, and custom target probing."""
from __future__ import annotations

from dataclasses import dataclass
import ctypes
import ipaddress
import locale
import math
import os
import re
import socket
import struct
import sys
import threading
import time
from typing import Any, Callable

import psutil

import game_framework as gf
from game_framework.models import GameSession, MatchPhase, ServerLocation
import probes
import riot_ping
import scanner

WINDOWS = sys.platform == 'win32'

# Lobby / client processes that indicate the player is in launcher or champ select (NOT in a match yet)
LOBBY_PROCESSES: dict[str, str] = {
    'leagueclient.exe': 'League of Legends',
    'leagueclientux.exe': 'League of Legends',
    'riotclientservices.exe': 'Riot Client',
}

# Actual gameplay executables -> (Display Name, Vendor, Prefer UDP)
GAMEPLAY_PROCESSES: dict[str, tuple[str, str, bool]] = {
    'league of legends.exe': ('League of Legends', 'Riot Games', True),
    'valorant-win64-shipping.exe': ('VALORANT', 'Riot Games', True),
    'overwatch.exe': ('Overwatch 2', 'Blizzard', True),
    'r5apex.exe': ('Apex Legends', 'EA / Respawn', True),
    'r5apex_dx12.exe': ('Apex Legends', 'EA / Respawn', True),
    'tslgame.exe': ('PUBG: Battlegrounds', 'Krafton', True),
    'cs2.exe': ('Counter-Strike 2', 'Valve', True),
    'dota2.exe': ('Dota 2', 'Valve', True),
    'fortniteclient-win64-shipping.exe': ('Fortnite', 'Epic Games', True),
    'escapefromtarkov.exe': ('Escape from Tarkov', 'Battlestate', True),
    'lostark.exe': ('Lost Ark', 'Smilegate', False),
    'genshinimpact.exe': ('Genshin Impact', 'HoYoverse', True),
    'marvel-win64-shipping.exe': ('Marvel Rivals', 'NetEase', True),
    'deadlock.exe': ('Deadlock', 'Valve', True),
    'project8.exe': ('Deadlock', 'Valve', True),
    'ffxiv_dx11.exe': ('Final Fantasy XIV', 'Square Enix', False),
    'rainbowsix.exe': ('Rainbow Six Siege', 'Ubisoft', True),
    'cod.exe': ('Call of Duty', 'Activision', True),
    'bf2042.exe': ('Battlefield 2042', 'EA', True),
    'pathofexile.exe': ('Path of Exile', 'GGG', False),
    'pathofexilesteam.exe': ('Path of Exile', 'GGG', False),
    'pathofexile2.exe': ('Path of Exile 2', 'GGG', False),
    'helldivers2.exe': ('Helldivers 2', 'Arrowhead', True),
    'rustclient.exe': ('Rust', 'Facepunch', True),
    'maplestory.exe': ('MapleStory', 'Nexon', False),
    'fconline.exe': ('FC Online', 'Nexon', False),
    'suddenattack.exe': ('Sudden Attack', 'Nexon', True),
}

# Ports typically used by web/DNS/XMPP-chat/telemetry rather than game match servers
_NON_MATCH_PORTS = frozenset({53, 80, 123, 443, 5222, 5223, 5228, 8080, 8443})

# Windows system/shell/runtime processes excluded from the user-facing application picker
_SYSTEM_EXCLUDED_PROCS = frozenset({
    'system', 'system idle process', 'registry', 'smss.exe', 'csrss.exe', 'wininit.exe',
    'winlogon.exe', 'services.exe', 'lsass.exe', 'svchost.exe', 'fontdrvhost.exe',
    'dwm.exe', 'conhost.exe', 'sihost.exe', 'taskhostw.exe', 'ctfmon.exe', 'spoolsv.exe',
    'audiodg.exe', 'dashost.exe', 'wmiprvse.exe', 'searchindexer.exe', 'searchhost.exe',
    'runtimebroker.exe', 'explorer.exe', 'shellexperiencehost.exe', 'startmenuexperiencehost.exe',
    'textinputhost.exe', 'applicationframehost.exe', 'dllhost.exe', 'smartscreen.exe',
    'securityhealthservice.exe', 'securityhealthsystray.exe', 'msmpeng.exe', 'nissrv.exe',
    'msedgewebview2.exe', 'openvpn.exe', 'exited.exe', 'exited-alpha.exe', 'routepilot.exe',
    'routepilot-alpha.exe', 'memory compression', 'memcompression', 'vmmem', 'vmmemwsl',
    'wslservice.exe', 'widgets.exe', 'widgetservice.exe', 'lockapp.exe', 'phoneexperiencehost.exe',
})

_CMDLINE_IP_PORT_RE = re.compile(
    r'(?<![0-9.])(\d{1,3}(?:\.\d{1,3}){3})[\s:]+(\d{2,5})(?![0-9])'
)
_CMDLINE_PLATFORM_RE = re.compile(r'-PlatformID=([A-Za-z0-9_]+)', re.IGNORECASE)
_CMDLINE_REGION_RE = re.compile(r'-Region=([A-Za-z0-9_]+)', re.IGNORECASE)
_IPV4_RE = re.compile(r'^(?:\d{1,3}\.){3}\d{1,3}$', re.ASCII)
_HOSTNAME_RE = re.compile(
    r'^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*$'
)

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

# Coordinates of the 12 built-in AWS GameLift beacons (used as fallback latency proxy)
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

# Authoritative physical game datacenter locations for Riot LoL PlatformIDs / Regions.
# Riot Games IP blocks (AS6507) are registered to Riot HQ in Los Angeles in GeoIP DBs,
# so using -PlatformID= from League of Legends.exe avoids routing NA/EU/KR/JP to LA!
LOL_PLATFORM_GEO: dict[str, tuple[str, str, str, float, float, tuple[str, ...], tuple[str, ...], str]] = {
    'NA1': ('Chicago', 'United States', 'us', 41.8781, -87.6298, ('Chicago',), ('Seattle', 'Vancouver', 'Toronto', 'Dallas'), 'Chicago'),
    'NA': ('Chicago', 'United States', 'us', 41.8781, -87.6298, ('Chicago',), ('Seattle', 'Vancouver', 'Toronto', 'Dallas'), 'Chicago'),
    'PBE1': ('Chicago', 'United States', 'us', 41.8781, -87.6298, ('Chicago',), ('Seattle', 'Vancouver', 'Toronto', 'Dallas'), 'Chicago'),
    'PBE': ('Chicago', 'United States', 'us', 41.8781, -87.6298, ('Chicago',), ('Seattle', 'Vancouver', 'Toronto', 'Dallas'), 'Chicago'),
    'KR': ('Seoul', 'South Korea', 'kr', 37.5665, 126.9780, ('Seoul',), ('Tokyo', 'Osaka', 'Taipei', 'Seattle', 'Vancouver'), 'Seoul'),
    'JP1': ('Tokyo', 'Japan', 'jp', 35.6762, 139.6503, ('Tokyo', 'Osaka'), ('Seattle', 'Vancouver', 'Seoul'), 'Tokyo'),
    'JP': ('Tokyo', 'Japan', 'jp', 35.6762, 139.6503, ('Tokyo', 'Osaka'), ('Seattle', 'Vancouver', 'Seoul'), 'Tokyo'),
    'SG2': ('Singapore', 'Singapore', 'sg', 1.3521, 103.8198, ('Singapore',), ('Tokyo', 'Hong Kong', 'Taipei', 'Seattle'), 'Singapore'),
    'PH2': ('Singapore', 'Singapore', 'sg', 1.3521, 103.8198, ('Singapore',), ('Hong Kong', 'Tokyo', 'Taipei'), 'Singapore'),
    'TH2': ('Singapore', 'Singapore', 'sg', 1.3521, 103.8198, ('Singapore',), ('Hong Kong', 'Tokyo', 'Taipei'), 'Singapore'),
    'VN2': ('Singapore', 'Singapore', 'sg', 1.3521, 103.8198, ('Singapore',), ('Hong Kong', 'Tokyo', 'Taipei'), 'Singapore'),
    'SEA': ('Singapore', 'Singapore', 'sg', 1.3521, 103.8198, ('Singapore',), ('Hong Kong', 'Tokyo', 'Taipei'), 'Singapore'),
    'TW2': ('Taipei', 'Taiwan', 'tw', 25.0330, 121.5654, ('Taipei', 'Hong Kong'), ('Tokyo', 'Singapore', 'Seoul'), 'Hong Kong'),
    'OC1': ('Sydney', 'Australia', 'au', -33.8688, 151.2093, ('Sydney',), ('Melbourne', 'Auckland', 'Singapore', 'Los Angeles'), 'Sydney'),
    'OCE': ('Sydney', 'Australia', 'au', -33.8688, 151.2093, ('Sydney',), ('Melbourne', 'Auckland', 'Singapore', 'Los Angeles'), 'Sydney'),
    'EUW1': ('Amsterdam', 'Netherlands', 'nl', 52.3676, 4.9041, ('Amsterdam', 'Frankfurt'), ('London', 'Paris', 'Zurich'), 'Frankfurt'),
    'EUW': ('Amsterdam', 'Netherlands', 'nl', 52.3676, 4.9041, ('Amsterdam', 'Frankfurt'), ('London', 'Paris', 'Zurich'), 'Frankfurt'),
    'EUN1': ('Frankfurt', 'Germany', 'de', 50.1109, 8.6821, ('Frankfurt',), ('Amsterdam', 'Warsaw', 'London', 'Zurich'), 'Frankfurt'),
    'EUNE': ('Frankfurt', 'Germany', 'de', 50.1109, 8.6821, ('Frankfurt',), ('Amsterdam', 'Warsaw', 'London', 'Zurich'), 'Frankfurt'),
    'TR1': ('Frankfurt', 'Germany', 'de', 50.1109, 8.6821, ('Frankfurt',), ('Amsterdam', 'London', 'Zurich'), 'Frankfurt'),
    'RU': ('Frankfurt', 'Germany', 'de', 50.1109, 8.6821, ('Frankfurt',), ('Stockholm', 'Warsaw', 'Amsterdam'), 'Frankfurt'),
    'BR1': ('Sao Paulo', 'Brazil', 'br', -23.5505, -46.6333, ('Sao Paulo',), ('Miami', 'Dallas'), 'Chicago'),
    'LA1': ('Miami', 'United States', 'us', 25.7617, -80.1918, ('Miami', 'Dallas'), ('Atlanta', 'Chicago'), 'Chicago'),
    'LA2': ('Sao Paulo', 'Brazil', 'br', -23.5505, -46.6333, ('Sao Paulo', 'Miami'), ('Dallas', 'Los Angeles'), 'Los Angeles'),
}



@dataclass(frozen=True, slots=True)
class DetectedMatch:
    game: str
    vendor: str
    process: str
    pid: int
    remote_ip: str
    remote_port: int
    proto: str  # 'UDP' | 'TCP' | 'CMDLINE'
    platform_id: str | None = None
    game_id: str | None = None
    map_name: str | None = None
    source: str = 'framework'
    _session: GameSession | None = None


@dataclass(frozen=True, slots=True)
class GeoInfo:
    ip: str
    city: str
    country: str
    cc: str
    lat: float
    lon: float
    isp: str
    primary_cities: tuple[str, ...]
    relay_cities: tuple[str, ...]
    nearest_beacon: str


def _to_geo_info(loc: ServerLocation | None) -> GeoInfo | None:
    if loc is None:
        return None
    return GeoInfo(
        ip=loc.ip,
        city=loc.city,
        country=loc.country,
        cc=loc.cc,
        lat=loc.lat,
        lon=loc.lon,
        isp=loc.isp,
        primary_cities=loc.primary_cities,
        relay_cities=loc.relay_cities,
        nearest_beacon=loc.nearest_beacon,
    )


def detect_os_locale() -> tuple[str, bool]:
    """Return (locale_code, is_korean_os). Defaults to ('en', False) unless OS UI language is Korean."""
    if WINDOWS:
        try:
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            # Primary language ID is lower 10 bits; 0x12 (18) = LANG_KOREAN
            if (int(lang_id) & 0x3FF) == 0x12:
                return 'ko', True
            return 'en', False
        except Exception:
            pass

    for env_key in ('LC_ALL', 'LC_MESSAGES', 'LANG'):
        val = (os.environ.get(env_key) or '').strip().lower()
        if val:
            is_ko = val.startswith('ko')
            return ('ko' if is_ko else 'en'), is_ko

    try:
        loc = locale.getlocale()[0] or ''
        is_ko = loc.lower().startswith('ko') or 'korean' in loc.lower()
        return ('ko' if is_ko else 'en'), is_ko
    except Exception:
        return 'en', False


def is_public_ipv4(ip: str) -> bool:
    try:
        addr = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    return (
        addr.is_global
        and not addr.is_private
        and not addr.is_loopback
        and not addr.is_link_local
        and not addr.is_multicast
        and not addr.is_reserved
        and not addr.is_unspecified
    )


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def nearest_cities_for_coords(lat: float, lon: float) -> tuple[tuple[str, ...], tuple[str, ...], str]:
    """Compute (primary_cities, relay_cities, nearest_beacon) from coordinates."""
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


def geolocate_ip(ip: str, timeout: float = 2.5) -> GeoInfo | None:
    return _to_geo_info(gf.geolocate_ip(ip, timeout=timeout))


def geolocate_match(match: DetectedMatch, timeout: float = 2.5) -> GeoInfo | None:
    """Resolve physical datacenter location for a detected game match via GameDetectionFramework."""
    if match._session is not None:
        loc = gf.default_framework().resolve_location(match._session, timeout=timeout)
        if loc is not None:
            return _to_geo_info(loc)
    if match.platform_id:
        spec = LOL_PLATFORM_GEO.get(match.platform_id.strip().upper())
        if spec is not None:
            city, country, cc, lat, lon, primary, relays, beacon = spec
            return GeoInfo(
                ip=match.remote_ip,
                city=city,
                country=country,
                cc=cc,
                lat=lat,
                lon=lon,
                isp=match.vendor,
                primary_cities=primary,
                relay_cities=relays,
                nearest_beacon=beacon,
            )
    return geolocate_ip(match.remote_ip, timeout=timeout)


def extract_lol_cmdline_info(proc: psutil.Process) -> tuple[str | None, int | None, str | None]:
    """Extract (match_ip, match_port, platform_id) from League of Legends.exe command line args."""
    try:
        cmdline = proc.cmdline()
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
        return None, None, None
    joined = ' '.join(cmdline)

    ip_found: str | None = None
    port_found: int | None = None
    for match in _CMDLINE_IP_PORT_RE.finditer(joined):
        ip_str, port_str = match.group(1), match.group(2)
        port = int(port_str)
        if is_public_ipv4(ip_str) and 1 <= port <= 65535 and port not in _NON_MATCH_PORTS:
            ip_found, port_found = ip_str, port
            break

    platform_id: str | None = None
    pm = _CMDLINE_PLATFORM_RE.search(joined)
    if pm:
        platform_id = pm.group(1).upper()
    else:
        rm = _CMDLINE_REGION_RE.search(joined)
        if rm:
            platform_id = rm.group(1).upper()

    return ip_found, port_found, platform_id


def detect_active_match() -> tuple[DetectedMatch | None, str | None]:
    """Scan running processes via the universal GameDetectionFramework.

    Returns (detected_match, lobby_hint).
    """
    snap = gf.ProcessSnapshot.capture(psutil_mod=psutil)
    fw = gf.default_framework()
    active, lobby = fw.detect_active_match(snap)

    lobby_hint: str | None = None
    if lobby is not None:
        if lobby.phase == MatchPhase.PREGAME:
            lobby_hint = f'{lobby.game_name} (Pregame)'
        else:
            lobby_hint = lobby.game_name
    elif snap.find_by_names(LOBBY_PROCESSES.keys()):
        lp = snap.find_by_names(LOBBY_PROCESSES.keys())[0]
        lobby_hint = LOBBY_PROCESSES.get(lp.name_lower)

    if active is not None and active.server_ip:
        return (
            DetectedMatch(
                game=active.game_name,
                vendor=active.vendor,
                process=active.process,
                pid=active.pid,
                remote_ip=active.server_ip,
                remote_port=int(active.server_port or 0),
                proto=active.proto,
                platform_id=active.region_hint,
                game_id=active.game_id,
                map_name=active.map_name,
                source=active.source,
                _session=active,
            ),
            lobby_hint,
        )
    return None, lobby_hint


def is_match_active(match: DetectedMatch) -> bool:
    """Return True while `match` is still actively in-match (handles VALORANT return-to-lobby!)."""
    if match._session is not None:
        snap = gf.ProcessSnapshot.capture(psutil_mod=psutil)
        return gf.default_framework().is_session_active(match._session, snap)
    return is_pid_running(match.pid)


def is_pid_running(pid: int) -> bool:
    try:
        p = psutil.Process(pid)
        return p.is_running() and p.status() != psutil.STATUS_ZOMBIE
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
        return False


# ---------------------------------------------------------------------------
# Direct Application Picker & Per-App Split Tunnel Endpoint Discovery
# ---------------------------------------------------------------------------

def sanitize_process_name(raw: str) -> str:
    """Normalize a user-provided executable path or process name into a safe filename."""
    text = (raw or '').strip().strip('"').strip("'")
    if not text:
        return ''
    # Extract filename component across both Windows and POSIX separators
    name = text.replace('\\', '/').rsplit('/', 1)[-1].strip()
    if not name or len(name) > 120:
        return ''
    if any(ch in name for ch in '<>:|?*') or not name.isprintable():
        return ''
    return name


def _friendly_app_name(proc_name: str) -> tuple[str, bool]:
    low = proc_name.lower()
    if low in GAMEPLAY_PROCESSES:
        return GAMEPLAY_PROCESSES[low][0], True
    if low in LOBBY_PROCESSES:
        return LOBBY_PROCESSES[low], True
    stem = proc_name[:-4] if low.endswith('.exe') else proc_name
    return stem or proc_name, False


def _matches_process_name(candidate_name: str, target_names_cf: set[str]) -> bool:
    low = (candidate_name or '').strip().lower()
    if not low:
        return False
    if low in target_names_cf:
        return True
    stem = low[:-4] if low.endswith('.exe') else low
    return stem in target_names_cf or f'{low}.exe' in target_names_cf


def _collect_proc_endpoints(
    proc: psutil.Process,
    *,
    vpn_local_ip: str | None = None,
    include_web_ports: bool = False,
    use_udp_sniffer: bool = True,
) -> list[dict[str, Any]]:
    """Collect public IPv4 UDP/TCP remote endpoints for a single running process."""
    try:
        conns = proc.net_connections(kind='inet')
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
        return []

    non_web: list[dict[str, Any]] = []
    web: list[dict[str, Any]] = []
    unconnected_udp_ports: set[int] = set()
    seen: set[tuple[str, str, int]] = set()
    for c in conns:
        raddr = getattr(c, 'raddr', None)
        if not raddr or not getattr(raddr, 'ip', None):
            if c.type == socket.SOCK_DGRAM:
                laddr = getattr(c, 'laddr', None)
                lport = int(getattr(laddr, 'port', 0) or 0) if laddr else 0
                if lport > 0:
                    unconnected_udp_ports.add(lport)
            continue
        rip = str(raddr.ip)
        rport = int(getattr(raddr, 'port', 0) or 0)
        if not is_public_ipv4(rip) or rport <= 0:
            continue
        is_udp = c.type == socket.SOCK_DGRAM
        if not is_udp and getattr(c, 'status', '') not in (psutil.CONN_ESTABLISHED, 'ESTABLISHED', ''):
            continue
        proto = 'UDP' if is_udp else 'TCP'
        key = (proto, rip, rport)
        if key in seen:
            continue
        seen.add(key)
        laddr = getattr(c, 'laddr', None)
        lip = str(laddr.ip) if laddr and getattr(laddr, 'ip', None) else ''
        entry = {
            'proto': proto,
            'remote_ip': rip,
            'remote_port': rport,
            'local_ip': lip,
            'routed_via_vpn': bool(vpn_local_ip and lip == vpn_local_ip),
        }
        if rport in _NON_MATCH_PORTS:
            web.append(entry)
        else:
            non_web.append(entry)

    if use_udp_sniffer and unconnected_udp_ports and not non_web:
        try:
            flows = gf.default_udp_sniffer().query_ports(
                unconnected_udp_ports,
                min_packets=8,
                min_bytes=400,
                max_age_sec=4.5,
            )
            for f in flows:
                key = ('UDP', f.remote_ip, f.remote_port)
                if key in seen:
                    continue
                seen.add(key)
                non_web.append({
                    'proto': 'UDP',
                    'remote_ip': f.remote_ip,
                    'remote_port': f.remote_port,
                    'local_ip': f.local_ip,
                    'routed_via_vpn': bool(vpn_local_ip and f.local_ip == vpn_local_ip),
                })
        except Exception:
            pass

    # Prefer UDP non-web, then TCP non-web, and optionally include web ports (443/8443/etc.)
    non_web.sort(key=lambda e: (e['proto'] != 'UDP', e['remote_ip'], e['remote_port']))
    if include_web_ports:
        web.sort(key=lambda e: (e['proto'] != 'UDP', e['remote_ip'], e['remote_port']))
        return non_web + web
    return non_web if non_web else web


def list_running_applications(limit: int = 80) -> list[dict[str, Any]]:
    """List running user/game applications sorted by game relevance and active public sockets."""
    by_proc: dict[str, dict[str, Any]] = {}
    try:
        iterator = psutil.process_iter(['pid', 'name', 'exe'])
    except OSError:
        return []

    for proc in iterator:
        try:
            info = proc.info or {}
            name = str(info.get('name') or '').strip()
            pid = int(info.get('pid') or 0)
            exe = str(info.get('exe') or '').strip()
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError, ValueError):
            continue
        if not name or pid <= 0:
            continue
        low = name.lower()
        if low in _SYSTEM_EXCLUDED_PROCS:
            continue

        display, is_game = _friendly_app_name(name)
        eps = _collect_proc_endpoints(proc, include_web_ports=True, use_udp_sniffer=False)
        non_web_count = sum(1 for e in eps if e['remote_port'] not in _NON_MATCH_PORTS)
        rec = by_proc.get(low)
        if rec is None:
            by_proc[low] = {
                'process': name,
                'display_name': display,
                'pid': pid,
                'exe': exe,
                'is_game': is_game,
                'active_sockets': len(eps),
                'game_sockets': non_web_count,
                'remote_ips': list(dict.fromkeys(e['remote_ip'] for e in eps))[:4],
            }
        else:
            rec['active_sockets'] += len(eps)
            rec['game_sockets'] += non_web_count
            if not rec['exe'] and exe:
                rec['exe'] = exe
            for e in eps:
                if e['remote_ip'] not in rec['remote_ips'] and len(rec['remote_ips']) < 4:
                    rec['remote_ips'].append(e['remote_ip'])

    rows = list(by_proc.values())
    rows.sort(key=lambda r: (
        not r['is_game'],
        r['game_sockets'] == 0,
        r['active_sockets'] == 0,
        -r['game_sockets'],
        -r['active_sockets'],
        r['display_name'].casefold(),
    ))
    return rows[:max(1, min(200, int(limit)))]


def get_process_public_endpoints(
    process_names: list[str],
    vpn_local_ip: str | None = None,
    *,
    include_web_ports: bool = True,
) -> list[dict[str, Any]]:
    """Return active public IPv4 endpoints for explicitly selected application executable names."""
    clean_names = [sanitize_process_name(n) for n in (process_names or [])]
    targets_cf = {n.lower() for n in clean_names if n}
    if not targets_cf:
        return []

    by_proc: dict[str, dict[str, Any]] = {}
    try:
        iterator = psutil.process_iter(['pid', 'name'])
    except OSError:
        return []

    for proc in iterator:
        try:
            info = proc.info or {}
            name = str(info.get('name') or '').strip()
            pid = int(info.get('pid') or 0)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError, ValueError):
            continue
        if not name or not _matches_process_name(name, targets_cf):
            continue

        eps = _collect_proc_endpoints(proc, vpn_local_ip=vpn_local_ip, include_web_ports=include_web_ports)
        low = name.lower()
        display, _is_game = _friendly_app_name(name)
        existing = by_proc.get(low)
        if existing is None:
            by_proc[low] = {
                'game': display,
                'vendor': 'Selected App',
                'process': name,
                'pid': pid,
                'endpoints': eps,
                'selected_app': True,
            }
        else:
            seen = {(e['proto'], e['remote_ip'], e['remote_port']) for e in existing['endpoints']}
            for e in eps:
                k = (e['proto'], e['remote_ip'], e['remote_port'])
                if k not in seen:
                    existing['endpoints'].append(e)
                    seen.add(k)

    return list(by_proc.values())


def detect_match_for_process(process_name: str) -> tuple[DetectedMatch | None, bool]:
    """Watch a specific user-chosen application for an active public server connection.

    Returns (DetectedMatch | None, is_process_running).
    """
    clean = sanitize_process_name(process_name)
    if not clean:
        return None, False
    targets_cf = {clean.lower()}
    display, _is_game = _friendly_app_name(clean)
    found_running = False

    # 0. If a bespoke game adapter recognizes this process (e.g., VALORANT ShooterGame.log or LoL cmdline),
    # prefer its authoritative match server over raw socket fallback (avoids XMPP/chat ports).
    try:
        snap = gf.ProcessSnapshot.capture(psutil_mod=psutil)
        for sess in gf.default_framework().scan(snap):
            if _matches_process_name(sess.process, targets_cf):
                found_running = True
                if sess.has_match_server() and sess.server_ip:
                    return (
                        DetectedMatch(
                            game=sess.game_name,
                            vendor=sess.vendor,
                            process=sess.process,
                            pid=sess.pid,
                            remote_ip=sess.server_ip,
                            remote_port=int(sess.server_port or 0),
                            proto=sess.proto,
                            platform_id=sess.region_hint,
                            game_id=sess.game_id,
                            map_name=sess.map_name,
                            source=sess.source,
                            _session=sess,
                        ),
                        True,
                    )
    except Exception:
        pass

    try:
        iterator = psutil.process_iter(['pid', 'name'])
    except OSError:
        return None, False

    for proc in iterator:
        try:
            info = proc.info or {}
            name = str(info.get('name') or '').strip()
            pid = int(info.get('pid') or 0)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError, ValueError):
            continue
        if not name or not _matches_process_name(name, targets_cf):
            continue
        found_running = True

        # 1. Check command line IP:port (useful for games like LoL that use unconnected UDP sockets)
        cmd_ip, cmd_port, platform_id = extract_lol_cmdline_info(proc)
        if cmd_ip:
            return (
                DetectedMatch(
                    game=display,
                    vendor='Selected App',
                    process=name,
                    pid=pid,
                    remote_ip=cmd_ip,
                    remote_port=int(cmd_port or 0),
                    proto='CMDLINE',
                    platform_id=platform_id,
                    source='manual_app',
                ),
                True,
            )

        # 2. Check active public IPv4 UDP/TCP endpoints (non-web preferred, fallback to any public endpoint)
        eps = _collect_proc_endpoints(proc, include_web_ports=False)
        if eps:
            ep = eps[0]
            return (
                DetectedMatch(
                    game=display,
                    vendor='Selected App',
                    process=name,
                    pid=pid,
                    remote_ip=ep['remote_ip'],
                    remote_port=int(ep['remote_port']),
                    proto=ep['proto'],
                    source='manual_app',
                ),
                True,
            )

    return None, found_running


# ---------------------------------------------------------------------------
# Custom Target Parsing, Validation, Resolution, and Probing
# ---------------------------------------------------------------------------

def parse_target_address(raw: str) -> tuple[str, int | None, bool]:
    """Parse a user-provided target address (IPv4, IPv4:port, hostname, or hostname:port).

    Returns (host_or_ip, port_or_none, is_ipv4_literal).
    Raises ValueError if invalid or non-public.
    """
    text = (raw or '').strip()
    if not text:
        raise ValueError('Enter a target IP address or hostname.')
    if '://' in text or '/' in text or ' ' in text or '\t' in text:
        raise ValueError('Enter only an IPv4 address or hostname (optional :port).')

    host = text
    port: int | None = None
    if ':' in text:
        if text.count(':') > 1:
            raise ValueError('IPv6 is not supported. Use IPv4 or a hostname.')
        host_part, port_part = text.rsplit(':', 1)
        host = host_part.strip()
        if not port_part.isdigit():
            raise ValueError('Invalid port number.')
        port = int(port_part)
        if not (1 <= port <= 65535):
            raise ValueError('Port must be between 1 and 65535.')

    if not host:
        raise ValueError('Enter a target IP address or hostname.')

    if _IPV4_RE.fullmatch(host):
        try:
            addr = ipaddress.IPv4Address(host)
        except ValueError as exc:
            raise ValueError('Invalid IPv4 address.') from exc
        if not is_public_ipv4(str(addr)):
            raise ValueError('Only public IPv4 addresses are allowed.')
        return str(addr), port, True

    if len(host) > 253 or not _HOSTNAME_RE.fullmatch(host) or '.' not in host:
        raise ValueError('Enter a valid public IPv4 address or domain name.')
    return host.lower(), port, False


def resolve_target_ipv4(address: str) -> tuple[str, int | None]:
    """Resolve a validated target address (IPv4 or hostname, optional :port) to (public_ipv4, port)."""
    host, port, is_ip = parse_target_address(address)
    if is_ip:
        return host, port
    try:
        infos = socket.getaddrinfo(host, port or 443, socket.AF_INET)
    except OSError as exc:
        raise ValueError(f'Could not resolve hostname: {host}') from exc
    for _fam, _st, _pr, _cn, sockaddr in infos:
        ip = sockaddr[0]
        if is_public_ipv4(ip):
            return ip, port
    raise ValueError(f'No public IPv4 address found for: {host}')


def probe_tcp_once(
    ip: str,
    port: int,
    timeout: float = 0.9,
    *,
    source_ip: str | None = None,
    if_index: int | None = None,
) -> float | None:
    """Measure a single TCP connect RTT in ms, optionally bound to a specific interface/IP."""
    start = time.perf_counter()
    try:
        if source_ip or if_index is not None:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(timeout)
                if if_index is not None and WINDOWS:
                    try:
                        sock.setsockopt(socket.IPPROTO_IP, 31, struct.pack('!I', int(if_index)))
                    except OSError:
                        pass
                if source_ip:
                    sock.bind((source_ip, 0))
                sock.connect((ip, int(port)))
                elapsed = (time.perf_counter() - start) * 1000.0
                return round(max(0.1, elapsed), 1)
        with socket.create_connection((ip, int(port)), timeout=timeout):
            elapsed = (time.perf_counter() - start) * 1000.0
            return round(max(0.1, elapsed), 1)
    except OSError:
        return None


def probe_icmp_once(
    ip: str,
    cancel: threading.Event,
    timeout: float = 0.9,
    *,
    source_ip: str | None = None,
) -> float | None:
    """Fast single-packet ICMP ping (native Win32 IcmpSendEcho/IcmpSendEcho2Ex on Windows)."""
    if cancel.is_set():
        raise InterruptedError('Cancelled')
    if WINDOWS:
        rtt = scanner.win32_icmp_ping(ip, timeout_ms=int(timeout * 1000), source_ip=source_ip)
        return round(rtt, 1) if rtt is not None else None
    ok, rtt = riot_ping._ping_once(ip, cancel)
    return round(rtt, 1) if (ok and rtt is not None) else None


def measure_custom_target(
    ip: str,
    probe_type: str,
    cancel: threading.Event,
    *,
    port: int | None = None,
    count: int = 6,
    on_sample: Callable[[str, int, float | None], None] | None = None,
    name: str = 'custom',
    source_ip: str | None = None,
    if_index: int | None = None,
) -> probes.Stats:
    """Measure latency to a resolved IPv4 using 'udp_gamelift', 'icmp', or 'tcp'."""
    if cancel.is_set():
        raise InterruptedError('Cancelled')
    if probe_type == 'udp_gamelift':
        try:
            return probes.measure(
                {name: ip},
                cancel,
                count,
                on_sample=on_sample,
                source_ip=source_ip,
                if_index=if_index,
            )[name]
        except TypeError:
            return probes.measure({name: ip}, cancel, count)[name]

    sent = 0
    samples: list[float] = []
    tcp_port = int(port or 443)
    interval = 0.25

    for seq in range(count):
        if cancel.is_set():
            raise InterruptedError('Cancelled')
        start = time.perf_counter()
        sent += 1
        rtt: float | None = None
        if probe_type == 'tcp':
            rtt = probe_tcp_once(ip, tcp_port, timeout=0.9, source_ip=source_ip, if_index=if_index)
        else:
            rtt = probe_icmp_once(ip, cancel, timeout=0.9, source_ip=source_ip)

        if rtt is not None:
            samples.append(rtt)
        if on_sample is not None:
            try:
                on_sample(name, seq, round(rtt, 1) if rtt is not None else None)
            except Exception:
                pass
        if seq + 1 < count:
            wait_for = (start + interval) - time.perf_counter()
            if wait_for > 0 and cancel.wait(wait_for):
                raise InterruptedError('Cancelled')

    if cancel.is_set():
        raise InterruptedError('Cancelled')
    return probes.Stats(sent=sent, samples=tuple(samples))
