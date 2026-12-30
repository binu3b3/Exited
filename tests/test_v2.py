"""Comprehensive unit & integration tests for RoutePilot 2.0 core functionality."""
from __future__ import annotations

from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, Mock, patch

import catalog
from catalog import Server
import controller
import engine
import monitor
import probes
import scanner
import tunnel
import vault

LOGIN = vault.Login('test-nord-user', 'test-nord-pass')

SAMPLE_SERVERS = [
    # Tokyo GSL subnets (fast ~86-87ms)
    Server('jp1245.nordvpn.com', '187.15.134.20', 'Tokyo', 12),
    Server('jp1246.nordvpn.com', '187.15.134.21', 'Tokyo', 25),
    Server('jp1256.nordvpn.com', '187.15.135.46', 'Tokyo', 14),
    Server('jp1285.nordvpn.com', '187.15.136.35', 'Tokyo', 11),
    # Tokyo non-GSL subnets (slow ~140-145ms)
    Server('jp864.nordvpn.com', '186.247.40.184', 'Tokyo', 10),
    Server('jp848.nordvpn.com', '186.247.39.147', 'Tokyo', 9),
    # Seoul subnets
    Server('kr204.nordvpn.com', '187.15.98.110', 'Seoul', 18),
    Server('kr174.nordvpn.com', '187.15.99.87', 'Seoul', 15),
    # Singapore subnets
    Server('sg695.nordvpn.com', '187.15.102.66', 'Singapore', 12),
    Server('sg644.nordvpn.com', '187.15.101.140', 'Singapore', 10),
    # Seattle & Vancouver
    Server('us13822.nordvpn.com', '187.15.92.16', 'Seattle', 19),
    Server('ca2228.nordvpn.com', '187.15.153.12', 'Vancouver', 14),
    # Taipei (hidden fast Asia relay)
    Server('tw222.nordvpn.com', '187.15.122.118', 'Taipei', 8),
    # Chicago
    Server('us9001.nordvpn.com', '187.15.70.11', 'Chicago', 16),
]

FAKE_ENTRANCE_RTT = {
    '187.15.134.20': 86.0,
    '187.15.134.21': 86.5,
    '187.15.135.46': 87.0,
    '187.15.136.35': 86.2,
    '186.247.40.184': 140.0,
    '186.247.39.147': 142.0,
    '187.15.98.110': 139.0,
    '187.15.99.87': 149.0,
    '187.15.102.66': 152.0,
    '187.15.101.140': 235.0,
    '187.15.92.16': 5.0,
    '187.15.153.12': 6.0,
    '187.15.122.118': 116.0,
    '187.15.70.11': 55.0,
}


def fake_probe_entrance(ip: str, cancel: threading.Event):
    if cancel.is_set():
        raise InterruptedError
    rtt = FAKE_ENTRANCE_RTT.get(ip)
    return (rtt, 'icmp') if rtt is not None else (None, 'none')


class FakeTunnel:
    def __init__(self, fail_hosts: set[str] | None = None):
        self.proc = None
        self.local = None
        self.routed_ok = True
        self.fail_hosts = set(fail_hosts or ())
        self.started_configs: list[str] = []

    def alive(self):
        return self.proc is not None

    def start(self, exe, config, login, cancel):
        self.started_configs.append(config)
        for bad in self.fail_hosts:
            if bad in config:
                raise tunnel.RouteError(f'Simulated failure for {bad}')
        self.proc = True
        self.local = '10.8.0.2'
        self.routed_ok = True

    def routed(self, addresses):
        return bool(self.proc) and self.routed_ok

    def stop(self):
        self.proc = self.local = None


