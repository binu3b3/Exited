"""League of Legends adapter: detects lobby vs match via cmdline, PlatformID, and UDP sockets."""
from __future__ import annotations

import re

from .. import geo
from ..models import GameAdapter, GameSession, MatchPhase, ServerLocation
from ..signals import NON_MATCH_PORTS, ProcessSnapshot, is_public_ipv4, pick_best_game_socket

_CMDLINE_IP_PORT_RE = re.compile(
    r'(?<![0-9.])(\d{1,3}(?:\.\d{1,3}){3})[\s:]+(\d{2,5})(?![0-9])'
)
_CMDLINE_PLATFORM_RE = re.compile(r'-PlatformID=([A-Za-z0-9_]+)', re.IGNORECASE)
_CMDLINE_REGION_RE = re.compile(r'-Region=([A-Za-z0-9_]+)', re.IGNORECASE)

# Authoritative physical datacenter locations for Riot LoL PlatformIDs / Regions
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


def parse_lol_cmdline(args: list[str]) -> tuple[str | None, int | None, str | None]:
    """Extract (match_ip, match_port, platform_id) from League of Legends.exe arguments."""
    joined = ' '.join(args)
    ip_found: str | None = None
    port_found: int | None = None
    for match in _CMDLINE_IP_PORT_RE.finditer(joined):
        ip_str, port_str = match.group(1), match.group(2)
        port = int(port_str)
        if is_public_ipv4(ip_str) and 1 <= port <= 65535 and port not in NON_MATCH_PORTS:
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


class LeagueOfLegendsAdapter(GameAdapter):
    """Detects LoL client/champ-select (lobby) and active match server after champ select ends."""

    game_id = 'lol'
    display_name = 'League of Legends'
    vendor = 'Riot Games'
    priority = 100
    process_names = frozenset({'league of legends.exe'})
    lobby_process_names = frozenset({'leagueclient.exe', 'leagueclientux.exe'})

    def detect(self, snapshot: ProcessSnapshot) -> GameSession | None:
        match_procs = snapshot.find_by_names(self.process_names)
        if match_procs:
            proc = match_procs[0]
            cmd_ip, cmd_port, platform_id = parse_lol_cmdline(snapshot.cmdline(proc.pid))
            ep = pick_best_game_socket(snapshot.sockets(proc.pid), prefer_udp=True)
            if ep is not None:
                return GameSession(
                    game_id=self.game_id,
                    game_name=self.display_name,
                    vendor=self.vendor,
                    process=proc.name,
                    pid=proc.pid,
                    phase=MatchPhase.IN_MATCH,
                    server_ip=ep.remote_ip,
                    server_port=ep.remote_port,
                    proto=ep.proto,
                    region_hint=platform_id,
                    source='socket',
                    confidence=0.99,
                )
            if cmd_ip and cmd_port:
                return GameSession(
                    game_id=self.game_id,
                    game_name=self.display_name,
                    vendor=self.vendor,
                    process=proc.name,
                    pid=proc.pid,
                    phase=MatchPhase.IN_MATCH,
                    server_ip=cmd_ip,
                    server_port=cmd_port,
                    proto='CMDLINE',
                    region_hint=platform_id,
                    source='lol_cmdline',
                    confidence=0.99,
                )

        lobby_procs = snapshot.find_by_names(self.lobby_process_names)
        if lobby_procs:
            lp = lobby_procs[0]
            return GameSession(
                game_id=self.game_id,
                game_name=self.display_name,
                vendor=self.vendor,
                process=lp.name,
                pid=lp.pid,
                phase=MatchPhase.LOBBY,
                source='lol_client',
                confidence=0.9,
            )
        return None

    def resolve_location(self, session: GameSession) -> ServerLocation | None:
        if session.region_hint:
            spec = LOL_PLATFORM_GEO.get(session.region_hint.strip().upper())
            if spec is not None:
                city, country, cc, lat, lon, primary, relays, beacon = spec
                return geo.location_from_coords(
                    session.server_ip or '',
                    city, country, cc, lat, lon,
                    isp=self.vendor,
                    source='platform_map',
                    primary_cities=primary,
                    relay_cities=relays,
                    nearest_beacon=beacon,
                )
        return None
