"""Valve Steam Datagram Relay (SDR) game adapter for CS2, Dota 2, and Deadlock.

CS2 (`cs2.exe`), Dota 2 (`dota2.exe`), and Deadlock (`deadlock.exe`) communicate with Valve
SDR relays over unconnected UDP sockets (`raddr=()`), which standard socket tables hide.
This adapter combines:
  1. Live elevated UDP flow sniffing (`snapshot.udp_flows`) with sustained packet-rate filtering
     to cleanly distinguish Main Menu SDR ping probes from active 64-tick match traffic.
  2. Optional `console.log` parsing (when `-condebug` is enabled) for instant relay IP, POP code,
     map name, and MainMenu return detection.
  3. Authoritative Valve SDR geolocation via Valve's official `GetSDRConfig/v1` API (plus
     built-in POP coordinate fallback) so Valve `AS32590` IPs are NEVER mislocated to Bellevue
     or Luxembourg by generic GeoIP databases!
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import threading
import time
from typing import Any
import urllib.request

from .. import geo
from ..models import GameAdapter, GameSession, MatchPhase, ServerLocation, SocketEndpoint
from ..signals import ProcessSnapshot, is_public_ipv4, pick_best_game_socket, read_log_tail

_SDR_CONFIG_URL = 'https://api.steampowered.com/ISteamApps/GetSDRConfig/v1?appid=730'
_SDR_CACHE_TTL_SEC = 3600.0
_SDR_CACHE_LOCK = threading.Lock()
_SDR_CACHE: dict[str, Any] = {
    'fetched_at': 0.0,
    'by_ip': {},       # '146.66.152.36' -> (pop_code, desc, lat, lon)
    'by_prefix': {},   # '146.66.152.'   -> (pop_code, desc, lat, lon)
    'by_pop': {},      # 'seo'           -> (pop_code, desc, lat, lon)
    'pop_ips': {},     # 'seo'           -> ['146.66.152.36', ...]
}

# Built-in fallback Valve SDR POP coordinates (used offline or if GetSDRConfig fails)
VALVE_POP_LOCATIONS: dict[str, tuple[str, str, str, float, float, str]] = {
    'seo': ('Seoul', 'South Korea', 'kr', 37.56, 126.99, 'Seoul'),
    'tyo': ('Tokyo', 'Japan', 'jp', 35.68, 139.68, 'Tokyo'),
    'tok': ('Tokyo', 'Japan', 'jp', 35.68, 139.68, 'Tokyo'),
    'osa': ('Osaka', 'Japan', 'jp', 34.69, 135.50, 'Osaka'),
    'hkg': ('Hong Kong', 'Hong Kong', 'hk', 22.32, 114.17, 'Hong Kong'),
    'sgp': ('Singapore', 'Singapore', 'sg', 1.28, 103.83, 'Singapore'),
    'syd': ('Sydney', 'Australia', 'au', -33.86, 151.21, 'Sydney'),
    'sea': ('Seattle', 'United States', 'us', 47.61, -122.33, 'Oregon'),
    'lax': ('Los Angeles', 'United States', 'us', 34.05, -118.25, 'Los Angeles'),
    'sjc': ('N. California', 'United States', 'us', 37.34, -121.89, 'N. California'),
    'ord': ('Chicago', 'United States', 'us', 41.84, -87.69, 'Chicago'),
    'dfw': ('Dallas', 'United States', 'us', 32.78, -96.80, 'Chicago'),
    'atl': ('Atlanta', 'United States', 'us', 33.75, -84.39, 'Chicago'),
    'iad': ('New York', 'United States', 'us', 39.04, -77.49, 'Chicago'),
    'ewr': ('New York', 'United States', 'us', 40.71, -74.01, 'Chicago'),
    'fra': ('Frankfurt', 'Germany', 'de', 50.12, 8.68, 'Frankfurt'),
    'ams': ('Amsterdam', 'Netherlands', 'nl', 52.37, 4.90, 'Frankfurt'),
    'lhr': ('London', 'United Kingdom', 'gb', 51.51, -0.13, 'London'),
    'par': ('Paris', 'France', 'fr', 48.86, 2.35, 'Frankfurt'),
    'sto': ('Stockholm', 'Sweden', 'se', 59.33, 18.07, 'Frankfurt'),
    'waw': ('Warsaw', 'Poland', 'pl', 52.23, 21.01, 'Frankfurt'),
    'vie': ('Frankfurt', 'Austria', 'de', 48.21, 16.37, 'Frankfurt'),
    'mad': ('Madrid', 'Spain', 'es', 40.42, -3.70, 'London'),
    'gru': ('Sao Paulo', 'Brazil', 'br', -23.55, -46.63, 'Chicago'),
    'scl': ('Sao Paulo', 'Chile', 'br', -33.45, -70.67, 'Los Angeles'),
    'lim': ('Sao Paulo', 'Peru', 'br', -12.05, -77.04, 'Los Angeles'),
    'bom': ('Singapore', 'India', 'sg', 19.08, 72.88, 'Singapore'),
    'maa': ('Singapore', 'India', 'sg', 13.08, 80.27, 'Singapore'),
    'dxb': ('Frankfurt', 'United Arab Emirates', 'de', 25.20, 55.27, 'Frankfurt'),
}

# Patterns for Valve Source 2 `console.log` (when `-condebug` is enabled)
_SDR_RELAY_RE = re.compile(
    r'(?:relay|routed\s+via|primary\s+relay|front\s+router)[^0-9a-zA-Z]{0,6}([a-z]{3,4})#\d+\s*\((\d{1,3}(?:\.\d{1,3}){3}):(\d{2,5})\)',
    re.IGNORECASE,
)
_SDR_GENERIC_RELAY_RE = re.compile(
    r'\b([a-z]{3,4})#\d+\s*\((\d{1,3}(?:\.\d{1,3}){3}):(\d{2,5})\)',
    re.IGNORECASE,
)
_CS2_UI_STATE_RE = re.compile(
    r'ChangeGameUIState:\s*\w+\s*->\s*(CSGO_GAME_UI_STATE_\w+)',
    re.IGNORECASE,
)
_CS2_DISCONNECT_RE = re.compile(
    r'(?:Disconnecting from server|CL:\s*Disconnect|ChangeGameUIState:.*->\s*CSGO_GAME_UI_STATE_MAINMENU)',
    re.IGNORECASE,
)
_CS2_MAP_RE = re.compile(
    r'(?:Loading map\s+|HostStateRequest::Start.*?\bmap\s+)["\']?([a-z0-9_]+)["\']?',
    re.IGNORECASE,
)


def _country_from_desc(desc: str, fallback_cc: str = 'us') -> tuple[str, str]:
    """Parse 'Seoul (South Korea)' or 'Los Angeles (California)' into (city, country)."""
    clean = (desc or '').strip()
    if not clean:
        return '', fallback_cc.upper()
    m = re.match(r'^([^(]+?)\s*\(([^)]+)\)\s*$', clean)
    if m:
        city = m.group(1).strip()
        paren = m.group(2).strip()
        return city, paren
    return clean, clean


def load_valve_sdr_config(*, timeout: float = 3.0, force: bool = False) -> dict[str, Any]:
    """Fetch & cache Valve's official GetSDRConfig relay IP -> POP/coordinates mapping."""
    now = time.time()
    with _SDR_CACHE_LOCK:
        if not force and _SDR_CACHE['fetched_at'] > 0 and (now - _SDR_CACHE['fetched_at']) < _SDR_CACHE_TTL_SEC:
            return _SDR_CACHE

    req = urllib.request.Request(
        _SDR_CONFIG_URL,
        headers={'Accept': 'application/json', 'User-Agent': 'Exited/0.2'},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read(524_288).decode('utf-8', errors='replace'))
    except Exception:
        with _SDR_CACHE_LOCK:
            if _SDR_CACHE['fetched_at'] == 0.0:
                # Retry again in 60s instead of hammering every tick if offline
                _SDR_CACHE['fetched_at'] = now - _SDR_CACHE_TTL_SEC + 60.0
            return _SDR_CACHE

    pops = data.get('pops') if isinstance(data, dict) else None
    if not isinstance(pops, dict):
        return _SDR_CACHE

    by_ip: dict[str, tuple[str, str, float, float]] = {}
    by_prefix: dict[str, tuple[str, str, float, float]] = {}
    by_pop: dict[str, tuple[str, str, float, float]] = {}
    pop_ips: dict[str, list[str]] = {}

    for code_raw, pinfo in pops.items():
        if not isinstance(pinfo, dict):
            continue
        code = str(code_raw).strip().lower()
        geo_pair = pinfo.get('geo')
        if not isinstance(geo_pair, (list, tuple)) or len(geo_pair) != 2:
            continue
        try:
            lon, lat = float(geo_pair[0]), float(geo_pair[1])
        except (TypeError, ValueError):
            continue
        desc = str(pinfo.get('desc') or code.upper()).strip()
        entry = (code, desc, lat, lon)
        by_pop[code] = entry
        rel_list: list[str] = []
        for relay in (pinfo.get('relays') or ()):
            if not isinstance(relay, dict):
                continue
            rip = str(relay.get('ipv4') or '').strip()
            if not is_public_ipv4(rip):
                continue
            by_ip[rip] = entry
            if rip not in rel_list:
                rel_list.append(rip)
            parts = rip.split('.')
            if len(parts) == 4:
                by_prefix.setdefault(f'{parts[0]}.{parts[1]}.{parts[2]}.', entry)
        if rel_list:
            pop_ips[code] = rel_list

    with _SDR_CACHE_LOCK:
        _SDR_CACHE['fetched_at'] = now
        _SDR_CACHE['by_ip'] = by_ip
        _SDR_CACHE['by_prefix'] = by_prefix
        _SDR_CACHE['by_pop'] = by_pop
        _SDR_CACHE['pop_ips'] = pop_ips
        return _SDR_CACHE


