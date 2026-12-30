"""Behavior tests for riot_ping.py (validation, localization-independent parsing, timeout/cancel)."""

from __future__ import annotations

import io
import re
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

from probes import Stats
import riot_ping

_HANGUL_RE = re.compile(r'[가-힣]')


class FakeProcess:
    def __init__(
        self,
        stdout: bytes = b'',
        returncode: int = 0,
        *,
        hang: bool = False,
        on_wait=None,
    ) -> None:
        self.stdout = io.BytesIO(stdout)
        self._final_rc = returncode
        self.returncode: int | None = None
        self.hang = hang
        self.on_wait = on_wait
        self.killed = False

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        if self.on_wait is not None:
            self.on_wait(self, timeout)
        if self.killed:
            self.returncode = -9
            return self.returncode
        if self.hang:
            raise subprocess.TimeoutExpired(cmd='ping', timeout=timeout or 0)
        self.returncode = self._final_rc
        return self.returncode

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9


class ValidateTests(unittest.TestCase):
    def test_accepts_global_unicast_ipv4(self) -> None:
        self.assertEqual(riot_ping.validate('1.1.1.1'), '1.1.1.1')
        self.assertEqual(riot_ping.validate(' 104.160.131.3 \r\n'), '104.160.131.3')

    def test_rejects_invalid_and_non_public_inputs_with_korean_message(self) -> None:
        bad_inputs = [
            '',
            '   ',
            None,
            12345,
            'riot.com',
            'localhost',
            '1.1.1.1/32',
            '104.160.131.0/24',
            '1.1.1.1-1.1.1.5',
            '1.1.1.1 8.8.8.8',
            '1.1.1.1:80',
            '::1',
            '2606:4700:4700::1111',
            '001.1.1.1',
            '256.1.1.1',
            '١.1.1.1',
            '1.1.1.1 & calc',
            '0.0.0.0',
            '0.1.2.3',
            '10.0.0.1',
            '100.64.0.1',
            '127.0.0.1',
            '169.254.1.1',
            '172.16.0.1',
            '192.0.0.1',
            '192.0.2.1',
            '192.168.1.1',
            '198.18.0.1',
            '198.51.100.1',
            '203.0.113.1',
            '224.0.0.1',
            '239.255.255.250',
            '240.0.0.1',
            '255.255.255.255',
        ]
        for value in bad_inputs:
            with self.subTest(value=value):
                with self.assertRaises(ValueError) as ctx:
                    riot_ping.validate(value)  # type: ignore[arg-type]
                self.assertRegex(str(ctx.exception), _HANGUL_RE)


