"""Shared OS-level signal collectors for game detection (processes, sockets, log tailing, heuristics)."""
from __future__ import annotations

import ipaddress
import os
from pathlib import Path
import socket
from typing import Iterable

import psutil

from .models import ProcessInfo, SocketEndpoint

# Ports typically used by web/DNS/NTP/XMPP-chat/telemetry rather than game match servers
NON_MATCH_PORTS = frozenset({53, 80, 123, 443, 5222, 5223, 5228, 8080, 8443})

# Common non-game processes excluded by the universal generic online game detector
IGNORED_SYSTEM_AND_APP_EXES = frozenset({
    'system', 'registry', 'smss.exe', 'csrss.exe', 'wininit.exe', 'services.exe',
    'lsass.exe', 'svchost.exe', 'explorer.exe', 'dwm.exe', 'taskhostw.exe',
    'runtimebroker.exe', 'searchhost.exe', 'shellexperiencehost.exe', 'sihost.exe',
    'ctfmon.exe', 'conhost.exe', 'dllhost.exe', 'msiexec.exe', 'spoolsv.exe',
    'msmpeng.exe', 'nissrv.exe', 'securityhealthservice.exe', 'smartscreen.exe',
    'chrome.exe', 'msedge.exe', 'msedgewebview2.exe', 'firefox.exe', 'brave.exe',
    'opera.exe', 'vivaldi.exe', 'arc.exe', 'safari.exe',
    'discord.exe', 'discordptb.exe', 'discordcanary.exe', 'slack.exe', 'teams.exe',
    'ms-teams.exe', 'zoom.exe', 'kakaotalk.exe', 'telegram.exe', 'line.exe',
    'spotify.exe', 'itunes.exe', 'obs64.exe', 'obs32.exe', 'streamlabs obs.exe',
    'code.exe', 'cursor.exe', 'devenv.exe', 'pycharm64.exe', 'idea64.exe',
    'python.exe', 'pythonw.exe', 'node.exe', 'git.exe', 'ssh.exe', 'pwsh.exe',
    'powershell.exe', 'cmd.exe', 'windowsterminal.exe',
    'openvpn.exe', 'exited.exe', 'exited-alpha.exe', 'routepilot.exe', 'routepilot-alpha.exe', 'nordvpn.exe',
    'nordvpn-service.exe', 'wireguard.exe', 'tailscaled.exe', 'cloudflared.exe',
    'steam.exe', 'steamwebhelper.exe', 'steamservice.exe',
    'epicgameslauncher.exe', 'epicwebhelper.exe', 'battle.net.exe', 'agent.exe',
    'eadesktop.exe', 'eabackgroundservice.exe', 'ubisoftconnect.exe', 'upc.exe',
    'riotclientservices.exe', 'riotclientux.exe', 'riotclientuxrender.exe',
    'riotclientcrashhandler.exe', 'vgc.exe', 'vgtray.exe',
    'onedrive.exe', 'icloudservices.exe', 'iclouddrive.exe', 'dropbox.exe',
    'googledrivefs.exe', 'qbittorrent.exe', 'utorrent.exe',
    'nvidia share.exe', 'nvcontainer.exe', 'geforceexperience.exe', 'radeonsoftware.exe',
})

# Path fragments that strongly indicate an executable is a PC game installed via a game launcher
GAME_INSTALL_PATH_HINTS = (
    '\\steam\\steamapps\\common\\',
    '\\steamlibrary\\steamapps\\common\\',
    '\\epic games\\',
    '\\riot games\\',
    '\\xboxgames\\',
    '\\ea games\\',
    '\\origin games\\',
    '\\ubisoft game launcher\\games\\',
    '\\nexon\\',
    '\\stove\\',
    '\\ncsoft\\',
    '\\blizzard\\',
    '\\gog galaxy\\games\\',
    '\\battlestate games\\',
    '\\hoyoverse\\',
)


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


