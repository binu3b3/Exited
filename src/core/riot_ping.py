"""Single-IP ICMP IPv4 ping probe for an optional user-supplied Riot LoL NA server."""

from __future__ import annotations

import ipaddress
import locale
import math
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

from probes import Stats

TIMEOUT = 1.0
PROCESS_TIMEOUT = 2.0
INTERVAL = 0.25
POLL_SLICE = 0.05

_IPV4_LITERAL_RE = re.compile(r'\d{1,3}(?:\.\d{1,3}){3}', re.ASCII)
_IPV4_TOKEN_RE = re.compile(r'(?<![0-9.])\d{1,3}(?:\.\d{1,3}){3}(?![0-9.])', re.ASCII)
_TTL_RE = re.compile(r'(?<![A-Za-z0-9_])ttl\s*=\s*(\d{1,3})(?![0-9])', re.IGNORECASE | re.ASCII)
_RTT_RE = re.compile(r'([=<])\s*(\d+(?:[.,]\d+)?)\s*ms(?![A-Za-z])', re.IGNORECASE | re.ASCII)


def validate(ip: str) -> str:
    """Validate a single global unicast IPv4 literal and return its canonical form."""
    if not isinstance(ip, str):
        raise ValueError('공인 IPv4 주소를 하나만 입력하세요.')
    text = ip.strip()
    if not text:
        raise ValueError('공인 IPv4 주소를 입력하세요.')
    if not _IPV4_LITERAL_RE.fullmatch(text):
        raise ValueError('호스트 이름, 대역(CIDR), IPv6가 아닌 단일 IPv4 주소만 입력하세요.')
    try:
        addr = ipaddress.IPv4Address(text)
    except ValueError as exc:
        raise ValueError('올바른 IPv4 주소 형식이 아닙니다.') from exc
    if not (
        addr.is_global
        and not addr.is_multicast
        and not addr.is_private
        and not addr.is_loopback
        and not addr.is_link_local
        and not addr.is_reserved
        and not addr.is_unspecified
    ):
        raise ValueError('사설, 루프백, 멀티캐스트, 예약 대역이 아닌 공인 IPv4 주소만 입력하세요.')
    return str(addr)


def _ping_executable(platform: str = sys.platform) -> str:
    if platform == 'win32':
        from windows_tools import system_tool
        return system_tool('ping.exe')
    if platform == 'darwin':
        return '/sbin/ping' if Path('/sbin/ping').is_file() else 'ping'
    for candidate in ('/bin/ping', '/usr/bin/ping'):
        if Path(candidate).is_file():
            return candidate
    return 'ping'


def _build_command(
    ip: str,
    timeout_s: float = TIMEOUT,
    platform: str = sys.platform,
) -> list[str]:
    exe = _ping_executable(platform)
    timeout_ms = max(1, int(round(timeout_s * 1000)))
    if platform == 'win32':
        return [exe, '-4', '-n', '1', '-w', str(timeout_ms), ip]
    if platform == 'darwin':
        return [exe, '-n', '-c', '1', '-W', str(timeout_ms), ip]
    timeout_sec = max(1, math.ceil(timeout_s))
    return [exe, '-4', '-n', '-c', '1', '-W', str(timeout_sec), ip]


def _decode_output(raw: bytes) -> str:
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        enc = 'oem' if sys.platform == 'win32' else (locale.getpreferredencoding(False) or 'utf-8')
        return raw.decode(enc, errors='replace')


def _parse_reply(text: str, ip: str) -> float | None:
    """Extract RTT in ms from a single-packet ping output if and only if target replied."""
    for line in text.splitlines():
        parts = re.split(r'[:：]', line, maxsplit=1)
        if len(parts) != 2:
            continue
        prefix, body = parts
        # Responder must be exclusively the target IP, with no nested/other IP in body.
        if _IPV4_TOKEN_RE.findall(prefix) != [ip] or _IPV4_TOKEN_RE.search(body):
            continue
        ttl_matches = _TTL_RE.findall(body)
        if len(ttl_matches) != 1 or not (1 <= int(ttl_matches[0]) <= 255):
            continue
        rtt_matches = _RTT_RE.findall(body)
        if len(rtt_matches) != 1:
            continue
        op, raw_value = rtt_matches[0]
        value = float(raw_value.replace(',', '.'))
        if not math.isfinite(value) or value < 0.0:
            continue
        return value * 0.5 if op == '<' else value
    return None


def _terminate(proc: subprocess.Popen[bytes]) -> None:
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=1.0)
    except (OSError, subprocess.SubprocessError):
        pass
    if proc.stdout is not None:
        try:
            proc.stdout.close()
        except OSError:
            pass


def _ping_once(ip: str, cancel: threading.Event) -> tuple[bool, float | None]:
    if cancel.is_set():
        raise InterruptedError('측정이 취소되었습니다.')

    cmd = _build_command(ip)
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if sys.platform == 'win32' else 0
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
    except OSError:
        return False, None

    deadline = time.monotonic() + PROCESS_TIMEOUT
    try:
        while True:
            if cancel.is_set():
                _terminate(proc)
                raise InterruptedError('측정이 취소되었습니다.')
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _terminate(proc)
                return True, None
            try:
                proc.wait(timeout=min(remaining, POLL_SLICE))
                break
            except subprocess.TimeoutExpired:
                continue

        raw = proc.stdout.read() if proc.stdout is not None else b''
        if cancel.is_set():
            raise InterruptedError('측정이 취소되었습니다.')
        if proc.returncode != 0:
            return True, None
        return True, _parse_reply(_decode_output(raw), ip)
    finally:
        if proc.poll() is None:
            _terminate(proc)
        elif proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass


def measure(ip: str, cancel: threading.Event, count: int = 10) -> Stats:
    """Measure ICMP IPv4 latency to a single public IPv4 address using OS ping."""
    target = validate(ip)
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError('측정 횟수는 0 이상의 정수여야 합니다.')
    if cancel.is_set():
        raise InterruptedError('측정이 취소되었습니다.')
    if count == 0:
        return Stats(sent=0, samples=())

    sent = 0
    samples: list[float] = []
    for seq in range(count):
        if cancel.is_set():
            raise InterruptedError('측정이 취소되었습니다.')
        start = time.monotonic()
        ok, rtt = _ping_once(target, cancel)
        if not ok:
            break
        sent += 1
        if rtt is not None:
            samples.append(rtt)

        if seq + 1 < count:
            wait_for = (start + INTERVAL) - time.monotonic()
            if wait_for > 0:
                if cancel.wait(wait_for):
                    raise InterruptedError('측정이 취소되었습니다.')
            elif cancel.is_set():
                raise InterruptedError('측정이 취소되었습니다.')

    if cancel.is_set():
        raise InterruptedError('측정이 취소되었습니다.')
    return Stats(sent=sent, samples=tuple(samples))
