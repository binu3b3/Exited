"""Real-time ExitLag-style telemetry monitor and active game server detector."""
from __future__ import annotations

from collections import deque
import ipaddress
import math
import socket
import statistics
import threading
import time
from typing import Callable

import psutil

import autodetect
import game_framework as gf
import probes
import riot_ping

# Curated real-time game executables -> (Display Name, Category)
KNOWN_GAMES: dict[str, tuple[str, str]] = {
    'valorant-win64-shipping.exe': ('VALORANT', 'Riot Games'),
    'league of legends.exe': ('League of Legends', 'Riot Games'),
    'riotclientservices.exe': ('Riot Client', 'Riot Games'),
    'overwatch.exe': ('Overwatch 2', 'Blizzard'),
    'r5apex.exe': ('Apex Legends', 'EA / Respawn'),
    'r5apex_dx12.exe': ('Apex Legends', 'EA / Respawn'),
    'tslgame.exe': ('PUBG: Battlegrounds', 'Krafton'),
    'cs2.exe': ('Counter-Strike 2', 'Valve'),
    'dota2.exe': ('Dota 2', 'Valve'),
    'fortniteclient-win64-shipping.exe': ('Fortnite', 'Epic Games'),
    'escapefromtarkov.exe': ('Escape from Tarkov', 'Battlestate'),
    'lostark.exe': ('Lost Ark', 'Smilegate'),
    'genshinimpact.exe': ('Genshin Impact', 'HoYoverse'),
    'marvel-win64-shipping.exe': ('Marvel Rivals', 'NetEase'),
    'deadlock.exe': ('Deadlock', 'Valve'),
    'project8.exe': ('Deadlock', 'Valve'),
    'ffxiv_dx11.exe': ('Final Fantasy XIV', 'Square Enix'),
    'rainbowsix.exe': ('Rainbow Six Siege', 'Ubisoft'),
    'cod.exe': ('Call of Duty', 'Activision'),
    'bf2042.exe': ('Battlefield 2042', 'EA'),
    'pathofexile.exe': ('Path of Exile', 'GGG'),
    'pathofexilesteam.exe': ('Path of Exile', 'GGG'),
    'pathofexile2.exe': ('Path of Exile 2', 'GGG'),
    'helldivers2.exe': ('Helldivers 2', 'Arrowhead'),
    'rustclient.exe': ('Rust', 'Facepunch'),
    'maplestory.exe': ('MapleStory', 'Nexon'),
    'fconline.exe': ('FC Online', 'Nexon'),
    'suddenattack.exe': ('Sudden Attack', 'Nexon'),
}


def _is_public_ipv4(ip: str) -> bool:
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


def detect_game_connections(vpn_local_ip: str | None = None) -> list[dict]:
    """Detect running online games and their active match server endpoints via GameDetectionFramework."""
    snap = gf.ProcessSnapshot.capture(psutil_mod=psutil)
    return gf.default_framework().monitor_games(vpn_local_ip=vpn_local_ip, snapshot=snap)


def find_interface_for_ip(local_ip: str | None) -> str | None:
    """Find the network interface name bound to local_ip."""
    if not local_ip:
        return None
    try:
        for name, addrs in psutil.net_if_addrs().items():
            for addr in addrs:
                if addr.family == socket.AF_INET and addr.address == local_ip:
                    return name
    except OSError:
        pass
    return None


def find_default_local_ip(target_ip: str | None) -> str | None:
    """Resolve the local IPv4 address used by the OS route table to reach target_ip."""
    dst = target_ip or '1.1.1.1'
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect((dst, 80))
        return sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()