class ProcessSnapshot:
    """Single-pass process table shared by all GameAdapters in one detection tick."""

    def __init__(self, procs: Iterable[ProcessInfo], *, psutil_mod=None, udp_sniffer=None):
        self.all_procs: tuple[ProcessInfo, ...] = tuple(procs)
        self._psutil = psutil_mod or psutil
        self._udp_sniffer = udp_sniffer
        self._by_name: dict[str, list[ProcessInfo]] = {}
        self._by_pid: dict[int, ProcessInfo] = {}
        for p in self.all_procs:
            self._by_name.setdefault(p.name_lower, []).append(p)
            self._by_pid[p.pid] = p
        self._socket_cache: dict[int, list[SocketEndpoint]] = {}
        self._udp_port_cache: dict[int, set[int]] = {}
        self._cmdline_cache: dict[int, list[str]] = {}
        self._exe_cache: dict[int, str] = {}

    @classmethod
    def capture(cls, *, psutil_mod=None, udp_sniffer=None) -> 'ProcessSnapshot':
        ps = psutil_mod or psutil
        rows: list[ProcessInfo] = []
        for proc in ps.process_iter(['pid', 'name']):
            try:
                pname = (proc.info.get('name') or '').strip()
                pid = proc.info.get('pid')
                if pname and pid is not None:
                    rows.append(ProcessInfo(pid=int(pid), name=pname))
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
        return cls(rows, psutil_mod=ps, udp_sniffer=udp_sniffer)

    def find_by_names(self, names: Iterable[str]) -> list[ProcessInfo]:
        out: list[ProcessInfo] = []
        for n in names:
            out.extend(self._by_name.get(n.lower(), ()))
        return out

    def has_pid(self, pid: int) -> bool:
        return pid in self._by_pid

    def cmdline(self, pid: int) -> list[str]:
        if pid not in self._cmdline_cache:
            try:
                self._cmdline_cache[pid] = list(self._psutil.Process(pid).cmdline())
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError, TypeError):
                self._cmdline_cache[pid] = []
        return self._cmdline_cache[pid]

    def exe_path(self, pid: int) -> str:
        if pid not in self._exe_cache:
            p = self._by_pid.get(pid)
            if p and p.exe:
                self._exe_cache[pid] = p.exe
            else:
                try:
                    self._exe_cache[pid] = str(self._psutil.Process(pid).exe() or '')
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                    self._exe_cache[pid] = ''
        return self._exe_cache[pid]

    def _ensure_conn_caches(self, pid: int) -> None:
        if pid in self._socket_cache:
            return
        endpoints: list[SocketEndpoint] = []
        udp_ports: set[int] = set()
        try:
            conns = self._psutil.Process(pid).net_connections(kind='inet4')
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
            conns = []
        seen: set[tuple[str, str, int]] = set()
        for c in conns:
            if not c.raddr:
                if c.type == socket.SOCK_DGRAM and c.laddr and getattr(c.laddr, 'port', 0):
                    udp_ports.add(int(c.laddr.port))
                continue
            rip, rport = c.raddr.ip, int(c.raddr.port)
            if not is_public_ipv4(rip):
                continue
            proto = 'UDP' if c.type == socket.SOCK_DGRAM else 'TCP'
            if proto == 'TCP' and c.status not in (
                psutil.CONN_ESTABLISHED,
                psutil.CONN_SYN_SENT,
            ):
                continue
            sig = (proto, rip, rport)
            if sig in seen:
                continue
            seen.add(sig)
            lip = c.laddr.ip if c.laddr else ''
            endpoints.append(
                SocketEndpoint(
                    proto=proto,
                    remote_ip=rip,
                    remote_port=rport,
                    local_ip=lip,
                    routed_via_vpn=False,
                )
            )
        self._socket_cache[pid] = endpoints
        self._udp_port_cache[pid] = udp_ports

    def sockets(self, pid: int, vpn_local_ip: str | None = None) -> list[SocketEndpoint]:
        """Inspect connected IPv4 UDP/TCP sockets for `pid` (cached per snapshot)."""
        self._ensure_conn_caches(pid)
        raw = self._socket_cache[pid]
        if not vpn_local_ip:
            return list(raw)
        return [
            SocketEndpoint(
                proto=e.proto,
                remote_ip=e.remote_ip,
                remote_port=e.remote_port,
                local_ip=e.local_ip,
                routed_via_vpn=(e.local_ip == vpn_local_ip),
            )
            for e in raw
        ]

    def unconnected_udp_ports(self, pid: int) -> set[int]:
        """Return local UDP ports bound by `pid` that have no connected remote peer (raddr == ())."""
        self._ensure_conn_caches(pid)
        return set(self._udp_port_cache.get(pid, ()))

    def udp_flows(
        self,
        pid: int,
        *,
        vpn_local_ip: str | None = None,
        min_packets: int = 8,
        min_bytes: int = 400,
        max_age_sec: float = 4.5,
    ) -> list[SocketEndpoint]:
        """Resolve active remote endpoints for unconnected UDP sockets owned by `pid`."""
        ports = self.unconnected_udp_ports(pid)
        if not ports:
            return []
        sniffer = self._udp_sniffer
        if sniffer is None:
            from .udp_sniffer import default_udp_sniffer
            sniffer = default_udp_sniffer()
        flows = sniffer.query_ports(
            ports,
            min_packets=min_packets,
            min_bytes=min_bytes,
            max_age_sec=max_age_sec,
        )
        out: list[SocketEndpoint] = []
        seen: set[tuple[str, int]] = set()
        for f in flows:
            sig = (f.remote_ip, f.remote_port)
            if sig in seen:
                continue
            seen.add(sig)
            out.append(
                SocketEndpoint(
                    proto='UDP',
                    remote_ip=f.remote_ip,
                    remote_port=f.remote_port,
                    local_ip=f.local_ip,
                    routed_via_vpn=bool(vpn_local_ip and f.local_ip == vpn_local_ip),
                )
            )
        return out


