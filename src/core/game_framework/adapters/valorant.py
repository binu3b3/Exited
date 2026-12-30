"""VALORANT game adapter: parses ShooterGame.log state transitions, travel IP, shard & GamePod."""
from __future__ import annotations

from pathlib import Path
import re

from .. import geo
from ..models import GameAdapter, GameSession, MatchPhase, ServerLocation
from ..signals import ProcessSnapshot, is_public_ipv4, local_appdata, pick_best_game_socket, read_log_tail

_TRAVEL_RE = re.compile(
    r'LogTravelManager:\s*Beginning travel to\s+(\d{1,3}(?:\.\d{1,3}){3}):(\d{2,5})',
    re.IGNORECASE,
)
_LOOPSTATE_RE = re.compile(
    r'Loopstate changed from\s+\w+\s+to\s+(MENUS|PREGAME|INGAME)',
    re.IGNORECASE,
)
_FLOW_STATE_RE = re.compile(
    r'LogGameFlowStateManager:.*?(?:Broadcasting state changed to\s+|Transitioning from\s+\w+\s+to\s+|new state:\s*)(MainMenu|TransitionToMainMenu|Pregame|TransitionToPregame|TransitionToInGame|InGame)\b',
    re.IGNORECASE,
)
_MAP_RE = re.compile(r'\[Map Name:\s*([A-Za-z0-9_\- ]+?)\s*\|')
_SHARD_RE = re.compile(
    r'https://(?:glz-[a-z0-9-]+|pd|shared)\.([a-z]{2,5})\.a\.pvp\.net',
    re.IGNORECASE,
)
# Matches ONLY the player's actually selected preferredgamepods (NOT the full alphabetical ping list!)
_PREFERRED_PODS_RE = re.compile(r'preferredgamepods=([a-z0-9.,_-]+)', re.IGNORECASE)
# Matches explicit match/gamepod assignment fields (not query-string ping lists like `pod=53&`)
_EXPLICIT_GAMEPOD_RE = re.compile(
    r'(?:GamePodID|GamePod|MatchPod)[\s:= "\']+(aresriot\.[a-z0-9._-]+gp-[a-z0-9-]+)',
    re.IGNORECASE,
)