def get_valve_pop_relay_ips(
    ip: str | None,
    pop_hint: str | None = None,
    *,
    fetch_remote: bool = True,
) -> list[str]:
    """Return all Valve SDR relay IPv4 addresses belonging to the same POP as `ip` / `pop_hint`."""
    ip_str = (ip or '').strip()
    pop_key = (pop_hint or '').strip().lower()
    if fetch_remote:
        cfg = load_valve_sdr_config()
    else:
        with _SDR_CACHE_LOCK:
            cfg = _SDR_CACHE

    code = pop_key
    if not code and ip_str:
        entry = cfg['by_ip'].get(ip_str)
        if entry is None:
            parts = ip_str.split('.')
            if len(parts) == 4:
                entry = cfg['by_prefix'].get(f'{parts[0]}.{parts[1]}.{parts[2]}.')
        if entry is not None:
            code = entry[0]

    ips = list(cfg.get('pop_ips', {}).get(code, ())) if code else []
    if ip_str and is_public_ipv4(ip_str) and ip_str not in ips:
        ips.insert(0, ip_str)
    return ips


def resolve_valve_sdr_location(
    ip: str | None,
    pop_hint: str | None = None,
    *,
    fetch_remote: bool = True,
) -> ServerLocation | None:
    """Resolve exact physical datacenter location for a Valve SDR IP or POP code."""
    ip_str = (ip or '').strip()
    pop_key = (pop_hint or '').strip().lower()

    # 1. Try live Valve GetSDRConfig database (exact relay IP -> /24 prefix -> POP code)
    if fetch_remote:
        cfg = load_valve_sdr_config()
    else:
        with _SDR_CACHE_LOCK:
            cfg = _SDR_CACHE

    entry = None
    if ip_str:
        entry = cfg['by_ip'].get(ip_str)
        if entry is None:
            parts = ip_str.split('.')
            if len(parts) == 4:
                entry = cfg['by_prefix'].get(f'{parts[0]}.{parts[1]}.{parts[2]}.')
    if entry is None and pop_key:
        entry = cfg['by_pop'].get(pop_key)

    if entry is not None:
        code, desc, lat, lon = entry
        if code in VALVE_POP_LOCATIONS:
            city, country, cc, _lat, _lon, beacon = VALVE_POP_LOCATIONS[code]
            return geo.location_from_coords(
                ip_str or '0.0.0.0',
                city,
                country,
                cc,
                lat,
                lon,
                isp=f'Valve SDR ({code.upper()})',
                source='valve_sdr',
                nearest_beacon=beacon,
            )
        city, country = _country_from_desc(desc)
        return geo.location_from_coords(
            ip_str or '0.0.0.0',
            city,
            country,
            'us',
            lat,
            lon,
            isp=f'Valve SDR ({code.upper()})',
            source='valve_sdr',
        )

    # 2. Fallback to built-in POP table if POP code is known
    if pop_key and pop_key in VALVE_POP_LOCATIONS:
        city, country, cc, lat, lon, beacon = VALVE_POP_LOCATIONS[pop_key]
        return geo.location_from_coords(
            ip_str or '0.0.0.0',
            city,
            country,
            cc,
            lat,
            lon,
            isp=f'Valve SDR ({pop_key.upper()})',
            source='valve_sdr',
            nearest_beacon=beacon,
        )

    return None


