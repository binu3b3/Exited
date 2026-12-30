"""Central GameDetectionFramework registry orchestrating all game adapters and GeoIP resolution."""
from __future__ import annotations

from typing import Any

from . import geo
from .adapters import (
    CS2Adapter,
    CatalogGameAdapter,
    DeadlockAdapter,
    Dota2Adapter,
    GenericOnlineGameAdapter,
    LeagueOfLegendsAdapter,
    ONLINE_GAME_CATALOG,
    ValorantAdapter,
)
from .models import GameAdapter, GameSession, MatchPhase, ServerLocation
from .signals import NON_MATCH_PORTS, ProcessSnapshot

_PHASE_RANK = {
    MatchPhase.IN_MATCH: 0,
    MatchPhase.PREGAME: 1,
    MatchPhase.LOBBY: 2,
    MatchPhase.IDLE: 3,
}


class GameDetectionFramework:
    """Extensible registry that detects active matches, lobbies, and server locations across all games."""

    def __init__(self, adapters: list[GameAdapter] | None = None):
        self._adapters: list[GameAdapter] = []
        self._by_id: dict[str, GameAdapter] = {}
        for adapter in (adapters or []):
            self.register(adapter)

    def register(self, adapter: GameAdapter) -> None:
        self._by_id[adapter.game_id] = adapter
        self._adapters = [a for a in self._adapters if a.game_id != adapter.game_id]
        self._adapters.append(adapter)
        self._adapters.sort(key=lambda a: (-a.priority, a.game_id))

    def unregister(self, game_id: str) -> None:
        self._by_id.pop(game_id, None)
        self._adapters = [a for a in self._adapters if a.game_id != game_id]

    @property
    def adapters(self) -> tuple[GameAdapter, ...]:
        return tuple(self._adapters)

    def scan(self, snapshot: ProcessSnapshot | None = None) -> list[GameSession]:
        """Run all registered adapters against a single shared process snapshot."""
        snap = snapshot if snapshot is not None else ProcessSnapshot.capture()
        sessions: list[GameSession] = []
        seen_pids: set[int] = set()
        for adapter in self._adapters:
            try:
                session = adapter.detect(snap)
            except Exception:
                continue
            if session is None:
                continue
            if session.pid in seen_pids:
                continue
            seen_pids.add(session.pid)
            sessions.append(session)

        sessions.sort(
            key=lambda s: (
                _PHASE_RANK.get(s.phase, 9),
                not s.has_match_server(),
                -s.confidence,
                s.game_name,
            )
        )
        return sessions

    def detect_active_match(
        self,
        snapshot: ProcessSnapshot | None = None,
    ) -> tuple[GameSession | None, GameSession | None]:
        """Return (active_match_session, lobby_or_pregame_session)."""
        sessions = self.scan(snapshot)
        active = next((s for s in sessions if s.has_match_server()), None)
        lobby = next((s for s in sessions if s.phase in (MatchPhase.PREGAME, MatchPhase.LOBBY)), None)
        return active, lobby

    def is_session_active(
        self,
        session: GameSession,
        snapshot: ProcessSnapshot | None = None,
    ) -> bool:
        """Check whether an active match session is still in-match (delegates to its adapter)."""
        snap = snapshot if snapshot is not None else ProcessSnapshot.capture()
        adapter = self._by_id.get(session.game_id)
        if adapter is None:
            return snap.has_pid(session.pid)
        try:
            return adapter.is_session_active(session, snap)
        except Exception:
            return snap.has_pid(session.pid)

    def resolve_location(
        self,
        session: GameSession,
        timeout: float = 2.5,
    ) -> ServerLocation | None:
        """Resolve physical datacenter location using adapter override first, then IP GeoIP."""
        adapter = self._by_id.get(session.game_id)
        if adapter is not None:
            try:
                loc = adapter.resolve_location(session)
                if loc is not None:
                    return loc
            except Exception:
                pass
        if session.server_ip:
            return geo.geolocate_ip(session.server_ip, timeout=timeout)
        return None

    def monitor_games(
        self,
        vpn_local_ip: str | None = None,
        snapshot: ProcessSnapshot | None = None,
    ) -> list[dict[str, Any]]:
        """Produce live game entries for the Connected telemetry Game Card."""
        snap = snapshot if snapshot is not None else ProcessSnapshot.capture()
        sessions = self.scan(snap)
        out: list[dict[str, Any]] = []
        for s in sessions:
            adapter = self._by_id.get(s.game_id)
            endpoints = adapter.endpoints_for_monitor(s, snap, vpn_local_ip) if adapter else []
            # Also merge live non-web/non-chat sockets if in-match and adapter returned none
            if not endpoints and s.phase == MatchPhase.IN_MATCH:
                raw_eps = [
                    e for e in snap.sockets(s.pid, vpn_local_ip=vpn_local_ip)
                    if e.remote_port not in NON_MATCH_PORTS
                ]
                raw_eps.sort(
                    key=lambda e: (e.proto != 'UDP', e.remote_ip, e.remote_port)
                )
                endpoints = raw_eps[:4]
            out.append({
                'game_id': s.game_id,
                'game': s.game_name,
                'vendor': s.vendor,
                'process': s.process,
                'phase': s.phase.value,
                'map_name': s.map_name,
                'endpoints': [
                    {
                        'proto': ep.proto,
                        'remote_ip': ep.remote_ip,
                        'remote_port': ep.remote_port,
                        'local_ip': ep.local_ip,
                        'routed_via_vpn': ep.routed_via_vpn,
                    }
                    for ep in endpoints
                ],
            })
        return out


def build_default_framework() -> GameDetectionFramework:
    """Create the default framework with VALORANT, LoL, Valve SDR (CS2/Dota 2/Deadlock), catalog, and generic fallback."""
    bespoke: list[GameAdapter] = [
        ValorantAdapter(),
        LeagueOfLegendsAdapter(),
        CS2Adapter(),
        Dota2Adapter(),
        DeadlockAdapter(),
    ]
    catalog_adapters: list[GameAdapter] = [CatalogGameAdapter(spec) for spec in ONLINE_GAME_CATALOG]
    known_exes: set[str] = set()
    for a in bespoke + catalog_adapters:
        known_exes.update(a.process_names)
        known_exes.update(a.lobby_process_names)

    generic = GenericOnlineGameAdapter(excluded_process_names=frozenset(known_exes))
    return GameDetectionFramework(bespoke + catalog_adapters + [generic])


_DEFAULT_FRAMEWORK: GameDetectionFramework | None = None


def default_framework() -> GameDetectionFramework:
    global _DEFAULT_FRAMEWORK
    if _DEFAULT_FRAMEWORK is None:
        _DEFAULT_FRAMEWORK = build_default_framework()
    return _DEFAULT_FRAMEWORK