# Explicit VALORANT GamePod city keywords -> (city, country, cc, lat, lon, primary, relays, beacon)
_GAMEPOD_LOCATIONS: dict[str, tuple[str, str, str, float, float, tuple[str, ...], tuple[str, ...], str]] = {
    'oregon': ('Oregon', 'United States', 'us', 45.5152, -122.6784, ('Seattle', 'Vancouver'), ('San Francisco', 'Los Angeles'), 'Oregon'),
    'usw2': ('Oregon', 'United States', 'us', 45.5152, -122.6784, ('Seattle', 'Vancouver'), ('San Francisco', 'Los Angeles'), 'Oregon'),
    'norcal': ('N. California', 'United States', 'us', 37.3382, -121.8863, ('San Francisco', 'Los Angeles'), ('Seattle', 'Vancouver'), 'N. California'),
    'sanjose': ('N. California', 'United States', 'us', 37.3382, -121.8863, ('San Francisco', 'Los Angeles'), ('Seattle', 'Vancouver'), 'N. California'),
    'california': ('N. California', 'United States', 'us', 37.3382, -121.8863, ('San Francisco', 'Los Angeles'), ('Seattle', 'Vancouver'), 'N. California'),
    'usw1': ('N. California', 'United States', 'us', 37.3382, -121.8863, ('San Francisco', 'Los Angeles'), ('Seattle', 'Vancouver'), 'N. California'),
    'losangeles': ('Los Angeles', 'United States', 'us', 34.0522, -118.2437, ('Los Angeles', 'San Francisco'), ('Phoenix', 'Seattle'), 'Los Angeles'),
    'illinois': ('Chicago', 'United States', 'us', 41.8781, -87.6298, ('Chicago',), ('Toronto', 'Dallas', 'Seattle', 'Vancouver'), 'Chicago'),
    'chicago': ('Chicago', 'United States', 'us', 41.8781, -87.6298, ('Chicago',), ('Toronto', 'Dallas', 'Seattle', 'Vancouver'), 'Chicago'),
    'texas': ('Dallas', 'United States', 'us', 32.7767, -96.7970, ('Dallas',), ('Chicago', 'Atlanta', 'Phoenix'), 'Chicago'),
    'dallas': ('Dallas', 'United States', 'us', 32.7767, -96.7970, ('Dallas',), ('Chicago', 'Atlanta', 'Phoenix'), 'Chicago'),
    'atlanta': ('Atlanta', 'United States', 'us', 33.7490, -84.3880, ('Atlanta',), ('Dallas', 'New York', 'Chicago', 'Miami'), 'Chicago'),
    'georgia': ('Atlanta', 'United States', 'us', 33.7490, -84.3880, ('Atlanta',), ('Dallas', 'New York', 'Chicago', 'Miami'), 'Chicago'),
    'virginia': ('New York', 'United States', 'us', 39.0438, -77.4874, ('New York', 'Atlanta'), ('Toronto', 'Chicago'), 'Chicago'),
    'ashburn': ('New York', 'United States', 'us', 39.0438, -77.4874, ('New York', 'Atlanta'), ('Toronto', 'Chicago'), 'Chicago'),
    'miami': ('Miami', 'United States', 'us', 25.7617, -80.1918, ('Miami', 'Atlanta'), ('Dallas', 'New York'), 'Chicago'),
    'tokyo': ('Tokyo', 'Japan', 'jp', 35.6762, 139.6503, ('Tokyo', 'Osaka'), ('Seattle', 'Vancouver', 'Seoul'), 'Tokyo'),
    'osaka': ('Osaka', 'Japan', 'jp', 34.6937, 135.5023, ('Osaka', 'Tokyo'), ('Seoul', 'Seattle'), 'Osaka'),
    'seoul': ('Seoul', 'South Korea', 'kr', 37.5665, 126.9780, ('Seoul',), ('Tokyo', 'Osaka', 'Taipei', 'Seattle'), 'Seoul'),
    'singapore': ('Singapore', 'Singapore', 'sg', 1.3521, 103.8198, ('Singapore',), ('Hong Kong', 'Tokyo', 'Taipei'), 'Singapore'),
    'hongkong': ('Hong Kong', 'Hong Kong', 'hk', 22.3193, 114.1694, ('Hong Kong',), ('Taipei', 'Tokyo', 'Singapore'), 'Hong Kong'),
    'sydney': ('Sydney', 'Australia', 'au', -33.8688, 151.2093, ('Sydney',), ('Melbourne', 'Auckland', 'Singapore'), 'Sydney'),
    'mumbai': ('Singapore', 'Singapore', 'sg', 19.0760, 72.8777, ('Singapore',), ('Hong Kong', 'Frankfurt'), 'Singapore'),
    'frankfurt': ('Frankfurt', 'Germany', 'de', 50.1109, 8.6821, ('Frankfurt',), ('Amsterdam', 'London', 'Paris'), 'Frankfurt'),
    'london': ('London', 'United Kingdom', 'gb', 51.5074, -0.1278, ('London',), ('Amsterdam', 'Frankfurt', 'Paris'), 'London'),
    'paris': ('Paris', 'France', 'fr', 48.8566, 2.3522, ('Paris', 'Frankfurt'), ('London', 'Amsterdam'), 'Frankfurt'),
    'stockholm': ('Stockholm', 'Sweden', 'se', 59.3293, 18.0686, ('Stockholm',), ('Frankfurt', 'Amsterdam', 'Warsaw'), 'Frankfurt'),
    'warsaw': ('Warsaw', 'Poland', 'pl', 52.2297, 21.0122, ('Warsaw', 'Frankfurt'), ('Amsterdam', 'Stockholm'), 'Frankfurt'),
    'madrid': ('Madrid', 'Spain', 'es', 40.4168, -3.7038, ('Madrid', 'Paris'), ('London', 'Frankfurt'), 'London'),
    'istanbul': ('Frankfurt', 'Germany', 'de', 41.0082, 28.9784, ('Frankfurt',), ('Warsaw', 'Amsterdam'), 'Frankfurt'),
    'saopaulo': ('Sao Paulo', 'Brazil', 'br', -23.5505, -46.6333, ('Sao Paulo',), ('Miami', 'Dallas'), 'Chicago'),
    'santiago': ('Sao Paulo', 'Brazil', 'br', -33.4489, -70.6693, ('Sao Paulo', 'Miami'), ('Dallas', 'Los Angeles'), 'Los Angeles'),
    'mexico': ('Dallas', 'United States', 'us', 19.4326, -99.1332, ('Dallas', 'Phoenix'), ('Los Angeles', 'Miami'), 'Los Angeles'),
}

# Fallback Riot VALORANT shard mapping when no specific GamePod string appears in ShooterGame.log
_SHARD_DEFAULTS: dict[str, str] = {
    'kr': 'seoul',
    'eu': 'frankfurt',
    'br': 'saopaulo',
    'ap': 'tokyo',
    'na': 'oregon',
    'latam': 'texas',
}


def default_valorant_log_path() -> Path:
    return local_appdata() / 'VALORANT' / 'Saved' / 'Logs' / 'ShooterGame.log'