class ScannerTests(unittest.TestCase):
    def test_collect_subnet_representatives_deduplicates_24_and_picks_lowest_load(self):
        reps = scanner.collect_subnet_representatives(SAMPLE_SERVERS, 'Tokyo')
        hosts = [s.host for s, _ in reps]
        # jp1245 (load 12) and jp1246 (load 25) share 187.15.134.x -> only jp1245 picked
        self.assertIn('jp1245.nordvpn.com', hosts)
        self.assertNotIn('jp1246.nordvpn.com', hosts)

    def test_prescreen_tokyo_automatically_discovers_fast_gsl_subnets_without_hardcoding(self):
        cancel = threading.Event()
        champions, all_res = scanner.prescreen_candidates(
            SAMPLE_SERVERS, 'Tokyo', cancel, limit=3, probe_fn=fake_probe_entrance,
        )
        champ_hosts = [s.host for s in champions]
        self.assertEqual(len(champ_hosts), 3)
        # Must pick fast GSL Tokyo subnets (86.0 / 86.2) over slow non-GSL Tokyo (140ms)
        self.assertNotIn('jp864.nordvpn.com', champ_hosts)
        self.assertNotIn('jp848.nordvpn.com', champ_hosts)
        self.assertIn('jp1245.nordvpn.com', champ_hosts)
        self.assertIn('jp1285.nordvpn.com', champ_hosts)
        self.assertGreaterEqual(len(all_res), 5)

    def test_prescreen_seoul_includes_both_seoul_and_fast_tokyo_relay(self):
        cancel = threading.Event()
        champions, _ = scanner.prescreen_candidates(
            SAMPLE_SERVERS, 'Seoul', cancel, limit=3, probe_fn=fake_probe_entrance,
        )
        cities = {s.city for s in champions}
        self.assertIn('Seoul', cities)
        self.assertIn('Tokyo', cities)
        # Fastest Seoul subnet (kr204 139ms) beats slower kr174 (149ms)
        self.assertIn('kr204.nordvpn.com', [s.host for s in champions])

    def test_prescreen_respects_custom_pinned_hosts_first(self):
        cancel = threading.Event()
        champions, _ = scanner.prescreen_candidates(
            SAMPLE_SERVERS, 'Tokyo', cancel, limit=3,
            custom_hosts=['jp864.nordvpn.com'], probe_fn=fake_probe_entrance,
        )
        self.assertEqual(champions[0].host, 'jp864.nordvpn.com')

    def test_prescreen_cancellation_raises_interrupted(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(InterruptedError):
            scanner.prescreen_candidates(SAMPLE_SERVERS, 'Tokyo', cancel, probe_fn=fake_probe_entrance)

    def test_probe_entrance_falls_back_to_tcp443_when_icmp_fails(self):
        cancel = threading.Event()
        fake_sock = MagicMock()
        fake_sock.__enter__.return_value = fake_sock
        with patch('scanner.win32_icmp_ping', return_value=None), \
             patch('scanner.riot_ping._ping_once', return_value=(False, None)), \
             patch('scanner.socket.create_connection', return_value=fake_sock):
            rtt, method = scanner.probe_entrance('187.15.134.20', cancel)
        self.assertEqual(method, 'tcp443')
        self.assertIsNotNone(rtt)
        self.assertGreater(rtt, 0.0)

    def test_full_fleet_scan_instant_mode_picks_fastest_primary_city_subnets(self):
        cancel = threading.Event()
        fleet = scanner.scan_full_fleet(SAMPLE_SERVERS, cancel, probe_fn=fake_probe_entrance)
        self.assertEqual(fleet.total_servers, len(SAMPLE_SERVERS))
        # 14 servers across 13 unique /24 subnets (jp1245 & jp1246 share 187.15.134.x)
        self.assertEqual(fleet.total_subnets, 13)
        self.assertEqual(fleet.alive_subnets, 13)

        champs, _ = scanner.select_champions_from_fleet(fleet, SAMPLE_SERVERS, 'Tokyo', limit=3, instant=True)
        # All 3 instant champions for Tokyo should be the 3 fast GSL Tokyo /24 subnets!
        self.assertEqual([s.host for s in champs], [
            'jp1245.nordvpn.com',
            'jp1285.nordvpn.com',
            'jp1256.nordvpn.com',
        ])

    def test_full_fleet_scan_verify_mode_surfaces_taipei_and_tokyo_for_seoul(self):
        cancel = threading.Event()
        fleet = scanner.scan_full_fleet(SAMPLE_SERVERS, cancel, probe_fn=fake_probe_entrance)
        champs, _ = scanner.select_champions_from_fleet(fleet, SAMPLE_SERVERS, 'Seoul', limit=3, instant=False)
        cities = [s.city for s in champs]
        self.assertIn('Seoul', cities)
        self.assertIn('Tokyo', cities)
        self.assertIn('Taipei', cities)


class EngineScanTargetTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.cancel = threading.Event()
        self.eng = engine.Engine(lambda *a: self.events.append(a))
        self.vpn = self.eng.vpn = FakeTunnel()
        self.endpoints = {'Tokyo': '13.230.193.121', 'Oregon': '44.250.69.135', 'Chicago': '3.15.1.1'}
        for p in [
            patch('engine.probes.resolve', return_value=self.endpoints.copy()),
            patch('engine.tunnel.ready', return_value='openvpn.exe'),
            patch('engine.tunnel.profile', side_effect=lambda s: f'remote {s.ip} 53\n# {s.host}\n'),
            patch('engine.sources', side_effect=lambda a: dict.fromkeys(a, self.vpn.local or '192.168.1.10')),
        ]:
            p.start()
            self.addCleanup(p.stop)

    def test_scan_target_picks_fastest_vpn_and_computes_savings(self):
        srv_fast = SAMPLE_SERVERS[0]  # jp1245
        srv_slow = SAMPLE_SERVERS[4]  # jp864

        def fake_measure(addrs, cancel, count=8):
            if count == 2:  # warmup
                return {k: probes.Stats(2, (88.0, 89.0)) for k in addrs}
            if not self.vpn.proc:
                return {'Tokyo': probes.Stats(count, (240.0,) * count)}
            last_cfg = self.vpn.started_configs[-1]
            val = 86.0 if srv_fast.host in last_cfg else 142.0
            return {'Tokyo': probes.Stats(count, (val,) * count)}

        with patch('engine.probes.measure', side_effect=fake_measure):
            summary = self.eng.scan_target('Tokyo', [srv_slow, srv_fast], LOGIN, self.cancel, samples=6)

        self.assertEqual(summary['winner'], srv_fast.host)
        self.assertAlmostEqual(summary['direct_ms'], 240.0)
        self.assertAlmostEqual(summary['best_ms'], 86.0)
        self.assertAlmostEqual(summary['saved_ms'], 154.0)
        self.assertGreater(summary['saved_pct'], 60.0)
        self.assertIsNone(self.vpn.proc)

    def test_scan_target_picks_direct_when_direct_is_fastest(self):
        srv = SAMPLE_SERVERS[10]  # Seattle

        def fake_measure(addrs, cancel, count=8):
            if count == 2:
                return {k: probes.Stats(2, (18.0, 19.0)) for k in addrs}
            val = 10.0 if not self.vpn.proc else 19.0
            return {'Oregon': probes.Stats(count, (val,) * count)}

        with patch('engine.probes.measure', side_effect=fake_measure):
            summary = self.eng.scan_target('Oregon', [srv], LOGIN, self.cancel, samples=6)

        self.assertEqual(summary['winner'], engine.DIRECT)
        self.assertAlmostEqual(summary['best_ms'], 10.0)
        self.assertAlmostEqual(summary['saved_ms'], 0.0)

    def test_scan_target_preserves_verified_candidate_on_nord_rate_limit(self):
        srv_ok = SAMPLE_SERVERS[0]    # jp1245 succeeds first
        srv_throttled = SAMPLE_SERVERS[1]  # jp1246 hits NordVPN rapid-auth rejection

        orig_start = self.vpn.start
        def throttled_start(exe, config, login, cancel):
            if srv_throttled.host in config:
                raise tunnel.LoginError('NordVPN auth rate limited')
            return orig_start(exe, config, login, cancel)

        def fake_measure(addrs, cancel, count=8):
            if count == 2:
                return {k: probes.Stats(2, (86.0, 87.0)) for k in addrs}
            val = 240.0 if not self.vpn.proc else 86.0
            return {'Tokyo': probes.Stats(count, (val,) * count)}

        with patch.object(self.vpn, 'start', side_effect=throttled_start), \
             patch('engine.probes.measure', side_effect=fake_measure):
            summary = self.eng.scan_target('Tokyo', [srv_ok, srv_throttled], LOGIN, self.cancel, samples=4)

        self.assertEqual(summary['winner'], srv_ok.host)
        self.assertAlmostEqual(summary['best_ms'], 86.0)
        self.assertIn(srv_throttled.host, summary['failures'])


class MonitorTests(unittest.TestCase):
    def test_detect_game_connections_finds_valorant_udp_and_tags_vpn(self):
        fake_proc = MagicMock()
        fake_proc.info = {'pid': 4242, 'name': 'VALORANT-Win64-Shipping.exe'}

        udp_conn = MagicMock()
        udp_conn.type = socket.SOCK_DGRAM
        udp_conn.raddr = MagicMock(ip='162.249.72.10', port=7777)
        udp_conn.laddr = MagicMock(ip='10.8.0.2', port=55123)
        udp_conn.status = 'NONE'

        priv_conn = MagicMock()
        priv_conn.type = socket.SOCK_STREAM
        priv_conn.raddr = MagicMock(ip='192.168.1.1', port=443)
        priv_conn.laddr = MagicMock(ip='192.168.1.10', port=55124)
        priv_conn.status = monitor.psutil.CONN_ESTABLISHED

        proc_obj = MagicMock()
        proc_obj.net_connections.return_value = [priv_conn, udp_conn]

        with patch('monitor.psutil.process_iter', return_value=[fake_proc]), \
             patch('monitor.psutil.Process', return_value=proc_obj):
            games = monitor.detect_game_connections(vpn_local_ip='10.8.0.2')

        self.assertEqual(len(games), 1)
        self.assertEqual(games[0]['game'], 'VALORANT')
        self.assertEqual(len(games[0]['endpoints']), 1)
        ep = games[0]['endpoints'][0]
        self.assertEqual(ep['proto'], 'UDP')
        self.assertEqual(ep['remote_ip'], '162.249.72.10')
        self.assertTrue(ep['routed_via_vpn'])

    def test_telemetry_monitor_emits_ticks_and_triggers_drop_watchdog(self):
        eng = engine.Engine(lambda *a: None)
        eng.vpn = FakeTunnel()
        eng.vpn.proc = True
        eng.vpn.local = '10.8.0.2'
        eng.active = 'jp1285.nordvpn.com'
        eng.addresses = {'Tokyo': '13.230.193.121'}

        ticks = []
        dropped = threading.Event()
        ping_seq = iter([87.0, 88.0, None, 86.0])

        def next_ping(ip, timeout=0.9):
            try:
                return next(ping_seq)
            except StopIteration:
                eng.vpn.routed_ok = False
                return 86.0

        with patch('monitor.probes.probe_once', side_effect=next_ping), \
             patch('monitor.detect_game_connections', return_value=[]):
            mon = monitor.TelemetryMonitor(
                engine=eng,
                target='Tokyo',
                target_ip='13.230.193.121',
                is_icmp=False,
                direct_baseline_ms=240.0,
                on_update=ticks.append,
                on_dropped=dropped.set,
                interval=0.05,
            )
            mon.start()
            self.assertTrue(dropped.wait(timeout=3.0), 'Drop watchdog should fire when routed() becomes False')
            mon.stop()

        self.assertGreaterEqual(len(ticks), 3)
        self.assertGreater(ticks[0]['saved_ms'], 140.0)
        # One None in ping_seq should produce > 0 loss_pct
        self.assertTrue(any(t['loss_pct'] > 0 for t in ticks))


class ControllerFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings_path = Path(self.tmp.name) / 'routes.json'
        self.events: list[dict] = []

    def _wait_until(self, pred, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if pred():
                return True
            time.sleep(0.03)
        return pred()

    def test_onboarding_skipped_when_credentials_already_saved(self):
        with patch('controller.vault.read', return_value=LOGIN):
            ctrl = controller.RoutePilotController(
                emit=self.events.append,
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
            )
        state = ctrl.get_state()
        self.assertEqual(state['screen'], 'select')
        self.assertTrue(state['has_credentials'])

    def test_onboarding_shown_when_no_credentials_and_advances_on_save(self):
        saved_box = {'login': None}

        def fake_read():
            return saved_box['login']

        def fake_save(login):
            saved_box['login'] = login

        with patch('controller.vault.read', side_effect=fake_read), \
             patch('controller.vault.save', side_effect=fake_save):
            ctrl = controller.RoutePilotController(
                emit=self.events.append,
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
            )
            self.assertEqual(ctrl.get_state()['screen'], 'onboarding')
            bad = ctrl.save_credentials('', '')
            self.assertFalse(bad['ok'])
            self.assertEqual(ctrl.get_state()['screen'], 'onboarding')

            ok = ctrl.save_credentials('myuser', 'mypass')
            self.assertTrue(ok['ok'])
            self.assertEqual(ctrl.get_state()['screen'], 'select')
            self.assertTrue(ctrl.get_state()['has_credentials'])

    def test_full_scan_connect_failover_and_disconnect_lifecycle(self):
        # Simulate #1 VPN (jp1245) succeeding during scan, then failing during final connect ->
        # controller must automatically failover to #2 verified VPN (jp1285)!
        fake_vpn = FakeTunnel()
        endpoints = {'Tokyo': '13.230.193.121', 'Chicago': '3.15.1.1'}

        def fake_measure(addrs, cancel, count=8):
            if count == 2:
                return {k: probes.Stats(2, (88.0, 89.0)) for k in addrs}
            if not fake_vpn.proc:
                return {'Tokyo': probes.Stats(count, (238.0,) * count)}
            cfg = fake_vpn.started_configs[-1]
            if 'jp1245.nordvpn.com' in cfg:
                return {'Tokyo': probes.Stats(count, (85.0,) * count)}
            if 'jp1285.nordvpn.com' in cfg:
                return {'Tokyo': probes.Stats(count, (87.0,) * count)}
            return {'Tokyo': probes.Stats(count, (110.0,) * count)}

        with patch('controller.vault.read', return_value=LOGIN), \
             patch('controller.tunnel.elevated', return_value=True), \
             patch('controller.tunnel.executable', return_value=Path('openvpn.exe')), \
             patch('engine.tunnel.ready', return_value='openvpn.exe'), \
             patch('engine.tunnel.profile', side_effect=lambda s: f'remote {s.ip} 53\n# {s.host}\n'), \
             patch('engine.probes.resolve', return_value=endpoints.copy()), \
             patch('engine.probes.measure', side_effect=fake_measure), \
             patch('engine.sources', side_effect=lambda a: dict.fromkeys(a, fake_vpn.local or '192.168.1.5')), \
             patch('controller.scanner.probe_entrance_fast_icmp', side_effect=lambda ip, ev, timeout_ms=750: fake_probe_entrance(ip, ev)), \
             patch('monitor.probes.probe_once', return_value=87.2), \
             patch('monitor.detect_game_connections', return_value=[]):

            ctrl = controller.RoutePilotController(
                emit=self.events.append,
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
            )
            ctrl.servers = {s.host: s for s in SAMPLE_SERVERS}
            ctrl.catalog_status = 'ready'
            ctrl.engine.vpn = fake_vpn

            # 1. Start real-time scan for Tokyo
            res = ctrl.start_scan('Tokyo')
            self.assertTrue(res['ok'])
            self.assertTrue(self._wait_until(lambda: ctrl.get_state()['screen'] == 'ready'))

            st = ctrl.get_state()
            self.assertEqual(st['scan']['winner'], 'jp1245.nordvpn.com')
            self.assertAlmostEqual(st['scan']['best_ms'], 85.0)
            self.assertGreater(st['scan']['saved_ms'], 150.0)

            # 2. Now make #1 winner fail transiently during connect -> auto failover to #2 (jp1285)!
            fake_vpn.fail_hosts.add('jp1245.nordvpn.com')
            res2 = ctrl.connect_optimal()
            self.assertTrue(res2['ok'])
            self.assertTrue(self._wait_until(lambda: ctrl.get_state()['screen'] == 'connected'))

            st2 = ctrl.get_state()
            self.assertEqual(st2['connection']['mode'], 'vpn')
            self.assertEqual(st2['connection']['server']['host'], 'jp1285.nordvpn.com')

            # 3. Wait for at least one live telemetry event
            self.assertTrue(self._wait_until(lambda: any(e.get('type') == 'telemetry' for e in self.events)))

            # 4. Clean disconnect back to select
            res3 = ctrl.disconnect()
            self.assertTrue(res3['ok'])
            self.assertTrue(self._wait_until(lambda: ctrl.get_state()['screen'] == 'select' and not ctrl.get_state()['busy']))
            self.assertIsNone(fake_vpn.proc)
            ctrl.shutdown()

    def test_needs_admin_blocked_cleanly(self):
        with patch('controller.vault.read', return_value=LOGIN), \
             patch('controller.tunnel.elevated', return_value=False), \
             patch('controller.tunnel.executable', return_value=Path('openvpn.exe')):
            ctrl = controller.RoutePilotController(
                emit=self.events.append,
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
            )
            res = ctrl.start_scan('Tokyo')
            self.assertFalse(res['ok'])
            self.assertEqual(res['code'], 'needs_admin')

    def test_settings_persistence_and_lol_na_mapping(self):
        with patch('controller.vault.read', return_value=LOGIN):
            ctrl = controller.RoutePilotController(
                emit=self.events.append,
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
            )
            # Default LoL NA maps to Chicago GameLift
            self.assertEqual(ctrl._effective_target('LoL NA'), ('Chicago', ''))

            # Setting a valid Riot IP switches LoL NA to ICMP RIOT target
            ok = ctrl.update_settings('thorough', '104.160.131.3', ['jp1285.nordvpn.com'])
            self.assertTrue(ok['ok'])
            self.assertEqual(ctrl._effective_target('LoL NA'), ('LoL NA', '104.160.131.3'))

            # Persisted on disk
            reloaded = controller.read_settings(self.settings_path)
            self.assertEqual(reloaded['scan_mode'], 'thorough')
            self.assertEqual(reloaded['riot_ip'], '104.160.131.3')
            self.assertEqual(reloaded['custom_hosts'], ['jp1285.nordvpn.com'])

            # Invalid private IP rejected
            bad = ctrl.update_settings('fast', '192.168.1.1', [])
            self.assertFalse(bad['ok'])

    def test_direct_winner_enters_direct_monitoring_and_blocks_credential_delete(self):
        fake_vpn = FakeTunnel()
        endpoints = {'Oregon': '44.250.69.135'}

        def fake_measure(addrs, cancel, count=8):
            if count == 2:
                return {k: probes.Stats(2, (18.0, 19.0)) for k in addrs}
            val = 10.0 if not fake_vpn.proc else 22.0
            return {'Oregon': probes.Stats(count, (val,) * count)}

        with patch('controller.vault.read', return_value=LOGIN), \
             patch('controller.tunnel.elevated', return_value=True), \
             patch('controller.tunnel.executable', return_value=Path('openvpn.exe')), \
             patch('engine.tunnel.ready', return_value='openvpn.exe'), \
             patch('engine.tunnel.profile', side_effect=lambda s: f'remote {s.ip} 53\n# {s.host}\n'), \
             patch('engine.probes.resolve', return_value=endpoints.copy()), \
             patch('engine.probes.measure', side_effect=fake_measure), \
             patch('engine.sources', side_effect=lambda a: dict.fromkeys(a, fake_vpn.local or '192.168.1.5')), \
             patch('controller.scanner.probe_entrance_fast_icmp', side_effect=lambda ip, ev, timeout_ms=750: fake_probe_entrance(ip, ev)), \
             patch('monitor.probes.probe_once', return_value=10.4), \
             patch('monitor.detect_game_connections', return_value=[]):

            ctrl = controller.RoutePilotController(
                emit=self.events.append,
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
            )
            ctrl.servers = {s.host: s for s in SAMPLE_SERVERS}
            ctrl.catalog_status = 'ready'
            ctrl.engine.vpn = fake_vpn

            self.assertTrue(ctrl.start_scan('Oregon')['ok'])
            self.assertTrue(self._wait_until(lambda: ctrl.get_state()['screen'] == 'ready'))
            self.assertEqual(ctrl.get_state()['scan']['winner'], engine.DIRECT)

            self.assertTrue(ctrl.connect_optimal()['ok'])
            self.assertEqual(ctrl.get_state()['screen'], 'connected')
            self.assertEqual(ctrl.get_state()['connection']['mode'], 'direct')
            self.assertIsNone(fake_vpn.proc)

            # Deleting credentials while active must be rejected
            self.assertFalse(ctrl.delete_credentials()['ok'])

            self.assertTrue(ctrl.disconnect()['ok'])
            self.assertTrue(self._wait_until(lambda: ctrl.get_state()['screen'] == 'select' and not ctrl.get_state()['busy']))
            ctrl.shutdown()

    def test_cancel_scan_mid_flight_cleans_up_to_select(self):
        started = threading.Event()

        def slow_probe(ip, cancel, timeout_ms=750):
            started.set()
            cancel.wait(2.0)
            if cancel.is_set():
                raise InterruptedError
            return 86.0, 'icmp_win32'

        with patch('controller.vault.read', return_value=LOGIN), \
             patch('controller.tunnel.elevated', return_value=True), \
             patch('controller.tunnel.executable', return_value=Path('openvpn.exe')), \
             patch('controller.scanner.probe_entrance_fast_icmp', side_effect=slow_probe):

            ctrl = controller.RoutePilotController(
                emit=self.events.append,
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
            )
            ctrl.servers = {s.host: s for s in SAMPLE_SERVERS}
            ctrl.catalog_status = 'ready'

            self.assertTrue(ctrl.start_scan('Tokyo')['ok'])
            self.assertTrue(started.wait(timeout=2.0))
            self.assertTrue(ctrl.cancel_scan()['ok'])
            self.assertTrue(self._wait_until(lambda: ctrl.get_state()['screen'] == 'select' and not ctrl.get_state()['busy']))
            ctrl.shutdown()

    def test_verify_mode_is_default_reuses_fleet_cache_and_fails_over(self):
        fake_vpn = FakeTunnel()
        endpoints = {'Tokyo': '13.230.193.121'}
        fleet_calls = {'n': 0}

        def counted_probe(ip, ev, timeout_ms=750):
            if ip == '187.15.134.20':
                fleet_calls['n'] += 1
            return fake_probe_entrance(ip, ev)

        def fake_measure(addrs, cancel, count=8):
            if count == 2:
                return {k: probes.Stats(2, (88.0, 89.0)) for k in addrs}
            if not fake_vpn.proc:
                return {'Tokyo': probes.Stats(count, (238.0,) * count)}
            cfg = fake_vpn.started_configs[-1]
            val = 85.0 if 'jp1245.nordvpn.com' in cfg else 88.0
            return {'Tokyo': probes.Stats(count, (val,) * count)}

        with patch('controller.vault.read', return_value=LOGIN), \
             patch('controller.tunnel.elevated', return_value=True), \
             patch('controller.tunnel.executable', return_value=Path('openvpn.exe')), \
             patch('engine.tunnel.ready', return_value='openvpn.exe'), \
             patch('engine.tunnel.profile', side_effect=lambda s: f'remote {s.ip} 53\n# {s.host}\n'), \
             patch('engine.probes.resolve', return_value=endpoints.copy()), \
             patch('engine.probes.measure', side_effect=fake_measure), \
             patch('engine.sources', side_effect=lambda a: dict.fromkeys(a, fake_vpn.local or '192.168.1.5')), \
             patch('controller.scanner.probe_entrance_fast_icmp', side_effect=counted_probe), \
             patch('monitor.probes.probe_once', return_value=87.5), \
             patch('monitor.detect_game_connections', return_value=[]):

            ctrl = controller.RoutePilotController(
                emit=self.events.append,
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
                auto_warm_fleet=False,
            )
            ctrl.servers = {s.host: s for s in SAMPLE_SERVERS}
            ctrl.catalog_status = 'ready'
            ctrl.engine.vpn = fake_vpn

            # 1. Requesting legacy 'instant' normalizes to 'verify' (3-candidate real split-tunnel scan)
            self.assertTrue(ctrl.start_scan('Tokyo', mode='instant')['ok'])
            self.assertTrue(self._wait_until(lambda: ctrl.get_state()['screen'] == 'ready'))
            st = ctrl.get_state()
            self.assertEqual(st['scan']['mode'], 'verify')
            self.assertFalse(st['scan']['estimated'])
            self.assertEqual(st['scan']['winner'], 'jp1245.nordvpn.com')
            self.assertEqual(fleet_calls['n'], 1)

            # 2. Second scan reuses fresh fleet cache (no redundant 480-subnet sweep)
            self.assertTrue(ctrl.start_scan('Tokyo', force_rescan=False)['ok'])
            self.assertTrue(self._wait_until(lambda: ctrl.get_state()['screen'] == 'ready'))
            self.assertEqual(fleet_calls['n'], 1)

            # 3. force_rescan=True triggers fresh sweep
            self.assertTrue(ctrl.start_scan('Tokyo', force_rescan=True)['ok'])
            self.assertTrue(self._wait_until(lambda: ctrl.get_state()['screen'] == 'ready'))
            self.assertEqual(fleet_calls['n'], 2)

            # 4. Connect with automatic failover from #1 (jp1245) to #2 (jp1285)
            fake_vpn.fail_hosts.add('jp1245.nordvpn.com')
            self.assertTrue(ctrl.connect_optimal()['ok'])
            self.assertTrue(self._wait_until(lambda: ctrl.get_state()['screen'] == 'connected'))
            self.assertEqual(ctrl.get_state()['connection']['server']['host'], 'jp1285.nordvpn.com')
            ctrl.shutdown()


class LocalVaultTests(unittest.TestCase):
    def test_save_read_delete_local_encrypted_credentials(self):
        with tempfile.TemporaryDirectory() as td:
            cred_file = Path(td) / 'credentials.dat'
            self.assertIsNone(vault.read(cred_file))
            vault.save(LOGIN, cred_file)
            self.assertTrue(cred_file.exists())
            raw_text = cred_file.read_text('utf-8')
            # Never stored as plaintext password on disk on Windows
            self.assertNotIn(LOGIN.password, raw_text)
            self.assertEqual(vault.read(cred_file), LOGIN)
            vault.delete(cred_file)
            self.assertFalse(cred_file.exists())
            self.assertIsNone(vault.read(cred_file))


class PortableBundleTests(unittest.TestCase):
    @unittest.skipUnless(tunnel.WINDOWS, 'Windows installation lookup')
    def test_only_trust_machine_openvpn_installation(self):
        with tempfile.TemporaryDirectory() as td, \
             patch('winreg.QueryValueEx', return_value=(td, 1)), \
             patch('sys._MEIPASS', td, create=True):
            local = Path(td) / 'openvpn' / 'openvpn.exe'
            local.parent.mkdir()
            local.touch()
            self.assertIsNone(tunnel.executable())
            installed = Path(td) / 'OpenVPN' / 'bin' / 'openvpn.exe'
            installed.parent.mkdir(exist_ok=True)
            installed.touch()
            self.assertEqual(tunnel.executable(), installed)

    def test_obsolete_openvpn_rejected_before_connection(self):
        with patch('tunnel.executable', return_value=Path('openvpn.exe')), \
             patch('tunnel.elevated', return_value=True), patch('tunnel.psutil.process_iter', return_value=[]), \
             patch('tunnel.subprocess.run') as run:
            run.return_value.returncode = 0
            run.return_value.stdout = b'OpenVPN 2.6.0 Windows-MSVC'
            with self.assertRaises(tunnel.RouteError):
                tunnel.ready()
            run.return_value.stdout = b'OpenVPN 2.7.10 Windows-MSVC'
            self.assertEqual(tunnel.ready(), Path('openvpn.exe'))

    def test_fresh_pc_without_dco_uses_wintun_first(self):
        eng = engine.Engine(lambda *a: None)
        with patch('engine.tunnel.has_wintun', return_value=True), \
             patch('engine.tunnel.has_dco', return_value=False), \
             patch('engine.tunnel.has_tap', return_value=False):
            plan = eng._driver_plan(Path('bundled/openvpn.exe'))
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0][0], 'WINTUN')
        self.assertIn('windows-driver wintun', plan[0][1])

    def test_all_twelve_regions_have_flag_svgs_and_gamelift_targets(self):
        self.assertEqual(len(controller.REGIONS), 12)
        flag_dir = Path(__file__).resolve().parents[1] / 'src' / 'ui' / 'flags'
        for r in controller.REGIONS:
            self.assertIn(r['id'], probes.TARGETS)
            self.assertTrue((flag_dir / f"{r['cc']}.svg").is_file(), f"Missing flag svg for {r['cc']}")


if __name__ == '__main__':
    unittest.main()
