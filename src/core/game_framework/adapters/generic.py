"""Universal heuristic adapter for automatically detecting ANY unlisted online PC game."""
from __future__ import annotations

from pathlib import Path

from ..models import GameAdapter, GameSession, MatchPhase
from ..signals import (
    IGNORED_SYSTEM_AND_APP_EXES,
    ProcessSnapshot,
    is_likely_game_exe_path,
    pick_best_game_socket,
)


def _friendly_game_name(proc_name: str, exe_path: str) -> str:
    """Derive a clean display name from the game's install folder or binary name."""
    if exe_path:
        parts = Path(exe_path.replace('\\', '/')).parts
        for idx, part in enumerate(parts):
            if part.lower() in ('common', 'epic games', 'xboxgames', 'games') and idx + 1 < len(parts):
                folder = parts[idx + 1]
                if folder and not folder.lower().endswith('.exe'):
                    return folder
    stem = Path(proc_name).stem
    for suffix in ('-Win64-Shipping', '-Win32-Shipping', '_dx12', '_dx11', '_x64'):
        if stem.lower().endswith(suffix.lower()):
            stem = stem[:-len(suffix)]
            break
    return stem or proc_name


class GenericOnlineGameAdapter(GameAdapter):
    """Universal zero-config fallback for any online game not yet in the curated catalog.

    Detects processes located in known game launcher directories (Steam, Epic, Xbox,
    Battle.net, Nexon, Stove, GOG, etc.) or Unreal *-Win64-Shipping binaries that open
    an active non-web public IPv4 UDP or TCP game socket.
    """

    game_id = 'generic_online_game'
    display_name = 'Online Game'
    vendor = 'Auto-Detected'
    priority = 10

    def __init__(self, excluded_process_names: frozenset[str] = frozenset()):
        self._excluded = excluded_process_names

    def detect(self, snapshot: ProcessSnapshot) -> GameSession | None:
        for proc in snapshot.all_procs:
            key = proc.name_lower
            if key in IGNORED_SYSTEM_AND_APP_EXES or key in self._excluded:
                continue
            exe_path = snapshot.exe_path(proc.pid)
            if not is_likely_game_exe_path(exe_path) and not is_likely_game_exe_path(proc.name):
                continue
            ep = pick_best_game_socket(snapshot.sockets(proc.pid), prefer_udp=True)
            if ep is None:
                flows = snapshot.udp_flows(proc.pid, min_packets=10, min_bytes=600, max_age_sec=4.5)
                if flows:
                    ep = flows[0]
            if ep is None:
                continue
            name = _friendly_game_name(proc.name, exe_path)
            return GameSession(
                game_id=f'generic:{key}',
                game_name=name,
                vendor='Auto-Detected',
                process=proc.name,
                pid=proc.pid,
                phase=MatchPhase.IN_MATCH,
                server_ip=ep.remote_ip,
                server_port=ep.remote_port,
                proto=ep.proto,
                source='generic_heuristic',
                confidence=0.75,
            )
        return None