class ParseReplyTests(unittest.TestCase):
    def test_parses_localized_windows_and_unix_replies(self) -> None:
        cases = [
            (
                '104.160.131.3',
                '104.160.131.3 32바이트 데이터 사용:\r\n'
                '104.160.131.3의 응답: 바이트=32 시간=142ms TTL=54\r\n'
                '104.160.131.3 Ping 통계:\r\n'
                '    최소 = 142ms, 최대 = 142ms, 평균 = 142ms\r\n',
                142.0,
            ),
            (
                '1.1.1.1',
                '1.1.1.1의 응답: 바이트=32 시간<1ms TTL=59\r\n',
                0.5,
            ),
            (
                '1.1.1.1',
                'Reply from 1.1.1.1: bytes=32 time=2ms TTL=59\r\n',
                2.0,
            ),
            (
                '1.1.1.1',
                'Reply from 1.1.1.1: bytes=32 time<1ms TTL=59\r\n',
                0.5,
            ),
            (
                '104.160.131.3',
                '104.160.131.3 からの応答: バイト数 =32 時間 =48ms TTL=54\r\n',
                48.0,
            ),
            (
                '104.160.131.3',
                'Réponse de 104.160.131.3 : octets=32 temps=48,5 ms TTL=54\r\n',
                48.5,
            ),
            (
                '104.160.131.3',
                '64 bytes from 104.160.131.3: icmp_seq=1 ttl=54 time=48.3 ms\n',
                48.3,
            ),
            (
                '104.160.131.3',
                '64 bytes from 104.160.131.3: icmp_seq=0 ttl=54 time=48.345 ms\n',
                48.345,
            ),
        ]
        for ip, text, expected in cases:
            with self.subTest(text=text.splitlines()[0]):
                self.assertAlmostEqual(riot_ping._parse_reply(text, ip), expected)  # type: ignore[arg-type]

    def test_rejects_unreachable_nested_wrong_ip_and_summary_lines(self) -> None:
        target = '1.1.1.1'
        rejected = [
            '요청 시간이 만료되었습니다.\r\n',
            'Request timed out.\r\n',
            '192.168.1.1의 응답: 대상 호스트에 연결할 수 없습니다.\r\n',
            '1.1.1.1의 응답: 대상 호스트에 연결할 수 없습니다.\r\n',
            'Reply from 192.168.1.1: Destination host unreachable.\r\n',
            '10.0.0.1의 응답: 전송 중 TTL이 만료되었습니다.\r\n',
            'Reply from 192.168.1.1: original dst 1.1.1.1 time=3ms TTL=64\r\n',
            'Reply from 1.1.1.1 via 192.168.1.1: bytes=32 time=3ms TTL=64\r\n',
            'Reply from 1.1.1.1: redirect 192.168.1.1 time=3ms TTL=64\r\n',
            (
                '92 bytes from 192.168.1.1: Destination Host Unreachable\n'
                'Vr HL TOS  Len   ID Flg  off TTL Pro  cks      Src      Dst\n'
                ' 4  5  00 5400 1a2b   0 0000  3f  01 1234 192.168.1.50  1.1.1.1\n'
            ),
            'Reply from 1.1.1.10: bytes=32 time=2ms TTL=59\r\n',
            'Reply from 21.1.1.1: bytes=32 time=2ms TTL=59\r\n',
            '    최소 = 2ms, 최대 = 2ms, 평균 = 2ms\r\n',
            '    Minimum = 2ms, Maximum = 2ms, Average = 2ms\r\n',
            'Reply from 1.1.1.1: bytes=32 time=2ms TTL=0\r\n',
            'Reply from 1.1.1.1: bytes=32 time=2ms TTL=300\r\n',
        ]
        for text in rejected:
            with self.subTest(text=text.splitlines()[0]):
                self.assertIsNone(riot_ping._parse_reply(text, target))

    def test_decodes_cp949_korean_ping_output(self) -> None:
        raw = '104.160.131.3의 응답: 바이트=32 시간=135ms TTL=54\r\n'.encode('cp949')
        text = riot_ping._decode_output(raw)
        self.assertAlmostEqual(riot_ping._parse_reply(text, '104.160.131.3'), 135.0)  # type: ignore[arg-type]


class CommandTests(unittest.TestCase):
    def test_build_command_flags_by_platform(self) -> None:
        win = riot_ping._build_command('1.1.1.1', 1.0, platform='win32')
        self.assertEqual(win[1:], ['-4', '-n', '1', '-w', '1000', '1.1.1.1'])

        mac = riot_ping._build_command('1.1.1.1', 1.0, platform='darwin')
        self.assertEqual(mac[1:], ['-n', '-c', '1', '-W', '1000', '1.1.1.1'])

        linux = riot_ping._build_command('1.1.1.1', 1.0, platform='linux')
        self.assertEqual(linux[1:], ['-4', '-n', '-c', '1', '-W', '1', '1.1.1.1'])