class TelemetryMonitor:
    """1Hz live latency, packet loss, jitter, bandwidth, and game detector."""

    def __init__(
        self,
        *,
        engine,
        target: str,
        target_ip: str,
        is_icmp: bool,
        direct_baseline_ms: float | None,
        on_update: Callable[[dict], None],
        on_dropped: Callable[[], None],
        probe_type: str | None = None,
        probe_port: int | None = None,
        split_apps: list[str] | None = None,
        window_size: int = 60,
        interval: float = 1.0,
    ):
        self.engine = engine
        self.target = target
        self.target_ip = target_ip
        self.is_icmp = is_icmp
        self.probe_type = probe_type or ('icmp' if is_icmp else 'udp_gamelift')
        self.probe_port = probe_port
        self.split_apps = [a for a in (split_apps or []) if a]
        self.direct_baseline_ms = direct_baseline_ms
        self.on_update = on_update
        self.on_dropped = on_dropped
        self.window_size = window_size
        self.interval = interval

        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started_at = time.monotonic()
        self._history: deque[dict] = deque(maxlen=window_size)
        self._sent = 0
        self._received = 0
        self._iface: str | None = None
        self._last_io: tuple[float, int, int] | None = None
        self._io_measured = False
        self._total_bytes = 0
        self._games: list[dict] = []
        self._game_icmp_ip: str | None = None
        self._game_icmp_misses = 0
        self._routed = True

    def _resolve_interface(self) -> str | None:
        local_ip = self.engine.vpn.local or find_default_local_ip(self.target_ip)
        return find_interface_for_ip(local_ip)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._started_at = time.monotonic()
        self._iface = self._resolve_interface()
        self._thread = threading.Thread(target=self._loop, name='telemetry-monitor', daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        self._thread = None

    def _measure_sample(self) -> float | None:
        if self.probe_type == 'tcp':
            return autodetect.probe_tcp_once(self.target_ip, self.probe_port or 443, timeout=0.9)
        if self.probe_type == 'icmp' or self.is_icmp:
            try:
                return autodetect.probe_icmp_once(self.target_ip, self._stop, timeout=0.9)
            except InterruptedError:
                return None
        return probes.probe_once(self.target_ip, timeout=0.9)

    def _sample_bandwidth(self) -> tuple[float | None, float | None]:
        if not self._iface:
            self._iface = self._resolve_interface()
        if not self._iface:
            return None, None
        try:
            counters = psutil.net_io_counters(pernic=True).get(self._iface)
        except OSError:
            return None, None
        if counters is None:
            return None, None
        now = time.monotonic()
        if self._last_io is None:
            self._last_io = (now, counters.bytes_recv, counters.bytes_sent)
            return None, None
        prev_t, prev_rx, prev_tx = self._last_io
        dt = max(0.1, now - prev_t)
        d_rx = max(0, counters.bytes_recv - prev_rx)
        d_tx = max(0, counters.bytes_sent - prev_tx)
        self._total_bytes += d_rx + d_tx
        self._io_measured = True
        rx_kbps = d_rx / dt / 1024.0
        tx_kbps = d_tx / dt / 1024.0
        self._last_io = (now, counters.bytes_recv, counters.bytes_sent)
        return round(rx_kbps, 1), round(tx_kbps, 1)

    def _loop(self) -> None:
        tick = 0
        while not self._stop.is_set():
            t0 = time.monotonic()

            # Route health check every 2nd tick; process/game socket scan every 3rd tick (immediate on tick 0)
            if tick % 2 == 0 and self.engine.active is not None:
                try:
                    targets = self.engine.active_route_targets() if hasattr(self.engine, 'active_route_targets') else self.engine.addresses
                    routed = self.engine.vpn.routed(targets)
                except OSError:
                    routed = False
                self._routed = routed
                if not routed:
                    if not self._stop.is_set():
                        self.on_dropped()
                    return

            if tick % 3 == 0:
                detected_games = detect_game_connections(self.engine.vpn.local)
                app_games = (
                    autodetect.get_process_public_endpoints(
                        self.split_apps,
                        vpn_local_ip=self.engine.vpn.local,
                        include_web_ports=True,
                    )
                    if self.split_apps
                    else []
                )
                merged_games: list[dict] = []
                seen_procs: set[str] = set()
                for gm in app_games + detected_games:
                    pk = str(gm.get('process') or gm.get('game') or '').lower()
                    if pk and pk in seen_procs:
                        continue
                    if pk:
                        seen_procs.add(pk)
                    merged_games.append(gm)
                self._games = merged_games

                # In Split-Tunnel mode, automatically add /32 VPN routes for any new active game/app server IP
                if getattr(self.engine, 'split_mode', False) and self.engine.active is not None:
                    split_ips = getattr(self.engine, 'routed_split_ips', set())
                    route_sources = app_games if self.split_apps else self._games
                    for gm in route_sources:
                        allow_all_ports = bool(gm.get('selected_app'))
                        for ep in gm.get('endpoints', []):
                            rip = ep.get('remote_ip')
                            rport = ep.get('remote_port')
                            if rip and (allow_all_ports or rport not in (53, 80, 123, 443, 5222, 5223, 5228, 8080, 8443)):
                                if rip not in split_ips:
                                    if self.engine.ensure_split_route(rip):
                                        ep['routed_via_vpn'] = True
                                else:
                                    ep['routed_via_vpn'] = True

            rtt = self._measure_sample()
            if self._stop.is_set():
                return

            # Independently measure primary detected game server IP so the Game Card
            # displays real game-server RTT instead of copying the region beacon ping.
            if self._games:
                first_game = self._games[0]
                eps = first_game.get('endpoints') or []
                gip = eps[0].get('remote_ip') if eps else None
                if gip != self._game_icmp_ip:
                    self._game_icmp_ip = gip
                    self._game_icmp_misses = 0
                if gip:
                    if gip == self.target_ip:
                        first_game['ping_ms'] = round(rtt, 1) if rtt is not None else None
                    elif self._game_icmp_misses < 3 or tick % 15 == 0:
                        try:
                            g_rtt = autodetect.probe_icmp_once(gip, self._stop, timeout=0.65)
                        except (InterruptedError, OSError):
                            g_rtt = None
                        if g_rtt is not None:
                            self._game_icmp_misses = 0
                            first_game['ping_ms'] = round(g_rtt, 1)
                        else:
                            self._game_icmp_misses += 1
                            first_game['ping_ms'] = None
                    else:
                        first_game['ping_ms'] = None
                else:
                    first_game['ping_ms'] = None
            else:
                self._game_icmp_ip = None
                self._game_icmp_misses = 0

            self._sent += 1
            if rtt is not None:
                self._received += 1

            rx_kbps, tx_kbps = self._sample_bandwidth()

            # Compute rolling stats over the history window
            valid_prev = [p['ping'] for p in self._history if p['ping'] is not None]
            inst_jitter = round(abs(rtt - valid_prev[-1]), 1) if (rtt is not None and valid_prev) else None
            self._history.append({
                't': int(time.monotonic() - self._started_at),
                'ping': round(rtt, 1) if rtt is not None else None,
                'lost': 1 if rtt is None else 0,
                'jitter': inst_jitter,
                'rx': rx_kbps,
                'tx': tx_kbps,
            })

            window = list(self._history)
            valid = [p['ping'] for p in window if p['ping'] is not None]
            window_lost = sum(p['lost'] for p in window)
            window_loss_pct = (window_lost * 100.0 / len(window)) if window else None

            if len(valid) >= 2:
                diffs = [abs(valid[i] - valid[i - 1]) for i in range(1, len(valid))]
                rolling_jitter: float | None = round(sum(diffs) / len(diffs), 1)
            else:
                rolling_jitter = None

            p95 = None
            if valid:
                ordered = sorted(valid)
                p95 = ordered[math.ceil(0.95 * len(ordered)) - 1]

            uptime_sec = int(time.monotonic() - self._started_at)

            current_ms = round(rtt, 1) if rtt is not None else None
            avg_ms = round(statistics.mean(valid), 1) if valid else None
            saved_ms = None
            if self.direct_baseline_ms is not None and avg_ms is not None:
                saved_ms = round(self.direct_baseline_ms - avg_ms, 1)

            snapshot = {
                'target': self.target,
                'target_ip': self.target_ip,
                'uptime_sec': uptime_sec,
                'current_ms': current_ms,
                'min_ms': round(min(valid), 1) if valid else None,
                'avg_ms': avg_ms,
                'max_ms': round(max(valid), 1) if valid else None,
                'p95_ms': round(p95, 1) if p95 is not None else None,
                'jitter_ms': rolling_jitter,
                'loss_pct': round(window_loss_pct, 1) if window_loss_pct is not None else None,
                'sent': self._sent,
                'received': self._received,
                'rx_kbps': rx_kbps,
                'tx_kbps': tx_kbps,
                'total_mb': round(self._total_bytes / (1024.0 * 1024.0), 2) if self._io_measured else None,
                'routed': self._routed,
                'tunnel_ip': self.engine.vpn.local,
                'driver': self.engine.driver,
                'direct_baseline_ms': round(self.direct_baseline_ms, 1) if self.direct_baseline_ms is not None else None,
                'saved_ms': saved_ms,
                'history': window,
                'games': self._games,
            }
            try:
                self.on_update(snapshot)
            except Exception:
                pass

            tick += 1
            elapsed = time.monotonic() - t0
            wait_for = max(0.05, self.interval - elapsed)
            if self._stop.wait(wait_for):
                return