def parse_valve_console_log(text: str) -> dict[str, Any]:
    """Parse Source 2 `console.log` for active SDR relay IP, port, POP code, map, and UI phase."""
    phase = MatchPhase.LOBBY
    server_ip: str | None = None
    server_port: int | None = None
    pop_code: str | None = None
    map_name: str | None = None

    for line in text.splitlines():
        um = _CS2_UI_STATE_RE.search(line)
        if um:
            st = um.group(1).upper()
            if 'INGAME' in st or 'LOADINGSCREEN' in st:
                phase = MatchPhase.IN_MATCH
            elif 'MAINMENU' in st:
                phase = MatchPhase.LOBBY
                server_ip = None
                server_port = None
                pop_code = None
                map_name = None
            continue

        if _CS2_DISCONNECT_RE.search(line):
            phase = MatchPhase.LOBBY
            server_ip = None
            server_port = None
            pop_code = None
            map_name = None
            continue

        rm = _SDR_RELAY_RE.search(line) or _SDR_GENERIC_RELAY_RE.search(line)
        if rm:
            pcode, rip, rport_s = rm.group(1).lower(), rm.group(2), rm.group(3)
            rport = int(rport_s)
            if is_public_ipv4(rip) and 1 <= rport <= 65535:
                server_ip = rip
                server_port = rport
                pop_code = pcode
                phase = MatchPhase.IN_MATCH
            continue

        mm = _CS2_MAP_RE.search(line)
        if mm:
            cand = mm.group(1).strip()
            if cand and cand.lower() not in ('background', 'empty', 'ui'):
                map_name = cand

    return {
        'phase': phase,
        'server_ip': server_ip,
        'server_port': server_port,
        'pop_code': pop_code,
        'map_name': map_name,
    }


