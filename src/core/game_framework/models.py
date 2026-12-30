"""Core data models and adapter contracts for the RoutePilot Game Detection Framework."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any


class MatchPhase(str, Enum):
    """Lifecycle phase of a detected online game."""

    IDLE = 'idle'
    LOBBY = 'lobby'        # Launcher or main menu open (not in a match)
    PREGAME = 'pregame'    # Champion select / Agent select / Matchmaking queue
    IN_MATCH = 'in_match'  # Actively connected to a match / game server


@dataclass(frozen=True, slots=True)
class ProcessInfo:
    """Lightweight snapshot of a single running OS process."""

    pid: int
    name: str
    exe: str = ''

    @property
    def name_lower(self) -> str:
        return self.name.lower()


@dataclass(frozen=True, slots=True)
class SocketEndpoint:
    """Public IPv4 endpoint observed on a game process."""

    proto: str         # 'UDP' | 'TCP' | 'LOG' | 'CMDLINE' | 'ETW'
    remote_ip: str
    remote_port: int
    local_ip: str = ''
    routed_via_vpn: bool = False


@dataclass(frozen=True, slots=True)
class GameSession:
    """Unified representation of a detected online game session."""

    game_id: str
    game_name: str
    vendor: str
    process: str
    pid: int
    phase: MatchPhase
    server_ip: str | None = None
    server_port: int | None = None
    proto: str = 'UDP'
    region_hint: str | None = None   # e.g. 'NA1', 'KR', 'na', 'na-gp-oregon-1'
    map_name: str | None = None      # e.g. 'Ascent'
    source: str = 'socket'           # e.g. 'valorant_log', 'lol_cmdline', 'socket', 'generic_heuristic'
    confidence: float = 0.9

    def has_match_server(self) -> bool:
        return self.phase == MatchPhase.IN_MATCH and bool(self.server_ip)

    def to_dict(self) -> dict[str, Any]:
        return {
            'game_id': self.game_id,
            'game': self.game_name,
            'vendor': self.vendor,
            'process': self.process,
            'pid': self.pid,
            'phase': self.phase.value,
            'remote_ip': self.server_ip,
            'remote_port': self.server_port or 0,
            'proto': self.proto,
            'region_hint': self.region_hint,
            'map_name': self.map_name,
            'source': self.source,
            'confidence': self.confidence,
        }


@dataclass(frozen=True, slots=True)
class ServerLocation:
    """Physical datacenter location resolved for a game server."""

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
    source: str = 'geoip'  # 'platform_map' | 'gamepod' | 'prefix_db' | 'geoip'


class GameAdapter(ABC):
    """Pluggable adapter interface for detecting a specific online game (or game family).

    To add support for a new game with custom logs/protocol/lifecycle:
      1. Subclass `GameAdapter`
      2. Implement `detect()` (and optionally `is_session_active()` / `resolve_location()`)
      3. Register it in `GameRegistry` (higher `priority` runs first).
    """

    game_id: str = 'unknown'
    display_name: str = 'Unknown Game'
    vendor: str = 'Unknown'
    priority: int = 50  # Higher = checked earlier (bespoke=100, catalog=50, generic=10)
    process_names: frozenset[str] = frozenset()
    lobby_process_names: frozenset[str] = frozenset()

    @abstractmethod
    def detect(self, snapshot: Any) -> GameSession | None:
        """Inspect the current process/signal snapshot and return a GameSession if running."""

    def is_session_active(self, session: GameSession, snapshot: Any) -> bool:
        """Return True while `session` is still in an active match.

        Default checks that `session.pid` is still running; adapters for games whose
        process stays open between matches (like VALORANT) override this to detect
        return-to-lobby / MainMenu transitions!
        """
        return snapshot.has_pid(session.pid)

    def resolve_location(self, session: GameSession) -> ServerLocation | None:
        """Optional game-specific server geolocation override before generic IP GeoIP."""
        return None

    def endpoints_for_monitor(
        self,
        session: GameSession,
        snapshot: Any,
        vpn_local_ip: str | None = None,
    ) -> list[SocketEndpoint]:
        """Return live gameplay endpoints for the Connected screen's Game Card."""
        if session.server_ip and session.server_port:
            proto = 'UDP' if session.proto in ('UDP', 'LOG', 'CMDLINE', 'ETW') else session.proto
            return [
                SocketEndpoint(
                    proto=proto,
                    remote_ip=session.server_ip,
                    remote_port=session.server_port,
                    local_ip=vpn_local_ip or '',
                    routed_via_vpn=bool(vpn_local_ip),
                )
            ]
        return []
