"""Lightweight Windows elevated UDP flow sniffer for unconnected-UDP games (CS2/Valve SDR, etc.).

Many modern online games (Valve Steam Datagram Relay in CS2/Dota 2/Deadlock, Unreal/Steam
games using sendto/recvfrom) keep UDP sockets unconnected, so Windows GetExtendedUdpTable
(`psutil.Process.net_connections`) reports an empty remote address `raddr=()`.

When running elevated on Windows, binding an IPv4 raw socket with `SIO_RCVALL` to each active
local interface lets us map observed public UDP traffic back to a process's local UDP ports
with zero drivers, zero external dependencies, and automatic idle shutdown.
"""
from __future__ import annotations

from dataclasses import dataclass
import select
import socket
import struct
import sys
import threading
import time
from typing import Iterable

import psutil

from .signals import NON_MATCH_PORTS, is_public_ipv4

WINDOWS = sys.platform == 'win32'


@dataclass(frozen=True, slots=True)
class UdpFlow:
    """Observed active public IPv4 UDP flow mapped to a local ephemeral port."""

    local_port: int
    remote_ip: str
    remote_port: int
    local_ip: str
    packets: int
    bytes_total: int
    last_seen: float


def parse_ipv4_udp_packet(
    pkt: bytes,
    local_ips: set[str],
) -> tuple[int, str, int, str, int] | None:
    """Parse a raw IPv4 packet; return (local_port, remote_ip, remote_port, local_ip, udp_len) or None."""
    if len(pkt) < 28:
        return None
    version = pkt[0] >> 4
    if version != 4:
        return None
    ihl = (pkt[0] & 0x0F) * 4
    if ihl < 20 or len(pkt) < ihl + 8:
        return None
    # Protocol 17 = UDP
    if pkt[9] != 17:
        return None

    src_ip = socket.inet_ntoa(pkt[12:16])
    dst_ip = socket.inet_ntoa(pkt[16:20])
    sport, dport, udp_len = struct.unpack('!HHH', pkt[ihl:ihl + 6])

    if src_ip in local_ips and dst_ip not in local_ips:
        if dport in NON_MATCH_PORTS or not is_public_ipv4(dst_ip):
            return None
        return sport, dst_ip, dport, src_ip, udp_len
    if dst_ip in local_ips and src_ip not in local_ips:
        if sport in NON_MATCH_PORTS or not is_public_ipv4(src_ip):
            return None
        return dport, src_ip, sport, dst_ip, udp_len
    return None


def _active_local_ipv4s() -> list[str]:
    """Return all active non-loopback/non-link-local IPv4 addresses on this machine."""
    ips: list[str] = []
    seen: set[str] = set()
    try:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
    except OSError:
        return ips

    for name, addr_list in addrs.items():
        st = stats.get(name)
        if st is not None and not st.isup:
            continue
        for addr in addr_list:
            if addr.family != socket.AF_INET:
                continue
            ip = addr.address
            if not ip or ip.startswith('127.') or ip.startswith('169.254.') or ip == '0.0.0.0':
                continue
            if ip not in seen:
                seen.add(ip)
                ips.append(ip)
    return ips


