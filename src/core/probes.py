"""UDP latency probes against AWS GameLift public ping beacons (port 7770)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import ipaddress
from itertools import pairwise
import math
import secrets
import socket
import statistics
import struct
import sys
import threading
import time

PORT = 7770
IP_UNICAST_IF = 31
TIMEOUT = 1.0
MIN_INTERVAL = 1.0 / 3.0
INTERVAL = 0.35
POLL_SLICE = 0.05

TARGETS: dict[str, str] = {
    'Tokyo': 'gamelift-ping.ap-northeast-1.api.aws',
    'Seoul': 'gamelift-ping.ap-northeast-2.api.aws',
    'Singapore': 'gamelift-ping.ap-southeast-1.api.aws',
    'Oregon': 'gamelift-ping.us-west-2.api.aws',
    'N. California': 'gamelift-ping.us-west-1.api.aws',
    'Chicago': 'gamelift-ping-chi.us-east-1.api.aws',
    'Osaka': 'gamelift-ping.ap-northeast-3.api.aws',
    'Hong Kong': 'gamelift-ping.ap-east-1.api.aws',
    'Los Angeles': 'gamelift-ping-lax.us-west-2.api.aws',
    'Sydney': 'gamelift-ping.ap-southeast-2.api.aws',
    'Frankfurt': 'gamelift-ping.eu-central-1.api.aws',
    'London': 'gamelift-ping.eu-west-2.api.aws',
}


@dataclass(frozen=True)
class Stats:
    """Measured UDP echo statistics for a single destination."""

    sent: int
    samples: tuple[float, ...]

    @property
    def median(self) -> float | None:
        if not self.samples:
            return None
        return float(statistics.median(self.samples))

    @property
    def p95(self) -> float | None:
        if not self.samples:
            return None
        ordered = sorted(self.samples)
        return float(ordered[math.ceil(0.95 * len(ordered)) - 1])

    @property
    def jitter(self) -> float | None:
        if len(self.samples) < 2:
            return None
        diffs = [abs(b - a) for a, b in pairwise(self.samples)]
        return sum(diffs) / len(diffs)

    @property
    def loss(self) -> float:
        if self.sent <= 0:
            return 100.0
        lost = max(0, self.sent - len(self.samples))
        return (lost * 100.0) / self.sent


def _is_public_ipv4(address: str) -> bool:
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return (
        ip.is_global
        and not ip.is_multicast
        and not ip.is_private
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_reserved
        and not ip.is_unspecified
    )


def _resolve_one(host: str) -> str | None:
    try:
        infos = socket.getaddrinfo(host, PORT, socket.AF_INET, socket.SOCK_DGRAM)
    except OSError:
        return None
    for _family, _socktype, _proto, _canonname, sockaddr in infos:
        ip = sockaddr[0]
        if _is_public_ipv4(ip):
            return ip
    return None


def resolve() -> dict[str, str]:
    """Resolve each configured beacon once to a public IPv4 address.

    Targets whose DNS lookup fails or yields no public IPv4 are omitted.
    Raises RuntimeError if no target can be resolved.
    """
    with ThreadPoolExecutor(max_workers=len(TARGETS)) as pool:
        futures = {name: pool.submit(_resolve_one, host) for name, host in TARGETS.items()}
        resolved = {
            name: ip
            for name, future in futures.items()
            if (ip := future.result()) is not None
        }
    if not resolved:
        raise RuntimeError('Failed to resolve any GameLift beacon target to a public IPv4 address')
    return resolved


def _bind_interface(sock: socket.socket, source_ip: str | None = None, if_index: int | None = None) -> None:
    """Optionally bind a socket to a specific local IP and Windows interface index (IP_UNICAST_IF)."""
    if if_index is not None and sys.platform == 'win32':
        try:
            sock.setsockopt(socket.IPPROTO_IP, IP_UNICAST_IF, struct.pack('!I', int(if_index)))
        except OSError:
            pass
    if source_ip:
        sock.bind((source_ip, 0))


def _probe_target(
    address: str,
    cancel: threading.Event,
    count: int,
    name: str = '',
    on_sample=None,
    source_ip: str | None = None,
    if_index: int | None = None,
) -> Stats:
    if cancel.is_set():
        raise InterruptedError('Measurement cancelled')
    if count == 0:
        return Stats(sent=0, samples=())

    token = secrets.token_hex(4)
    interval = max(INTERVAL, MIN_INTERVAL)
    sent = 0
    samples: list[float] = []

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    except OSError:
        return Stats(sent=0, samples=())

    with sock:
        try:
            _bind_interface(sock, source_ip=source_ip, if_index=if_index)
            sock.connect((address, PORT))
        except OSError:
            if cancel.is_set():
                raise InterruptedError('Measurement cancelled')
            return Stats(sent=0, samples=())

        for seq in range(count):
            if cancel.is_set():
                raise InterruptedError('Measurement cancelled')

            payload = f'ping:{token}:{seq}'.encode('ascii')
            start = time.perf_counter()
            deadline = start + TIMEOUT
            sent += 1
            sample_rtt: float | None = None

            try:
                sock.send(payload)
                while True:
                    if cancel.is_set():
                        raise InterruptedError('Measurement cancelled')
                    remaining = deadline - time.perf_counter()
                    if remaining <= 0:
                        break
                    sock.settimeout(min(remaining, POLL_SLICE))
                    try:
                        reply = sock.recv(512)
                    except TimeoutError:
                        continue
                    if reply == payload:
                        elapsed_ms = (time.perf_counter() - start) * 1000.0
                        if elapsed_ms >= 0.0:
                            samples.append(elapsed_ms)
                            sample_rtt = elapsed_ms
                        break
            except InterruptedError:
                raise
            except OSError:
                pass

            if on_sample is not None:
                try:
                    on_sample(name, seq, sample_rtt)
                except Exception:
                    pass

            if seq + 1 < count:
                wait_for = (start + interval) - time.perf_counter()
                if wait_for > 0:
                    if cancel.wait(wait_for):
                        raise InterruptedError('Measurement cancelled')
                elif cancel.is_set():
                    raise InterruptedError('Measurement cancelled')

    if cancel.is_set():
        raise InterruptedError('Measurement cancelled')
    return Stats(sent=sent, samples=tuple(samples))


def probe_once(
    address: str,
    timeout: float = TIMEOUT,
    *,
    source_ip: str | None = None,
    if_index: int | None = None,
) -> float | None:
    """Send a single UDP echo probe to a validated IPv4 address and return RTT in ms."""
    try:
        target = str(ipaddress.IPv4Address(address))
    except ValueError:
        return None
    token = secrets.token_hex(4)
    payload = f'ping:{token}:0'.encode('ascii')
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            _bind_interface(sock, source_ip=source_ip, if_index=if_index)
            sock.connect((target, PORT))
            start = time.perf_counter()
            deadline = start + timeout
            sock.send(payload)
            while True:
                remaining = deadline - time.perf_counter()
                if remaining <= 0:
                    return None
                sock.settimeout(min(remaining, POLL_SLICE))
                try:
                    reply = sock.recv(512)
                except TimeoutError:
                    continue
                if reply == payload:
                    elapsed_ms = (time.perf_counter() - start) * 1000.0
                    return elapsed_ms if elapsed_ms >= 0.0 else 0.0
    except OSError:
        return None


def measure(
    addresses: dict[str, str],
    cancel: threading.Event,
    count: int = 8,
    on_sample=None,
    *,
    source_ip: str | None = None,
    if_index: int | None = None,
) -> dict[str, Stats]:
    """Probe resolved IPv4 addresses in parallel without performing DNS lookups."""
    if count < 0:
        raise ValueError(f'count must be >= 0, got {count}')
    if cancel.is_set():
        raise InterruptedError('Measurement cancelled')

    validated: dict[str, str] = {}
    for name, address in addresses.items():
        try:
            validated[name] = str(ipaddress.IPv4Address(address))
        except ValueError as exc:
            raise ValueError(f'Expected IPv4 address for {name!r}, got {address!r}') from exc

    if not validated:
        return {}

    with ThreadPoolExecutor(max_workers=len(validated)) as pool:
        futures = {
            name: pool.submit(_probe_target, ip, cancel, count, name, on_sample, source_ip, if_index)
            for name, ip in validated.items()
        }
        results = {name: future.result() for name, future in futures.items()}

    if cancel.is_set():
        raise InterruptedError('Measurement cancelled')
    return results


def best(results: dict[str, dict[str, Stats]], target: str) -> str | None:
    """Select the lowest-median reliable route for a target.

    A route is reliable when it has at least 3 responses and <= 10% loss.
    Ties break by loss, then p95, then preferring 'direct'.
    """
    candidates: list[tuple[tuple[float, float, float, bool], str]] = []
    for route, target_results in results.items():
        if not target_results:
            continue
        stats = target_results.get(target)
        if stats is None or stats.sent <= 0 or len(stats.samples) < 3:
            continue
        if (stats.sent - len(stats.samples)) * 10 > stats.sent:
            continue
        median = stats.median
        p95 = stats.p95
        if median is None or p95 is None:
            continue
        candidates.append(((median, stats.loss, p95, route != 'direct'), route))

    if not candidates:
        return None
    return min(candidates, key=lambda item: item[0])[1]