def _read_valorant_log_sections(path: Path) -> str:
    """Read both the header (Party_FetchPlayer / preferredgamepods) and tail (live match state) of ShooterGame.log."""
    try:
        if not path.is_file():
            return ''
        size = path.stat().st_size
        head_bytes = 196_608
        tail_bytes = 262_144
        with open(path, 'rb') as fh:
            if size <= head_bytes + tail_bytes:
                raw = fh.read()
                return raw.decode('utf-8', errors='replace')
            head = fh.read(head_bytes)
            fh.seek(size - tail_bytes)
            tail = fh.read(tail_bytes)
        return head.decode('utf-8', errors='replace') + '\n' + tail.decode('utf-8', errors='replace')
    except OSError:
        return ''


def parse_valorant_log(text: str) -> dict[str, str | int | MatchPhase | None]:
    """Parse ShooterGame.log into live VALORANT phase, server IP/port, map, shard, and preferred/active pod."""
    phase = MatchPhase.LOBBY
    server_ip: str | None = None
    server_port: int | None = None
    map_name: str | None = None
    shard: str | None = None
    explicit_pod: str | None = None
    preferred_pods: list[str] = []

    for line in text.splitlines():
        sm = _SHARD_RE.search(line)
        if sm:
            shard = sm.group(1).lower()

        pm = _PREFERRED_PODS_RE.search(line)
        if pm:
            pods = [p.strip().lower() for p in pm.group(1).split(',') if 'aresriot.' in p.lower()]
            if pods:
                preferred_pods = pods

        em = _EXPLICIT_GAMEPOD_RE.search(line)
        if em:
            explicit_pod = em.group(1).lower()

        lm = _LOOPSTATE_RE.search(line)
        if lm:
            st = lm.group(1).upper()
            if st == 'MENUS':
                phase = MatchPhase.LOBBY
                server_ip = None
                server_port = None
                map_name = None
                explicit_pod = None
            elif st == 'PREGAME':
                phase = MatchPhase.PREGAME
                server_ip = None
                server_port = None
                explicit_pod = None
            elif st == 'INGAME':
                phase = MatchPhase.IN_MATCH

        fm = _FLOW_STATE_RE.search(line)
        if fm:
            fst = fm.group(1).lower()
            if 'mainmenu' in fst:
                phase = MatchPhase.LOBBY
                server_ip = None
                server_port = None
                map_name = None
                explicit_pod = None
            elif 'pregame' in fst:
                phase = MatchPhase.PREGAME
                server_ip = None
                server_port = None
                explicit_pod = None
            elif 'ingame' in fst:
                phase = MatchPhase.IN_MATCH

        tm = _TRAVEL_RE.search(line)
        if tm:
            cand_ip, cand_port = tm.group(1), int(tm.group(2))
            if is_public_ipv4(cand_ip) and 1 <= cand_port <= 65535:
                server_ip = cand_ip
                server_port = cand_port
                phase = MatchPhase.IN_MATCH

        mm = _MAP_RE.search(line)
        if mm:
            m_val = mm.group(1).strip()
            if m_val and 'mainmenu' not in m_val.lower():
                map_name = m_val

    gamepod = explicit_pod or (','.join(preferred_pods) if preferred_pods else None)
    return {
        'phase': phase,
        'server_ip': server_ip,
        'server_port': server_port,
        'map_name': map_name,
        'shard': shard,
        'gamepod': gamepod,
    }