def pick_best_game_socket(
    endpoints: list[SocketEndpoint],
    *,
    prefer_udp: bool = True,
    allow_tcp: bool = True,
    allow_web_ports: bool = False,
) -> SocketEndpoint | None:
    """Select the highest-signal gameplay server endpoint from a process's sockets."""
    udp_match = [e for e in endpoints if e.proto == 'UDP' and e.remote_port not in NON_MATCH_PORTS]
    tcp_match = [e for e in endpoints if e.proto == 'TCP' and e.remote_port not in NON_MATCH_PORTS] if allow_tcp else []
    udp_other = [e for e in endpoints if e.proto == 'UDP' and e.remote_port not in (53, 123)]

    if udp_match:
        return udp_match[0]
    if tcp_match and not prefer_udp:
        return tcp_match[0]
    if udp_other:
        return udp_other[0]
    if tcp_match:
        return tcp_match[0]
    if allow_web_ports and endpoints:
        return endpoints[0]
    return None


def read_log_tail(path: Path, max_bytes: int = 262_144) -> str:
    """Read the last `max_bytes` of a live game log file safely without locking it."""
    try:
        if not path.is_file():
            return ''
        size = path.stat().st_size
        with open(path, 'rb') as fh:
            if size > max_bytes:
                fh.seek(size - max_bytes)
            raw = fh.read(max_bytes)
        return raw.decode('utf-8', errors='replace')
    except OSError:
        return ''


def is_likely_game_exe_path(exe_path: str) -> bool:
    low = (exe_path or '').replace('/', '\\').lower()
    if not low:
        return False
    if any(hint in low for hint in GAME_INSTALL_PATH_HINTS):
        return True
    # Unreal Engine shipping binaries follow *-Win64-Shipping.exe
    if low.endswith('-win64-shipping.exe') or low.endswith('-win32-shipping.exe'):
        return True
    return False


def local_appdata() -> Path:
    return Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local'))