class UdpFlowSniffer:
    """On-demand background Windows SIO_RCVALL UDP flow tracker with automatic idle teardown."""

    def __init__(self, *, idle_timeout_sec: float = 20.0, window_sec: float = 8.0):
        self._idle_timeout_sec = idle_timeout_sec
        self._window_sec = window_sec
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_query = 0.0
        self._unavailable = not WINDOWS
        # (local_port, remote_ip, remote_port) -> [local_ip, pkt_count, byte_count, first_seen, last_seen]
        self._flows: dict[tuple[int, str, int], list] = {}
        # Recent 1-second buckets for sliding-window accuracy:
        # key -> deque-like list of (bucket_sec, pkts, bytes, local_ip)
        self._buckets: dict[tuple[int, str, int], list[tuple[int, int, int, str]]] = {}

    def _record_packet(
        self,
        local_port: int,
        remote_ip: str,
        remote_port: int,
        local_ip: str,
        udp_len: int,
        now: float,
    ) -> None:
        key = (local_port, remote_ip, remote_port)
        sec = int(now)
        with self._lock:
            blist = self._buckets.get(key)
            if blist is None:
                self._buckets[key] = [(sec, 1, udp_len, local_ip)]
            elif blist[-1][0] == sec:
                bsec, pkts, total_b, _lip = blist[-1]
                blist[-1] = (bsec, pkts + 1, total_b + udp_len, local_ip)
            else:
                blist.append((sec, 1, udp_len, local_ip))
                if len(blist) > 16:
                    del blist[:-16]
            self._flows[key] = [local_ip, now]

    def _prune(self, now: float) -> None:
        cutoff = now - max(self._window_sec, 12.0)
        cutoff_sec = int(cutoff)
        with self._lock:
            stale = [k for k, v in self._flows.items() if v[1] < cutoff]
            for k in stale:
                self._flows.pop(k, None)
                self._buckets.pop(k, None)
            for k, blist in list(self._buckets.items()):
                kept = [b for b in blist if b[0] >= cutoff_sec]
                if kept:
                    self._buckets[k] = kept
                else:
                    self._buckets.pop(k, None)
                    self._flows.pop(k, None)

    def _open_raw_socket(self, ip: str) -> socket.socket | None:
        sock: socket.socket | None = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_IP)
            sock.bind((ip, 0))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_HDRINCL, 1)
            sock.ioctl(socket.SIO_RCVALL, socket.RCVALL_ON)
            sock.setblocking(False)
            return sock
        except OSError:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            return None

    def _close_sockets(self, sock_map: dict[str, socket.socket]) -> None:
        for sock in sock_map.values():
            try:
                sock.ioctl(socket.SIO_RCVALL, socket.RCVALL_OFF)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        sock_map.clear()

    def _refresh_sockets(self, sock_map: dict[str, socket.socket]) -> bool:
        desired = set(_active_local_ipv4s())
        for stale_ip in list(sock_map.keys()):
            if stale_ip not in desired:
                sock = sock_map.pop(stale_ip)
                try:
                    sock.ioctl(socket.SIO_RCVALL, socket.RCVALL_OFF)
                except OSError:
                    pass
                try:
                    sock.close()
                except OSError:
                    pass
        for ip in desired:
            if ip not in sock_map:
                sock = self._open_raw_socket(ip)
                if sock is not None:
                    sock_map[ip] = sock
        return bool(sock_map)

    def _run(self) -> None:
        sock_map: dict[str, socket.socket] = {}
        try:
            if not self._refresh_sockets(sock_map):
                # Not elevated or raw sockets blocked by OS policy
                with self._lock:
                    self._unavailable = True
                return

            last_refresh = time.monotonic()
            last_prune = last_refresh

            while not self._stop.is_set():
                now = time.monotonic()
                if now - self._last_query > self._idle_timeout_sec:
                    break
                if now - last_refresh >= 4.0:
                    last_refresh = now
                    if not self._refresh_sockets(sock_map):
                        break
                if now - last_prune >= 2.0:
                    last_prune = now
                    self._prune(now)

                socks = list(sock_map.values())
                if not socks:
                    time.sleep(0.2)
                    continue
                local_ips = set(sock_map.keys())
                try:
                    readable, _, _ = select.select(socks, [], [], 0.2)
                except (OSError, ValueError):
                    time.sleep(0.1)
                    continue

                pkt_now = time.monotonic()
                saturated = False
                for s in readable:
                    # Cap reads per select tick & fast-skip non-UDP packets before Python parsing
                    count = 0
                    while count < 64:
                        try:
                            pkt = s.recv(2048)
                        except (BlockingIOError, OSError):
                            break
                        count += 1
                        if len(pkt) < 28 or pkt[9] != 17:
                            continue
                        parsed = parse_ipv4_udp_packet(pkt, local_ips)
                        if parsed is not None:
                            self._record_packet(*parsed, pkt_now)
                    if count >= 64:
                        saturated = True
                if saturated:
                    time.sleep(0.015)
        finally:
            self._close_sockets(sock_map)
            with self._lock:
                self._thread = None

    def ensure_started(self) -> bool:
        if not WINDOWS:
            return False
        now = time.monotonic()
        with self._lock:
            self._last_query = now
            if self._unavailable:
                return False
            if self._thread is not None and self._thread.is_alive():
                return True
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run,
                name='udp-flow-sniffer',
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=1.5)
        with self._lock:
            self._flows.clear()
            self._buckets.clear()

    def query_ports(
        self,
        local_ports: Iterable[int],
        *,
        min_packets: int = 8,
        min_bytes: int = 400,
        max_age_sec: float = 4.5,
    ) -> list[UdpFlow]:
        """Return active public UDP flows for the given local ports sorted by packet activity."""
        ports = set(local_ports)
        if not ports:
            return []
        self.ensure_started()
        now = time.monotonic()
        min_sec = int(now - max_age_sec) - 1
        out: list[UdpFlow] = []
        with self._lock:
            self._last_query = now
            for (lport, rip, rport), meta in self._flows.items():
                if lport not in ports:
                    continue
                last_seen = meta[1]
                if (now - last_seen) > max_age_sec:
                    continue
                blist = self._buckets.get((lport, rip, rport), ())
                pkts = 0
                total_b = 0
                lip = meta[0]
                for bsec, bp, bb, blip in blist:
                    if bsec >= min_sec:
                        pkts += bp
                        total_b += bb
                        lip = blip
                if pkts >= min_packets and total_b >= min_bytes:
                    out.append(
                        UdpFlow(
                            local_port=lport,
                            remote_ip=rip,
                            remote_port=rport,
                            local_ip=lip,
                            packets=pkts,
                            bytes_total=total_b,
                            last_seen=last_seen,
                        )
                    )
        out.sort(key=lambda f: (-f.packets, -f.bytes_total, f.remote_ip, f.remote_port))
        return out


_DEFAULT_SNIFFER: UdpFlowSniffer | None = None
_SNIFFER_LOCK = threading.Lock()


def default_udp_sniffer() -> UdpFlowSniffer:
    global _DEFAULT_SNIFFER
    with _SNIFFER_LOCK:
        if _DEFAULT_SNIFFER is None:
            _DEFAULT_SNIFFER = UdpFlowSniffer()
        return _DEFAULT_SNIFFER


def stop_default_sniffer() -> None:
    global _DEFAULT_SNIFFER
    with _SNIFFER_LOCK:
        sniffer = _DEFAULT_SNIFFER
    if sniffer is not None:
        sniffer.stop()
