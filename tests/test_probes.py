"""Behavior tests for probes.py (no real network access)."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
import socket
import threading
import unittest
from unittest.mock import patch

import probes


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start
        self._lock = threading.Lock()

    def perf_counter(self) -> float:
        with self._lock:
            return self.now

    def advance(self, seconds: float) -> None:
        with self._lock:
            self.now += seconds


class StatsTests(unittest.TestCase):
    def test_targets_contract(self) -> None:
        expected = [
            'Tokyo',
            'Seoul',
            'Singapore',
            'Oregon',
            'N. California',
            'Chicago',
            'Osaka',
            'Hong Kong',
            'Los Angeles',
            'Sydney',
            'Frankfurt',
            'London',
        ]
        self.assertEqual(list(probes.TARGETS.keys()), expected)
        for host in probes.TARGETS.values():
            self.assertTrue(host.endswith('.api.aws'), host)
            self.assertIn('gamelift-ping', host)

    def test_stats_properties_and_immutability(self) -> None:
        empty = probes.Stats(sent=8, samples=())
        self.assertIsNone(empty.median)
        self.assertIsNone(empty.p95)
        self.assertIsNone(empty.jitter)
        self.assertEqual(empty.loss, 100.0)
        self.assertEqual(probes.Stats(sent=0, samples=()).loss, 100.0)

        single = probes.Stats(sent=4, samples=(12.5,))
        self.assertEqual(single.median, 12.5)
        self.assertEqual(single.p95, 12.5)
        self.assertIsNone(single.jitter)
        self.assertEqual(single.loss, 75.0)

        full = probes.Stats(sent=8, samples=(10.0, 20.0, 15.0, 30.0, 25.0, 40.0, 35.0, 50.0))
        self.assertEqual(full.median, 27.5)
        self.assertEqual(full.p95, 50.0)
        self.assertAlmostEqual(full.jitter, (10 + 5 + 15 + 5 + 15 + 5 + 15) / 7)
        self.assertEqual(full.loss, 0.0)

        with self.assertRaises(FrozenInstanceError):
            full.sent = 9  # type: ignore[misc]


class ResolveTests(unittest.TestCase):
    def test_resolve_filters_non_public_and_omits_failures(self) -> None:
        calls: list[str] = []

        def fake_getaddrinfo(host: str, port: int, family: int = 0, socktype: int = 0):
            calls.append(host)
            self.assertEqual(port, probes.PORT)
            self.assertEqual(family, socket.AF_INET)
            self.assertEqual(socktype, socket.SOCK_DGRAM)
            if host == probes.TARGETS['Tokyo']:
                return [
                    (socket.AF_INET, socket.SOCK_DGRAM, 0, '', ('198.18.0.1', port)),
                    (socket.AF_INET, socket.SOCK_DGRAM, 0, '', ('10.0.0.1', port)),
                    (socket.AF_INET, socket.SOCK_DGRAM, 0, '', ('52.192.1.10', port)),
                ]
            if host == probes.TARGETS['Seoul']:
                return [
                    (socket.AF_INET, socket.SOCK_DGRAM, 0, '', ('100.64.0.5', port)),
                    (socket.AF_INET, socket.SOCK_DGRAM, 0, '', ('224.0.0.1', port)),
                ]
            if host == probes.TARGETS['Osaka']:
                return [(socket.AF_INET, socket.SOCK_DGRAM, 0, '', ('15.168.1.20', port))]
            raise socket.gaierror('DNS failure')

        with patch.object(probes.socket, 'getaddrinfo', side_effect=fake_getaddrinfo):
            resolved = probes.resolve()

        self.assertEqual(resolved, {'Tokyo': '52.192.1.10', 'Osaka': '15.168.1.20'})
        self.assertEqual(len(calls), len(probes.TARGETS))

    def test_resolve_raises_when_all_fail(self) -> None:
        with patch.object(probes.socket, 'getaddrinfo', side_effect=socket.gaierror('offline')):
            with self.assertRaises(RuntimeError):
                probes.resolve()


class MeasureTests(unittest.TestCase):
    def test_measure_rejects_hostname_without_dns(self) -> None:
        with patch.object(probes.socket, 'getaddrinfo', side_effect=AssertionError('no DNS')):
            with self.assertRaises(ValueError):
                probes.measure({'Tokyo': 'gamelift-ping.ap-northeast-1.api.aws'}, threading.Event())

    def test_measure_echo_mismatch_timeout_error_and_rate_limit(self) -> None:
        clock = FakeClock()
        send_times: list[float] = []

        class FakeEvent(threading.Event):
            def wait(self, timeout: float | None = None) -> bool:
                if timeout is not None and timeout > 0:
                    clock.advance(timeout)
                return self.is_set()

        class FakeSocket:
            def __init__(self, *_args, **_kwargs) -> None:
                self.peer = None
                self.seq = 0
                self.last_payload = b''
                self.served_stale = False

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def connect(self, addr) -> None:
                self.peer = addr

            def settimeout(self, _timeout: float) -> None:
                pass

            def send(self, payload: bytes) -> int:
                send_times.append(clock.perf_counter())
                self.last_payload = payload
                self.seq += 1
                self.served_stale = False
                return len(payload)

            def recv(self, _bufsize: int) -> bytes:
                if self.seq == 1:
                    if not self.served_stale:
                        self.served_stale = True
                        clock.advance(0.005)
                        return b'stale-packet'
                    clock.advance(0.015)  # total 20 ms
                    return self.last_payload
                if self.seq == 2:
                    clock.advance(probes.POLL_SLICE)
                    raise TimeoutError()
                if self.seq == 3:
                    raise ConnectionResetError()
                clock.advance(0.030)  # 30 ms
                return self.last_payload

        cancel = FakeEvent()
        with (
            patch.object(probes.socket, 'socket', FakeSocket),
            patch.object(probes.time, 'perf_counter', clock.perf_counter),
        ):
            results = probes.measure({'Tokyo': '52.192.1.10'}, cancel, count=4)

        stats = results['Tokyo']
        self.assertEqual(stats.sent, 4)
        self.assertEqual(len(stats.samples), 2)
        self.assertAlmostEqual(stats.samples[0], 20.0, places=3)
        self.assertAlmostEqual(stats.samples[1], 30.0, places=3)
        self.assertEqual(stats.loss, 50.0)
        for prev, curr in zip(send_times, send_times[1:]):
            self.assertGreaterEqual(curr - prev, 1.0 / 3.0 - 1e-6)

    def test_measure_runs_destinations_in_parallel(self) -> None:
        barrier = threading.Barrier(2, timeout=2.0)

        class ParallelSocket:
            def __init__(self, *_args, **_kwargs) -> None:
                self.payload = b''

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def connect(self, _addr) -> None:
                pass

            def settimeout(self, _timeout: float) -> None:
                pass

            def send(self, payload: bytes) -> int:
                barrier.wait()
                self.payload = payload
                return len(payload)

            def recv(self, _bufsize: int) -> bytes:
                return self.payload

        with patch.object(probes.socket, 'socket', ParallelSocket):
            results = probes.measure(
                {'Tokyo': '52.192.1.10', 'Seoul': '52.78.1.10'},
                threading.Event(),
                count=1,
            )

        self.assertEqual(list(results.keys()), ['Tokyo', 'Seoul'])
        self.assertEqual(len(results['Tokyo'].samples), 1)
        self.assertEqual(len(results['Seoul'].samples), 1)

    def test_measure_cancellation_before_and_during(self) -> None:
        pre_cancelled = threading.Event()
        pre_cancelled.set()
        with patch.object(probes.socket, 'socket', side_effect=AssertionError('should not open')):
            with self.assertRaises(InterruptedError):
                probes.measure({'Tokyo': '52.192.1.10'}, pre_cancelled, count=4)

        cancel = threading.Event()
        started = threading.Event()

        class HangingSocket:
            def __init__(self, *_args, **_kwargs) -> None:
                pass

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def connect(self, _addr) -> None:
                pass

            def settimeout(self, _timeout: float) -> None:
                pass

            def send(self, payload: bytes) -> int:
                started.set()
                return len(payload)

            def recv(self, _bufsize: int) -> bytes:
                cancel.wait(0.05)
                raise TimeoutError()

        def trigger_cancel() -> None:
            started.wait(1.0)
            cancel.set()

        canceller = threading.Thread(target=trigger_cancel)
        canceller.start()
        try:
            with patch.object(probes.socket, 'socket', HangingSocket):
                with self.assertRaises(InterruptedError):
                    probes.measure({'Tokyo': '52.192.1.10'}, cancel, count=4)
        finally:
            canceller.join(timeout=1.0)


class BestRouteTests(unittest.TestCase):
    def test_reliability_and_lowest_median(self) -> None:
        results = {
            'too-few': {'Tokyo': probes.Stats(sent=2, samples=(5.0, 5.0))},
            'too-lossy': {'Tokyo': probes.Stats(sent=8, samples=(10.0,) * 7)},  # 12.5% loss
            'edge-ok': {'Tokyo': probes.Stats(sent=10, samples=(25.0,) * 9)},   # 10.0% loss
            'fast-ok': {'Tokyo': probes.Stats(sent=8, samples=(18.0,) * 8)},    # 0.0% loss
            'missing': {},
        }
        self.assertEqual(probes.best(results, 'Tokyo'), 'fast-ok')
        self.assertIsNone(probes.best(results, 'Seoul'))

    def test_tie_breakers_loss_then_p95_then_direct(self) -> None:
        # Tie on median -> lower loss wins
        loss_tie = {
            'vpn-a': {'Tokyo': probes.Stats(sent=10, samples=(20.0,) * 9)},
            'vpn-b': {'Tokyo': probes.Stats(sent=10, samples=(20.0,) * 10)},
        }
        self.assertEqual(probes.best(loss_tie, 'Tokyo'), 'vpn-b')

        # Tie on median and loss -> lower p95 wins
        p95_tie = {
            'vpn-a': {'Tokyo': probes.Stats(sent=4, samples=(19.0, 20.0, 20.0, 40.0))},
            'vpn-b': {'Tokyo': probes.Stats(sent=4, samples=(19.0, 20.0, 20.0, 25.0))},
        }
        self.assertEqual(probes.best(p95_tie, 'Tokyo'), 'vpn-b')

        # Tie on median, loss, and p95 -> prefer 'direct' regardless of order
        direct_tie = {
            'vpn-a': {'Tokyo': probes.Stats(sent=4, samples=(20.0, 20.0, 20.0, 22.0))},
            'direct': {'Tokyo': probes.Stats(sent=4, samples=(20.0, 20.0, 20.0, 22.0))},
        }
        self.assertEqual(probes.best(direct_tie, 'Tokyo'), 'direct')

    def test_missing_and_unreliable_return_none(self) -> None:
        self.assertIsNone(probes.best({}, 'Tokyo'))
        self.assertIsNone(
            probes.best({'direct': {'Tokyo': probes.Stats(sent=8, samples=())}}, 'Tokyo')
        )


if __name__ == '__main__':
    unittest.main()