class MeasureTests(unittest.TestCase):
    def test_measure_mixed_replies_unreachable_timeout_and_subprocess_safety(self) -> None:
        now = [100.0]

        def fake_monotonic() -> float:
            return now[0]

        class FastEvent(threading.Event):
            def wait(self, timeout: float | None = None) -> bool:
                if timeout and timeout > 0:
                    now[0] += timeout
                return self.is_set()

        def hang_advance(_proc: FakeProcess, timeout: float | None) -> None:
            now[0] += (timeout or riot_ping.POLL_SLICE) + 0.01

        procs = [
            FakeProcess('1.1.1.1의 응답: 바이트=32 시간=20ms TTL=59\r\n'.encode('cp949'), 0),
            FakeProcess('192.168.1.1의 응답: 대상 호스트에 연결할 수 없습니다.\r\n'.encode('cp949'), 0),
            FakeProcess('요청 시간이 만료되었습니다.\r\n'.encode('cp949'), 1),
            FakeProcess(b'', 0, hang=True, on_wait=hang_advance),
            FakeProcess(b'Reply from 1.1.1.1: bytes=32 time<1ms TTL=59\r\n', 0),
        ]
        seen_kwargs: list[dict] = []

        def fake_popen(cmd, **kwargs):
            self.assertIsInstance(cmd, list)
            self.assertNotIn('shell', kwargs)
            self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
            if sys.platform == 'win32':
                self.assertEqual(kwargs['creationflags'], subprocess.CREATE_NO_WINDOW)
            seen_kwargs.append(kwargs)
            return procs.pop(0)

        hung_proc = procs[3]
        with (
            patch.object(riot_ping.subprocess, 'Popen', side_effect=fake_popen),
            patch.object(riot_ping.time, 'monotonic', side_effect=fake_monotonic),
        ):
            stats = riot_ping.measure(' 1.1.1.1 ', FastEvent(), count=5)

        self.assertIsInstance(stats, Stats)
        self.assertEqual(stats.sent, 5)
        self.assertEqual(stats.samples, (20.0, 0.5))
        self.assertEqual(stats.loss, 60.0)
        self.assertTrue(hung_proc.killed)
        self.assertEqual(len(seen_kwargs), 5)

    def test_measure_validation_zero_count_and_oserror(self) -> None:
        with patch.object(riot_ping.subprocess, 'Popen', side_effect=AssertionError('no spawn')):
            with self.assertRaises(ValueError):
                riot_ping.measure('192.168.1.1', threading.Event(), count=3)
            with self.assertRaises(ValueError):
                riot_ping.measure('1.1.1.1', threading.Event(), count=-1)
            with self.assertRaises(ValueError):
                riot_ping.measure('1.1.1.1', threading.Event(), count=True)  # type: ignore[arg-type]
            self.assertEqual(
                riot_ping.measure('1.1.1.1', threading.Event(), count=0),
                Stats(sent=0, samples=()),
            )

        with patch.object(riot_ping.subprocess, 'Popen', side_effect=FileNotFoundError('ping')):
            self.assertEqual(
                riot_ping.measure('1.1.1.1', threading.Event(), count=3),
                Stats(sent=0, samples=()),
            )

    def test_measure_cancellation_before_during_and_between_probes(self) -> None:
        pre = threading.Event()
        pre.set()
        with patch.object(riot_ping.subprocess, 'Popen', side_effect=AssertionError('no spawn')):
            with self.assertRaises(InterruptedError):
                riot_ping.measure('1.1.1.1', pre, count=3)

        # Cancel mid-ping: child process must be killed promptly.
        cancel = threading.Event()
        started = threading.Event()

        def on_wait(_proc: FakeProcess, _timeout: float | None) -> None:
            started.set()
            cancel.wait(0.05)

        hanging = FakeProcess(b'', 0, hang=True, on_wait=on_wait)

        def trigger() -> None:
            started.wait(1.0)
            cancel.set()

        t = threading.Thread(target=trigger)
        t.start()
        try:
            with patch.object(riot_ping.subprocess, 'Popen', return_value=hanging):
                with self.assertRaises(InterruptedError):
                    riot_ping.measure('1.1.1.1', cancel, count=3)
        finally:
            t.join(timeout=1.0)
        self.assertTrue(hanging.killed)

        # Cancel during inter-probe wait.
        class CancelOnWait(threading.Event):
            def wait(self, timeout: float | None = None) -> bool:
                self.set()
                return True

        between = CancelOnWait()
        ok_proc = FakeProcess(b'Reply from 1.1.1.1: bytes=32 time=5ms TTL=59\r\n', 0)
        with patch.object(riot_ping.subprocess, 'Popen', return_value=ok_proc):
            with self.assertRaises(InterruptedError):
                riot_ping.measure('1.1.1.1', between, count=3)


if __name__ == '__main__':
    unittest.main()