class ValorantAdapter(GameAdapter):
    """Detects VALORANT lobby, agent select, active match IP/port, and match-end via ShooterGame.log."""

    game_id = 'valorant'
    display_name = 'VALORANT'
    vendor = 'Riot Games'
    priority = 100
    process_names = frozenset({'valorant-win64-shipping.exe'})
    lobby_process_names = frozenset({'valorant.exe'})

    def __init__(self, log_path: Path | None = None):
        self._log_path = log_path

    def _get_log_path(self) -> Path:
        return self._log_path if self._log_path is not None else default_valorant_log_path()

    def detect(self, snapshot: ProcessSnapshot) -> GameSession | None:
        procs = snapshot.find_by_names(self.process_names)
        if not procs:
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
                    source='valorant_process',
                    confidence=0.95,
                )
            return None

        proc = procs[0]
        log_text = _read_valorant_log_sections(self._get_log_path())
        parsed = parse_valorant_log(log_text) if log_text else None
        region_hint = str(parsed['gamepod'] or parsed['shard'] or '') or None if parsed else None
        map_name = str(parsed['map_name']) if (parsed and parsed['map_name']) else None

        # 1. Primary authoritative VALORANT signal: ShooterGame.log (LogTravelManager UDP match IP).
        # Must run BEFORE socket inspection so Riot XMPP chat (TCP 5223) or API sockets never hijack detection!
        if parsed is not None:
            phase = parsed['phase']
            if phase == MatchPhase.IN_MATCH and parsed['server_ip']:
                return GameSession(
                    game_id=self.game_id,
                    game_name=self.display_name,
                    vendor=self.vendor,
                    process=proc.name,
                    pid=proc.pid,
                    phase=MatchPhase.IN_MATCH,
                    server_ip=str(parsed['server_ip']),
                    server_port=int(parsed['server_port'] or 7777),
                    proto='UDP',
                    region_hint=region_hint,
                    map_name=map_name,
                    source='valorant_log',
                    confidence=0.99,
                )

        # 2. Fallback: connected non-web UDP gameplay socket only (VALORANT gameplay is strictly UDP, never TCP!)
        ep = pick_best_game_socket(snapshot.sockets(proc.pid), prefer_udp=True, allow_tcp=False)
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
                region_hint=region_hint,
                map_name=map_name,
                source='socket',
                confidence=0.95,
            )

        if parsed is not None and parsed['phase'] in (MatchPhase.LOBBY, MatchPhase.PREGAME):
            return GameSession(
                game_id=self.game_id,
                game_name=self.display_name,
                vendor=self.vendor,
                process=proc.name,
                pid=proc.pid,
                phase=parsed['phase'],
                region_hint=region_hint,
                source='valorant_log',
                confidence=0.95,
            )

        return GameSession(
            game_id=self.game_id,
            game_name=self.display_name,
            vendor=self.vendor,
            process=proc.name,
            pid=proc.pid,
            phase=MatchPhase.LOBBY,
            source='valorant_process',
            confidence=0.85,
        )

    def is_session_active(self, session: GameSession, snapshot: ProcessSnapshot) -> bool:
        """VALORANT stays open after a match ends; end session once ShooterGame.log returns to MainMenu."""
        if not snapshot.has_pid(session.pid):
            return False
        log_text = read_log_tail(self._get_log_path())
        if not log_text:
            return True
        parsed = parse_valorant_log(log_text)
        return parsed['phase'] == MatchPhase.IN_MATCH

    def resolve_location(self, session: GameSession) -> ServerLocation | None:
        hint = (session.region_hint or '').lower()
        ip = session.server_ip or ''

        # 1. Exact GamePod or preferredgamepods match (may be comma-separated e.g. norcal-1,oregon-1)
        if hint:
            pod_tokens = [p.strip() for p in hint.split(',') if p.strip()]
            matched_specs = []
            for token in pod_tokens:
                for key, spec in _GAMEPOD_LOCATIONS.items():
                    if key in token:
                        matched_specs.append(spec)
                        break
            if matched_specs:
                city, country, cc, lat, lon, primary, relays, beacon = matched_specs[0]
                # If player checked multiple preferred pods (e.g. N. California + Oregon), include
                # both hubs in primary_cities so the scanner evaluates servers near all of them!
                merged_primary: list[str] = list(primary)
                for extra in matched_specs[1:]:
                    for c in extra[5]:
                        if c not in merged_primary:
                            merged_primary.append(c)
                return geo.location_from_coords(
                    ip, city, country, cc, lat, lon,
                    isp=self.vendor,
                    source='gamepod',
                    primary_cities=tuple(merged_primary),
                    relay_cities=relays,
                    nearest_beacon=beacon,
                )

        # 2. If IP is a non-Riot-HQ prefix, try standard GeoIP unless it's Riot AS6507 LA false-positive
        if ip:
            loc = geo.geolocate_ip(ip)
            if loc is not None and not (loc.city == 'Los Angeles' and 'riot' in loc.isp.lower()):
                # Riot's Australian AP datacenter is in Sydney; commercial GeoIP often maps AU Riot
                # ranges to generic country centroid towns (e.g. Dublin / Adelaide Plains, SA).
                if loc.cc == 'au' and 'riot' in loc.isp.lower():
                    city, country, cc, lat, lon, primary, relays, beacon = _GAMEPOD_LOCATIONS['sydney']
                    return geo.location_from_coords(
                        ip, city, country, cc, lat, lon,
                        isp=self.vendor,
                        source='geoip_riot_au',
                        primary_cities=primary,
                        relay_cities=relays,
                        nearest_beacon=beacon,
                    )
                return loc

        # 3. Shard default (kr -> Seoul, eu -> Frankfurt, ap -> Tokyo, na -> Oregon)
        if hint in _SHARD_DEFAULTS:
            spec = _GAMEPOD_LOCATIONS[_SHARD_DEFAULTS[hint]]
            city, country, cc, lat, lon, primary, relays, beacon = spec
            return geo.location_from_coords(
                ip, city, country, cc, lat, lon,
                isp=self.vendor,
                source='shard_default',
                primary_cities=primary,
                relay_cities=relays,
                nearest_beacon=beacon,
            )
        return None