class ValveSDRAdapter(GameAdapter):
    """Dedicated adapter for Valve Source 2 / SDR games (Counter-Strike 2, Dota 2, Deadlock)."""

    priority = 95

    def __init__(
        self,
        *,
        game_id: str,
        display_name: str,
        process_names: frozenset[str],
        log_subdir: str = 'csgo',
        log_path: Path | None = None,
    ):
        self.game_id = game_id
        self.display_name = display_name
        self.vendor = 'Valve'
        self.process_names = process_names
        self._log_subdir = log_subdir
        self._explicit_log_path = log_path

    def _console_log_path(self, exe_path: str) -> Path | None:
        if self._explicit_log_path is not None:
            return self._explicit_log_path
        if not exe_path:
            return None
        try:
            # .../game/bin/win64/cs2.exe -> .../game/<log_subdir>/console.log
            p = Path(exe_path)
            game_dir = p.parents[2]
            cand = game_dir / self._log_subdir / 'console.log'
            if cand.is_file():
                return cand
        except (IndexError, OSError):
            pass
        return None

    def _read_recent_log(self, exe_path: str) -> dict[str, Any] | None:
        path = self._console_log_path(exe_path)
        if path is None or not path.is_file():
            return None
        try:
            # Ignore stale console.log untouched for >30 min (only if not explicitly injected in tests)
            if self._explicit_log_path is None:
                if (time.time() - path.stat().st_mtime) > 1800.0:
                    return None
        except OSError:
            return None
        text = read_log_tail(path)
        return parse_valve_console_log(text) if text else None

    def detect(self, snapshot: ProcessSnapshot) -> GameSession | None:
        procs = snapshot.find_by_names(self.process_names)
        if not procs:
            return None
        proc = procs[0]

        # 1. Connected game sockets (e.g. direct community servers)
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
                source='valve_socket',
                confidence=0.95,
            )

        # 2. Live unconnected UDP traffic (Valve SDR 64-tick match relay)
        #    Threshold (>=12 packets & >=900 bytes in 4.5s) ignores idle lobby SDR ping probes!
        flows = snapshot.udp_flows(
            proc.pid,
            min_packets=12,
            min_bytes=900,
            max_age_sec=4.5,
        )
        if flows:
            primary = flows[0]
            return GameSession(
                game_id=self.game_id,
                game_name=self.display_name,
                vendor=self.vendor,
                process=proc.name,
                pid=proc.pid,
                phase=MatchPhase.IN_MATCH,
                server_ip=primary.remote_ip,
                server_port=primary.remote_port,
                proto='UDP',
                source='valve_sdr_udp',
                confidence=0.97,
            )

        # 3. Fallback: Source 2 console.log (when `-condebug` is enabled)
        log_info = self._read_recent_log(snapshot.exe_path(proc.pid))
        if log_info and log_info['phase'] == MatchPhase.IN_MATCH and log_info['server_ip']:
            return GameSession(
                game_id=self.game_id,
                game_name=self.display_name,
                vendor=self.vendor,
                process=proc.name,
                pid=proc.pid,
                phase=MatchPhase.IN_MATCH,
                server_ip=log_info['server_ip'],
                server_port=log_info['server_port'] or 27015,
                proto='UDP',
                region_hint=log_info['pop_code'],
                map_name=log_info['map_name'],
                source='valve_console_log',
                confidence=0.95,
            )

        # Process is open, waiting in main menu / queue
        return GameSession(
            game_id=self.game_id,
            game_name=self.display_name,
            vendor=self.vendor,
            process=proc.name,
            pid=proc.pid,
            phase=MatchPhase.LOBBY,
            source='valve_process',
            confidence=0.85,
        )

    def is_session_active(self, session: GameSession, snapshot: ProcessSnapshot) -> bool:
        if not snapshot.has_pid(session.pid):
            return False
        if session.source == 'valve_console_log':
            log_info = self._read_recent_log(snapshot.exe_path(session.pid))
            if log_info is not None:
                return log_info['phase'] == MatchPhase.IN_MATCH
        if session.source == 'valve_sdr_udp':
            # Generous 12s window so map loads / round pauses don't falsely drop session,
            # while returning to main menu cleanly ends the session once traffic stops!
            flows = snapshot.udp_flows(
                session.pid,
                min_packets=4,
                min_bytes=200,
                max_age_sec=12.0,
            )
            if flows:
                return True
            if pick_best_game_socket(snapshot.sockets(session.pid), prefer_udp=True):
                return True
            return False
        return True

    def resolve_location(self, session: GameSession) -> ServerLocation | None:
        return resolve_valve_sdr_location(session.server_ip, session.region_hint)

    def endpoints_for_monitor(
        self,
        session: GameSession,
        snapshot: ProcessSnapshot,
        vpn_local_ip: str | None = None,
    ) -> list[SocketEndpoint]:
        # Surface ALL active live UDP SDR flows so split-tunnel routes backup relays too!
        flows = snapshot.udp_flows(
            session.pid,
            vpn_local_ip=vpn_local_ip,
            min_packets=6,
            min_bytes=300,
            max_age_sec=6.0,
        )
        if flows:
            return flows[:4]
        return super().endpoints_for_monitor(session, snapshot, vpn_local_ip)


def CS2Adapter(log_path: Path | None = None) -> ValveSDRAdapter:
    return ValveSDRAdapter(
        game_id='cs2',
        display_name='Counter-Strike 2',
        process_names=frozenset({'cs2.exe'}),
        log_subdir='csgo',
        log_path=log_path,
    )


def Dota2Adapter(log_path: Path | None = None) -> ValveSDRAdapter:
    return ValveSDRAdapter(
        game_id='dota2',
        display_name='Dota 2',
        process_names=frozenset({'dota2.exe'}),
        log_subdir='dota',
        log_path=log_path,
    )


def DeadlockAdapter(log_path: Path | None = None) -> ValveSDRAdapter:
    return ValveSDRAdapter(
        game_id='deadlock',
        display_name='Deadlock',
        process_names=frozenset({'deadlock.exe', 'project8.exe'}),
        log_subdir='citadel',
        log_path=log_path,
    )
