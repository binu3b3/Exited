"""Unit & integration tests for Auto Mode, Custom IP templates, OS locale, and UI design fixes."""
from __future__ import annotations

import json
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

import autodetect
from catalog import Server
import controller
import probes
import tunnel
import vault

LOGIN = vault.Login('test-user', 'test-pass')

SAMPLE_SERVERS = [
    Server('jp1245.nordvpn.com', '187.15.134.20', 'Tokyo', 12),
    Server('jp1285.nordvpn.com', '187.15.136.35', 'Tokyo', 11),
    Server('kr204.nordvpn.com', '187.15.98.110', 'Seoul', 18),
    Server('us9001.nordvpn.com', '187.15.70.11', 'Chicago', 10),
    Server('us9002.nordvpn.com', '187.15.71.12', 'Chicago', 15),
    Server('us13822.nordvpn.com', '187.15.92.16', 'Seattle', 19),
    Server('ca2228.nordvpn.com', '187.15.153.12', 'Toronto', 14),
    Server('de501.nordvpn.com', '187.15.50.10', 'Frankfurt', 12),
]

FAKE_RTT = {
    '187.15.134.20': 86.0,
    '187.15.136.35': 87.0,
    '187.15.98.110': 138.0,
    '187.15.70.11': 52.0,
    '187.15.71.12': 58.0,
    '187.15.92.16': 10.0,
    '187.15.153.12': 60.0,
    '187.15.50.10': 140.0,
}


class FakeTunnel:
    def __init__(self):
        self.proc = None
        self.local = None
        self.routed_ok = True
        self.started_configs: list[str] = []

    def alive(self):
        return self.proc is not None

    def start(self, exe, config, login, cancel):
        self.started_configs.append(config)
        self.proc = True
        self.local = '10.8.0.2'
        self.routed_ok = True

    def routed(self, addresses):
        return bool(self.proc) and self.routed_ok

    def stop(self):
        self.proc = self.local = None


class LocaleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings_path = Path(self.tmp.name) / 'routes.json'

    def test_non_korean_os_defaults_to_english_and_disallows_korean(self):
        with patch('controller.vault.read', return_value=LOGIN), \
             patch('controller.autodetect.detect_os_locale', return_value=('en', False)):
            ctrl = controller.RoutePilotController(
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
                auto_warm_fleet=False,
            )
            st = ctrl.get_state()
            self.assertEqual(st['locale'], 'en')
            self.assertFalse(st['is_korean_os'])

            res = ctrl.set_locale('ko')
            self.assertEqual(res['locale'], 'en')
            self.assertEqual(ctrl.get_state()['locale'], 'en')

    def test_korean_os_shows_korean_and_allows_switching(self):
        with patch('controller.vault.read', return_value=LOGIN), \
             patch('controller.autodetect.detect_os_locale', return_value=('ko', True)):
            ctrl = controller.RoutePilotController(
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
                auto_warm_fleet=False,
            )
            st = ctrl.get_state()
            self.assertEqual(st['locale'], 'ko')
            self.assertTrue(st['is_korean_os'])

            res = ctrl.set_locale('en')
            self.assertEqual(res['locale'], 'en')

            # Reload persists user preference on Korean OS
            ctrl2 = controller.RoutePilotController(
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
                auto_warm_fleet=False,
            )
            self.assertEqual(ctrl2.get_state()['locale'], 'en')


class CustomServerTemplatesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings_path = Path(self.tmp.name) / 'routes.json'

    def test_add_edit_delete_and_reset_servers_persist(self):
        with patch('controller.vault.read', return_value=LOGIN), \
             patch('controller.autodetect.detect_os_locale', return_value=('en', False)):
            ctrl = controller.RoutePilotController(
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
                auto_warm_fleet=False,
            )
            self.assertEqual(len(ctrl.get_state()['regions']), 12)

            # Add custom IP with emoji icon
            add_res = ctrl.save_region({
                'name': 'LoL NA Direct',
                'address': '104.160.131.3',
                'probe_type': 'icmp',
                'icon_type': 'emoji',
                'icon_value': '🎮',
                'city_hint': '',
            })
            self.assertTrue(add_res['ok'])
            custom_id = add_res['region']['id']
            self.assertEqual(len(ctrl.get_state()['regions']), 13)

            # Edit existing template (Tokyo -> custom flag + custom IP)
            edit_res = ctrl.save_region({
                'id': 'Tokyo',
                'name': 'Tokyo Custom',
                'address': '13.230.193.121:443',
                'probe_type': 'tcp',
                'icon_type': 'flag',
                'icon_value': 'tw',
                'city_hint': 'Tokyo',
            })
            self.assertTrue(edit_res['ok'])

            # Delete a default template (London)
            del_res = ctrl.delete_region('London')
            self.assertTrue(del_res['ok'])
            ids = [r['id'] for r in ctrl.get_state()['regions']]
            self.assertNotIn('London', ids)
            self.assertIn(custom_id, ids)

            # Reload from disk and verify edits & deletions persisted
            ctrl2 = controller.RoutePilotController(
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
                auto_warm_fleet=False,
            )
            regs2 = {r['id']: r for r in ctrl2.get_state()['regions']}
            self.assertNotIn('London', regs2)
            self.assertIn(custom_id, regs2)
            self.assertEqual(regs2[custom_id]['icon_type'], 'emoji')
            self.assertEqual(regs2[custom_id]['icon_value'], '🎮')
            self.assertEqual(regs2['Tokyo']['name'], 'Tokyo Custom')
            self.assertEqual(regs2['Tokyo']['probe_type'], 'tcp')

            # Reset restores all 12 default templates
            reset_res = ctrl2.reset_regions()
            self.assertTrue(reset_res['ok'])
            self.assertEqual(len(ctrl2.get_state()['regions']), 12)
            self.assertIn('London', [r['id'] for r in ctrl2.get_state()['regions']])

    def test_custom_server_rejects_private_ip_and_bad_input(self):
        with patch('controller.vault.read', return_value=LOGIN):
            ctrl = controller.RoutePilotController(
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
                auto_warm_fleet=False,
            )
            self.assertFalse(ctrl.save_region({'name': 'Bad', 'address': '192.168.1.1'})['ok'])
            self.assertFalse(ctrl.save_region({'name': '', 'address': '1.1.1.1'})['ok'])
            self.assertFalse(ctrl.save_region({'name': 'BadPort', 'address': '1.1.1.1:99999'})['ok'])

    def test_scan_custom_ip_uses_geoip_and_icmp(self):
        fake_vpn = FakeTunnel()
        fake_geo = autodetect.GeoInfo(
            ip='104.160.131.3',
            city='Chicago',
            country='United States',
            cc='us',
            lat=41.8781,
            lon=-87.6298,
            isp='Riot Games',
            primary_cities=('Chicago',),
            relay_cities=('Toronto', 'Seattle'),
            nearest_beacon='Chicago',
        )

        def fake_custom_measure(ip, probe_type, cancel, *, port=None, count=6, on_sample=None, name='custom'):
            val = 95.0 if not fake_vpn.proc else 54.0
            for seq in range(count):
                if on_sample:
                    on_sample(name, seq, val)
            return probes.Stats(count, (val,) * count)

        with patch('controller.vault.read', return_value=LOGIN), \
             patch('controller.tunnel.elevated', return_value=True), \
             patch('controller.tunnel.executable', return_value=Path('openvpn.exe')), \
             patch('engine.tunnel.ready', return_value='openvpn.exe'), \
             patch('engine.tunnel.profile', side_effect=lambda s: f'remote {s.ip} 53\n# {s.host}\n'), \
             patch('engine.probes.resolve', return_value={'Chicago': '3.15.1.1'}), \
             patch('engine.probes.measure', return_value={'Chicago': probes.Stats(2, (55.0, 56.0))}), \
             patch('engine.sources', side_effect=lambda a: dict.fromkeys(a, fake_vpn.local or '192.168.1.5')), \
             patch('controller.scanner.probe_entrance_fast_icmp', side_effect=lambda ip, ev, timeout_ms=750: (FAKE_RTT.get(ip), 'icmp')), \
             patch('controller.autodetect.geolocate_ip', return_value=fake_geo), \
             patch('engine.autodetect.measure_custom_target', side_effect=fake_custom_measure):

            ctrl = controller.RoutePilotController(
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
                auto_warm_fleet=False,
            )
            ctrl.servers = {s.host: s for s in SAMPLE_SERVERS}
            ctrl.catalog_status = 'ready'
            ctrl.engine.vpn = fake_vpn

            added = ctrl.save_region({
                'name': 'Riot Chicago',
                'address': '104.160.131.3',
                'probe_type': 'icmp',
                'icon_type': 'flag',
                'icon_value': 'us',
                'city_hint': '',
            })
            rid = added['region']['id']
            self.assertTrue(ctrl.start_scan(rid, mode='verify')['ok'])

            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and ctrl.get_state()['screen'] != 'ready':
                time.sleep(0.03)

            st = ctrl.get_state()
            self.assertEqual(st['screen'], 'ready')
            self.assertEqual(st['scan']['target_ip'], '104.160.131.3')
            self.assertEqual(st['scan']['probe_type'], 'icmp')
            self.assertIn(st['scan']['winner'], ('us9001.nordvpn.com', 'us9002.nordvpn.com', 'ca2228.nordvpn.com'))
            ctrl.shutdown()


class AutoModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings_path = Path(self.tmp.name) / 'routes.json'

    def test_lol_lobby_does_not_trigger_but_match_cmdline_triggers_detection(self):
        # 1. Only LeagueClientUx.exe running (Champ Select) -> lobby_hint only, no match!
        lobby_proc = MagicMock()
        lobby_proc.info = {'pid': 1001, 'name': 'LeagueClientUx.exe'}
        with patch('autodetect.psutil.process_iter', return_value=[lobby_proc]):
            match, lobby = autodetect.detect_active_match()
        self.assertIsNone(match)
        self.assertEqual(lobby, 'League of Legends')

        # 2. League of Legends.exe starts after Champ Select with match IP in cmdline
        game_proc = MagicMock()
        game_proc.info = {'pid': 2002, 'name': 'League of Legends.exe'}
        proc_obj = MagicMock()
        proc_obj.net_connections.return_value = []  # simulate unconnected ENet UDP
        proc_obj.cmdline.return_value = [
            'League of Legends.exe', '8394', 'LoLLauncher.exe', '',
            '192.207.0.5 7447 abcdef123456 99887766', '-PlatformID=NA1',
        ]
        with patch('autodetect.psutil.process_iter', return_value=[lobby_proc, game_proc]), \
             patch('autodetect.psutil.Process', return_value=proc_obj):
            match2, lobby2 = autodetect.detect_active_match()

        self.assertIsNotNone(match2)
        self.assertEqual(match2.game, 'League of Legends')
        self.assertEqual(match2.remote_ip, '192.207.0.5')
        self.assertEqual(match2.remote_port, 7447)
        self.assertEqual(match2.proto, 'CMDLINE')
        self.assertEqual(match2.platform_id, 'NA1')
        self.assertEqual(lobby2, 'League of Legends')

        # Authoritative NA1 platform must resolve to Chicago, NOT Riot HQ Los Angeles!
        geo = autodetect.geolocate_match(match2)
        self.assertIsNotNone(geo)
        self.assertEqual(geo.city, 'Chicago')
        self.assertEqual(geo.nearest_beacon, 'Chicago')

        # Even raw geolocate_ip for single-DC Riot NA prefixes must resolve to Chicago without hitting LA HQ
        with patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('Unexpected HTTP request')) as request:
            geo_riot = autodetect.geolocate_ip('104.160.131.3')
            request.assert_not_called()
            self.assertEqual(geo_riot.city, 'Chicago')

    def test_auto_mode_detects_match_locates_and_autoconnects_then_returns_on_exit(self):
        fake_vpn = FakeTunnel()
        match_running = {'active': True, 'emitted': False}
        detected = autodetect.DetectedMatch(
            game='League of Legends',
            vendor='Riot Games',
            process='League of Legends.exe',
            pid=5555,
            remote_ip='104.160.131.50',
            remote_port=5123,
            proto='UDP',
        )
        fake_geo = autodetect.GeoInfo(
            ip='104.160.131.50',
            city='Chicago',
            country='United States',
            cc='us',
            lat=41.8781,
            lon=-87.6298,
            isp='Riot Games',
            primary_cities=('Chicago',),
            relay_cities=('Toronto', 'Seattle'),
            nearest_beacon='Chicago',
        )

        def fake_detect():
            if match_running['active']:
                match_running['emitted'] = True
                return detected, 'League of Legends'
            return None, 'League of Legends'

        def fake_custom_measure(ip, probe_type, cancel, *, port=None, count=6, on_sample=None, name='custom'):
            val = 96.0 if not fake_vpn.proc else 53.0
            return probes.Stats(count, (val,) * count)

        with patch('controller.vault.read', return_value=LOGIN), \
             patch('controller.tunnel.elevated', return_value=True), \
             patch('controller.tunnel.executable', return_value=Path('openvpn.exe')), \
             patch('engine.tunnel.ready', return_value='openvpn.exe'), \
             patch('engine.tunnel.profile', side_effect=lambda s: f'remote {s.ip} 53\n# {s.host}\n'), \
             patch('engine.probes.resolve', return_value={'Chicago': '3.15.1.1'}), \
             patch('engine.probes.measure', return_value={'Chicago': probes.Stats(2, (55.0, 56.0))}), \
             patch('engine.sources', side_effect=lambda a: dict.fromkeys(a, fake_vpn.local or '192.168.1.5')), \
             patch('controller.scanner.probe_entrance_fast_icmp', side_effect=lambda ip, ev, timeout_ms=750: (FAKE_RTT.get(ip), 'icmp')), \
             patch('controller.autodetect.detect_active_match', side_effect=fake_detect), \
             patch('controller.autodetect.geolocate_match', return_value=fake_geo), \
             patch('controller.autodetect.probe_icmp_once', return_value=95.0), \
             patch('controller.autodetect.is_pid_running', side_effect=lambda pid: match_running['active']), \
             patch('engine.autodetect.measure_custom_target', side_effect=fake_custom_measure), \
             patch('monitor.autodetect.probe_icmp_once', return_value=53.0), \
             patch('monitor.detect_game_connections', return_value=[]):

            ctrl = controller.RoutePilotController(
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
                auto_warm_fleet=False,
            )
            ctrl.servers = {s.host: s for s in SAMPLE_SERVERS}
            ctrl.catalog_status = 'ready'
            ctrl.engine.vpn = fake_vpn
            ctrl.update_settings('instant', '', [])

            self.assertTrue(ctrl.start_auto_mode()['ok'])

            deadline = time.monotonic() + 6.0
            while time.monotonic() < deadline and ctrl.get_state()['screen'] != 'connected':
                time.sleep(0.05)

            st = ctrl.get_state()
            self.assertEqual(st['screen'], 'connected')
            self.assertTrue(st['connection']['auto_mode'])
            # Auto Mode MUST connect in split-tunnel mode by default!
            self.assertEqual(st['connection']['routing_mode'], 'split')
            self.assertTrue(ctrl.engine.split_mode)
            self.assertIn('pull-filter ignore "redirect-gateway"', fake_vpn.started_configs[-1])
            self.assertIn('route 104.160.131.50 255.255.255.255 vpn_gateway', fake_vpn.started_configs[-1])
            self.assertEqual(st['auto_mode']['status'], 'connected')

            # Leaving monitoring screen via leave_connected() MUST keep VPN alive!
            self.assertTrue(ctrl.leave_connected()['ok'])
            self.assertEqual(ctrl.get_state()['screen'], 'select')
            self.assertIsNotNone(ctrl.get_state()['connection'])
            self.assertTrue(fake_vpn.alive())

            # Clicking persistent bottom-right dock via open_connected() returns to connected screen!
            self.assertTrue(ctrl.open_connected()['ok'])
            self.assertEqual(ctrl.get_state()['screen'], 'connected')

            # Simulate match ending -> returns cleanly to Auto Mode watching standby
            match_running['active'] = False
            deadline2 = time.monotonic() + 6.0
            while time.monotonic() < deadline2 and ctrl.get_state()['screen'] != 'auto':
                time.sleep(0.05)

            st2 = ctrl.get_state()
            self.assertEqual(st2['screen'], 'auto')
            self.assertIsNone(st2['connection'])
            self.assertEqual(st2['auto_mode']['status'], 'watching')

            # Stop Auto Mode -> back to select
            self.assertTrue(ctrl.stop_auto_mode()['ok'])
            self.assertEqual(ctrl.get_state()['screen'], 'select')
            ctrl.shutdown()

    def test_auto_mode_stays_direct_when_vpn_gain_is_marginal(self):
        fake_vpn = FakeTunnel()
        detected = autodetect.DetectedMatch(
            game='League of Legends',
            vendor='Riot Games',
            process='League of Legends.exe',
            pid=5556,
            remote_ip='192.207.0.5',
            remote_port=7447,
            proto='CMDLINE',
            platform_id='NA1',
        )

        # Direct is 55.0 ms, VPN is 54.0 ms (only 1.0 ms gain < 3.0 ms threshold -> stay Direct!)
        def fake_custom_measure(ip, probe_type, cancel, *, port=None, count=6, on_sample=None, name='custom'):
            val = 55.0 if not fake_vpn.proc else 54.0
            return probes.Stats(count, (val,) * count)

        with patch('controller.vault.read', return_value=LOGIN), \
             patch('controller.tunnel.elevated', return_value=True), \
             patch('controller.tunnel.executable', return_value=Path('openvpn.exe')), \
             patch('engine.tunnel.ready', return_value='openvpn.exe'), \
             patch('engine.tunnel.profile', side_effect=lambda s: f'remote {s.ip} 53\n# {s.host}\n'), \
             patch('engine.probes.resolve', return_value={'Chicago': '15.181.181.182'}), \
             patch('engine.probes.measure', return_value={'Chicago': probes.Stats(2, (55.0, 55.0))}), \
             patch('engine.sources', side_effect=lambda a: dict.fromkeys(a, fake_vpn.local or '192.168.1.5')), \
             patch('controller.scanner.probe_entrance_fast_icmp', side_effect=lambda ip, ev, timeout_ms=750: (FAKE_RTT.get(ip), 'icmp')), \
             patch('controller.autodetect.detect_active_match', return_value=(detected, 'League of Legends')), \
             patch('controller.autodetect.probe_icmp_once', return_value=55.0), \
             patch('controller.autodetect.is_pid_running', return_value=True), \
             patch('engine.autodetect.measure_custom_target', side_effect=fake_custom_measure), \
             patch('monitor.autodetect.probe_icmp_once', return_value=55.0), \
             patch('monitor.detect_game_connections', return_value=[]):

            ctrl = controller.RoutePilotController(
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
                auto_warm_fleet=False,
            )
            ctrl.servers = {s.host: s for s in SAMPLE_SERVERS}
            ctrl.catalog_status = 'ready'
            ctrl.engine.vpn = fake_vpn
            ctrl.update_settings('instant', '', [])

            self.assertTrue(ctrl.start_auto_mode()['ok'])
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and ctrl.get_state()['screen'] != 'connected':
                time.sleep(0.05)

            st = ctrl.get_state()
            self.assertEqual(st['screen'], 'connected')
            self.assertEqual(st['connection']['mode'], 'direct')
            self.assertIsNone(fake_vpn.proc)
            ctrl.shutdown()


class SplitTunnelScanTests(unittest.TestCase):
    def test_default_mode_is_3_candidate_verify_and_scan_uses_split_tunnel_while_connect_uses_full_tunnel(self):
        self.assertEqual(controller.read_settings(Path('nonexistent_path.json'))['scan_mode'], 'verify')
        self.assertEqual(controller.SCAN_MODE_CANDIDATES['verify'], 3)

        fake_vpn = FakeTunnel()
        eng = __import__('engine').Engine(lambda *a: None)
        eng.vpn = fake_vpn
        srv = SAMPLE_SERVERS[0]  # jp1245
        cancel = threading.Event()
        endpoints = {'Tokyo': '13.230.193.121', 'Chicago': '15.181.181.182'}

        def fake_measure(addrs, c, count=8, on_sample=None):
            return {k: probes.Stats(count, (86.0,) * count) for k in addrs}

        with patch('engine.probes.resolve', return_value=endpoints.copy()), \
             patch('engine.probes.measure', side_effect=fake_measure), \
             patch('engine.tunnel.ready', return_value='openvpn.exe'), \
             patch('engine.tunnel.profile', side_effect=lambda s: f'remote {s.ip} 53\n# {s.host}\n'), \
             patch('engine.sources', side_effect=lambda a: dict.fromkeys(a, fake_vpn.local or '192.168.1.5')):
            # 1. Ping test (scan_target) MUST use split-tunnel (/32 probe IP only!)
            eng.scan_target('Tokyo', [srv], LOGIN, cancel, samples=4)
            self.assertEqual(len(fake_vpn.started_configs), 1)
            scan_cfg = fake_vpn.started_configs[0]
            self.assertIn('pull-filter ignore "redirect-gateway"', scan_cfg)
            self.assertIn('pull-filter ignore "dhcp-option"', scan_cfg)
            self.assertIn('route 13.230.193.121 255.255.255.255 vpn_gateway', scan_cfg)
            # Must NOT route unrelated beacons like Chicago during Tokyo scan
            self.assertNotIn('15.181.181.182', scan_cfg)

            # 2. Explicit user connect MUST use full-PC tunnel (no redirect-gateway ignore!)
            eng.connect(srv, LOGIN, cancel)
            self.assertEqual(len(fake_vpn.started_configs), 2)
            connect_cfg = fake_vpn.started_configs[1]
            self.assertNotIn('pull-filter ignore "redirect-gateway"', connect_cfg)
            self.assertNotIn('route 13.230.193.121 255.255.255.255', connect_cfg)
            eng.disconnect()


class UIDesignContractTests(unittest.TestCase):
    def test_custom_server_routing_mode_defaults_full_and_supports_split_tunnel(self):
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / 'routes.json'
            with patch('controller.vault.read', return_value=LOGIN):
                ctrl = controller.RoutePilotController(
                    settings_path=sp,
                    auto_refresh_catalog=False,
                    auto_warm_fleet=False,
                )
                # Default templates are Full VPN
                self.assertTrue(all(r['routing_mode'] == 'full' for r in ctrl.get_state()['regions']))

                # Save a custom server with Split Tunnel routing mode
                res = ctrl.save_region({
                    'name': 'Custom Split',
                    'address': '104.160.131.3',
                    'probe_type': 'icmp',
                    'routing_mode': 'split',
                    'icon_type': 'emoji',
                    'icon_value': '⚡',
                })
                self.assertTrue(res['ok'])
                self.assertEqual(res['region']['routing_mode'], 'split')

                # Persists across reload
                ctrl2 = controller.RoutePilotController(
                    settings_path=sp,
                    auto_refresh_catalog=False,
                    auto_warm_fleet=False,
                )
                found = next(r for r in ctrl2.get_state()['regions'] if r['id'] == res['region']['id'])
                self.assertEqual(found['routing_mode'], 'split')

    def test_hidden_rule_rectangular_flags_and_english_default(self):
        root = Path(__file__).resolve().parents[1]
        css = (root / 'src' / 'ui' / 'styles.css').read_text('utf-8')
        html = (root / 'src' / 'ui' / 'index.html').read_text('utf-8')
        js = (root / 'src' / 'ui' / 'app.js').read_text('utf-8')

        # 1. Global [hidden] rule prevents empty red .alert-bar banner
        self.assertIn('[hidden]{display:none!important}', css)

        # 2. .flag must be rectangular (not border-radius:50%)
        flag_line = next(line for line in css.splitlines() if line.startswith('.flag{'))
        self.assertNotIn('border-radius:50%', flag_line)
        self.assertIn('width:54px;height:38px', flag_line)

        # 3. Default HTML interface is English, Instant mode toggle removed, bottom-right dock present
        self.assertIn('<html lang="en">', html)
        self.assertIn('>Disconnected<', html)
        self.assertNotIn('data-m="instant"', html)
        self.assertIn('id="conn-dock"', html)

        # 4. Ready screen must NOT auto-connect without user clicking Connect
        self.assertNotIn('autoTimer = later(() => doConnect()', js)

        # 5. All 14 flag SVGs exist
        flag_dir = root / 'src' / 'ui' / 'flags'
        for code in controller.VALID_FLAG_CODES:
            self.assertTrue((flag_dir / f'{code}.svg').is_file(), f'Missing flag SVG: {code}.svg')

    def test_exited_branding_assets_fonts_and_no_preview_artifacts(self):
        root = Path(__file__).resolve().parents[1]
        ui_dir = root / 'src' / 'ui'
        html = (ui_dir / 'index.html').read_text('utf-8')
        css = (ui_dir / 'styles.css').read_text('utf-8')
        js = (ui_dir / 'app.js').read_text('utf-8')

        # Exited brand, dual bridge alias, bundled fonts, flat.css & Windows icon
        self.assertIn('<title>Exited</title>', html)
        self.assertIn('flat.css', html)
        self.assertNotIn('id="tb-lang"', html)
        self.assertIn('window.ExitedBridge = window.RoutePilotBridge', js)
        self.assertIn('Select game server', js)
        self.assertIn('Game not detected?', js)
        self.assertIn('Choose application.', js)
        self.assertTrue((ui_dir / 'flat.css').is_file())
        self.assertTrue((ui_dir / 'fonts' / 'Geist-Variable.woff2').is_file())
        self.assertTrue((ui_dir / 'fonts' / 'GeistMono-Variable.woff2').is_file())
        self.assertTrue((root / 'assets' / 'exited.ico').is_file())

        # Scoped Auto Mode vs Scanning phase bars (no CSS collision)
        self.assertIn('.monitor .phases{', css)
        self.assertIn('.screen[data-screen=scanning] .phases{', css)

        # No preview files, unused rift.png, or console logs in production ui/
        self.assertFalse((ui_dir / 'preview.html').exists())
        self.assertFalse((ui_dir / 'rift.png').exists())
        self.assertFalse((root / 'OPEN_PREVIEW.html').exists())
        self.assertNotIn('rift.png', css)
        self.assertNotIn('console.log', js)
        self.assertNotIn('mode_instant', js)

    def test_legacy_instant_settings_normalized_while_preserving_user_data(self):
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / 'routes.json'
            sp.write_text(json.dumps({
                'scan_mode': 'instant',
                'riot': '104.160.131.3',
                'hosts': ['jp1285.nordvpn.com'],
                'locale': 'ko',
                'regions': [{
                    'id': 'custom-1',
                    'name': 'My Server',
                    'address': '104.160.131.3',
                    'probe_type': 'icmp',
                    'routing_mode': 'split',
                    'icon_type': 'emoji',
                    'icon_value': '⚡',
                }],
            }), encoding='utf-8')
            loaded = controller.read_settings(sp)
            self.assertEqual(loaded['scan_mode'], 'verify')
            self.assertEqual(loaded['riot_ip'], '104.160.131.3')
            self.assertEqual(loaded['custom_hosts'], ['jp1285.nordvpn.com'])
            self.assertEqual(loaded['locale'], 'ko')
            self.assertEqual(len(loaded['regions']), 1)
            self.assertEqual(loaded['regions'][0]['routing_mode'], 'split')

    def test_corrupt_credentials_onboarding_retry_save_and_delete_lifecycle(self):
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / 'routes.json'
            cred_file = Path(td) / 'credentials.dat'
            cred_file.write_bytes(b'{corrupt-json')
            with patch('controller.vault.CREDENTIALS_PATH', cred_file), \
                 patch('vault.CREDENTIALS_PATH', cred_file):
                ctrl = controller.RoutePilotController(
                    settings_path=sp,
                    auto_refresh_catalog=False,
                    auto_warm_fleet=False,
                )
                st = ctrl.get_state()
                self.assertEqual(st['screen'], 'onboarding')
                self.assertFalse(st['has_credentials'])
                self.assertTrue(st['credentials_corrupt'])

                # Invalid input (space in username) fails cleanly and stays on onboarding
                bad = ctrl.save_credentials('bad user', 'pass1234')
                self.assertFalse(bad['ok'])
                self.assertEqual(ctrl.get_state()['screen'], 'onboarding')

                # Retry with valid credentials succeeds and advances to select
                ok = ctrl.save_credentials('valid_user', 'valid_pass_123')
                self.assertTrue(ok['ok'])
                st2 = ctrl.get_state()
                self.assertEqual(st2['screen'], 'select')
                self.assertTrue(st2['has_credentials'])
                self.assertFalse(st2['credentials_corrupt'])

                # Re-launch skips onboarding
                ctrl2 = controller.RoutePilotController(
                    settings_path=sp,
                    auto_refresh_catalog=False,
                    auto_warm_fleet=False,
                )
                self.assertEqual(ctrl2.get_state()['screen'], 'select')

                # Delete credentials returns to onboarding
                deleted = ctrl2.delete_credentials()
                self.assertTrue(deleted['ok'])
                self.assertEqual(ctrl2.get_state()['screen'], 'onboarding')
                self.assertFalse(ctrl2.get_state()['has_credentials'])
                ctrl.shutdown()
                ctrl2.shutdown()

    def test_monitor_distinguishes_unmeasured_and_records_traffic_history(self):
        eng = __import__('engine').Engine(lambda *a: None)
        eng.vpn = FakeTunnel()
        eng.vpn.local = None  # Direct mode
        eng.active = None
        ticks = []
        pings = iter([46.0, 47.5, 46.5])
        io_seq = iter([
            {'Ethernet': MagicMock(bytes_recv=1000, bytes_sent=500)},
            {'Ethernet': MagicMock(bytes_recv=1000, bytes_sent=500)},  # true 0 B/s delta
            {'Ethernet': MagicMock(bytes_recv=11240, bytes_sent=5620)},
        ])

        with patch('monitor.probes.probe_once', side_effect=lambda ip, timeout=0.9: next(pings, 46.0)), \
             patch('monitor.find_default_local_ip', return_value='192.168.1.50'), \
             patch('monitor.find_interface_for_ip', return_value='Ethernet'), \
             patch('monitor.psutil.net_io_counters', side_effect=lambda pernic=True: next(io_seq, {'Ethernet': MagicMock(bytes_recv=11240, bytes_sent=5620)})), \
             patch('monitor.detect_game_connections', return_value=[]):
            mon = __import__('monitor').TelemetryMonitor(
                engine=eng,
                target='Chicago',
                target_ip='15.181.181.182',
                is_icmp=False,
                direct_baseline_ms=47.0,
                on_update=ticks.append,
                on_dropped=lambda: None,
                interval=0.04,
            )
            mon.start()
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and len(ticks) < 3:
                time.sleep(0.02)
            mon.stop()

        self.assertGreaterEqual(len(ticks), 3)
        # Tick 0: jitter & bandwidth unmeasured -> None (not 0)
        self.assertIsNone(ticks[0]['jitter_ms'])
        self.assertIsNone(ticks[0]['rx_kbps'])
        self.assertIsNone(ticks[0]['total_mb'])
        # Tick 1: measured true 0.0 KB/s delta & measured jitter > 0
        self.assertEqual(ticks[1]['rx_kbps'], 0.0)
        self.assertEqual(ticks[1]['tx_kbps'], 0.0)
        self.assertEqual(ticks[1]['jitter_ms'], 1.5)
        self.assertEqual(ticks[1]['total_mb'], 0.0)
        # Tick 2: positive bandwidth & history includes rx/tx
        self.assertGreater(ticks[2]['rx_kbps'], 0.0)
        self.assertIn('rx', ticks[2]['history'][-1])
        self.assertIn('tx', ticks[2]['history'][-1])

    def test_deep_candidate_refinement_and_prefix16_diversity(self):
        scanner = __import__('scanner')
        servers = [
            # Two Tokyo subnets on SAME /16 (187.15.x.x)
            Server('jp1001.nordvpn.com', '187.15.134.20', 'Tokyo', 10),
            Server('jp1002.nordvpn.com', '187.15.135.20', 'Tokyo', 12),
            # Distinct /16 Tokyo transit (196.247.x.x) within +12ms
            Server('jp2001.nordvpn.com', '196.247.10.20', 'Tokyo', 15),
            # Noisy/lossy Tokyo fluke (fast initial single packet, terrible burst)
            Server('jp3001.nordvpn.com', '45.10.10.20', 'Tokyo', 15),
            # High-load congested Tokyo server
            Server('jp4001.nordvpn.com', '89.10.10.20', 'Tokyo', 92),
            # Relay in Seattle
            Server('us13822.nordvpn.com', '187.15.92.16', 'Seattle', 18),
        ]
        raw_results = (
            scanner.PrescreenResult(servers[3], 82.0, 'global', 'icmp_win32'),  # lucky fluke
            scanner.PrescreenResult(servers[4], 84.0, 'global', 'icmp_win32'),  # 92% load
            scanner.PrescreenResult(servers[0], 86.0, 'global', 'icmp_win32'),
            scanner.PrescreenResult(servers[1], 86.5, 'global', 'icmp_win32'),
            scanner.PrescreenResult(servers[2], 90.0, 'global', 'icmp_win32'),
            scanner.PrescreenResult(servers[5], 9.0, 'global', 'icmp_win32'),
        )
        fleet = scanner.FleetScanSummary(len(servers), len(servers), len(servers), 0.8, time.time(), raw_results)

        def fake_burst(ip, cancel, init_rtt):
            if ip == '45.10.10.20':
                return 84.0, 18.0, 33.3, 'icmp_win32'  # lossy & jittery!
            if ip == '89.10.10.20':
                return 84.5, 4.0, 0.0, 'icmp_win32'
            return init_rtt, 0.6, 0.0, 'icmp_win32'

        refined = scanner.refine_fleet_for_region(fleet, 'Tokyo', threading.Event(), burst_fn=fake_burst)
        champions, _ = scanner.select_champions_from_fleet(refined, servers, 'Tokyo', limit=3, instant=False)
        hosts = [s.host for s in champions]
        # Must pick #1 clean Tokyo (jp1001), #2 distinct /16 Tokyo (jp2001), and #3 Seattle relay (us13822)
        self.assertEqual(hosts[0], 'jp1001.nordvpn.com')
        self.assertIn('jp2001.nordvpn.com', hosts)
        self.assertIn('us13822.nordvpn.com', hosts)
        self.assertNotIn('jp3001.nordvpn.com', hosts)
        self.assertNotIn('jp4001.nordvpn.com', hosts)

    def test_custom_split_apps_persistence_and_auto_app_picker_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / 'routes.json'
            with patch('controller.vault.read', return_value=LOGIN):
                ctrl = controller.RoutePilotController(
                    settings_path=sp,
                    auto_refresh_catalog=False,
                    auto_warm_fleet=False,
                )
                # 1. Custom server saves split_apps & reloads cleanly
                res = ctrl.save_region({
                    'name': 'Custom App Split',
                    'address': '104.160.131.3',
                    'probe_type': 'icmp',
                    'routing_mode': 'split',
                    'split_apps': ['C:\\Games\\MyGame.exe', 'helper.exe'],
                    'icon_type': 'emoji',
                    'icon_value': '🎮',
                })
                self.assertTrue(res['ok'])
                self.assertEqual(res['region']['split_apps'], ['MyGame.exe', 'helper.exe'])

                ctrl2 = controller.RoutePilotController(
                    settings_path=sp,
                    auto_refresh_catalog=False,
                    auto_warm_fleet=False,
                )
                found = next(r for r in ctrl2.get_state()['regions'] if r['id'] == res['region']['id'])
                self.assertEqual(found['split_apps'], ['MyGame.exe', 'helper.exe'])

                # 2. Process-targeted match detection for arbitrary unlisted executable
                fake_proc = MagicMock()
                fake_proc.info = {'pid': 7777, 'name': 'MyCustomApp.exe', 'exe': 'C:\\Apps\\MyCustomApp.exe'}
                fake_proc.cmdline.return_value = ['MyCustomApp.exe']
                udp_conn = MagicMock()
                udp_conn.type = socket.SOCK_DGRAM
                udp_conn.raddr = MagicMock(ip='104.160.131.50', port=7777)
                udp_conn.laddr = MagicMock(ip='192.168.1.5', port=51000)
                udp_conn.status = 'NONE'
                fake_proc.net_connections.return_value = [udp_conn]

                sys_proc = MagicMock()
                sys_proc.info = {'pid': 4, 'name': 'svchost.exe', 'exe': ''}
                sys_proc.net_connections.return_value = []

                with patch('autodetect.psutil.process_iter', return_value=[sys_proc, fake_proc]):
                    apps = ctrl.list_applications()
                    self.assertEqual(len(apps), 1)
                    self.assertEqual(apps[0]['process'], 'MyCustomApp.exe')
                    self.assertEqual(apps[0]['active_sockets'], 1)

                    match, running = autodetect.detect_match_for_process('MyCustomApp.exe')
                    self.assertTrue(running)
                    self.assertIsNotNone(match)
                    self.assertEqual(match.remote_ip, '104.160.131.50')
                    self.assertEqual(match.remote_port, 7777)
                    self.assertEqual(match.source, 'manual_app')

                ctrl.shutdown()
                ctrl2.shutdown()


class FastConnectAndShadowProbeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings_path = Path(self.tmp.name) / 'routes.json'

    def test_fast_connect_single_auth_shadow_probe_better_route_and_switch(self):
        primary_vpn = FakeTunnel()
        shadow_tunnels: list[FakeTunnel] = []

        def make_shadow():
            st = FakeTunnel()
            # Distinct internal 10.x IP so there is no collision with Tunnel #1 (10.8.0.2)
            def _start(exe, config, login, cancel):
                st.started_configs.append(config)
                st.proc = True
                st.local = '10.8.0.9'
                st.routed_ok = True
            st.start = _start
            shadow_tunnels.append(st)
            return st

        def fake_probes_measure(addrs, cancel, count=8, on_sample=None, **kwargs):
            src = kwargs.get('source_ip')
            if src == '10.8.0.9':
                # Shadow candidate #2 is 22 ms faster than active Tunnel #1!
                return {k: probes.Stats(count, (62.0,) * count) for k in addrs}
            if primary_vpn.alive():
                return {k: probes.Stats(count, (84.0,) * count) for k in addrs}
            # Direct baseline before VPN
            return {k: probes.Stats(count, (112.0,) * count) for k in addrs}

        with patch('controller.vault.read', return_value=LOGIN), \
             patch('controller.tunnel.elevated', return_value=True), \
             patch('controller.tunnel.executable', return_value=Path('openvpn.exe')), \
             patch('engine.tunnel.ready', return_value='openvpn.exe'), \
             patch('engine.tunnel.has_wintun', return_value=True), \
             patch('engine.tunnel.find_physical_default_gateway', return_value=('192.168.1.1', '192.168.1.5')), \
             patch('engine.tunnel.add_host_bypass_route', return_value=True) as mock_add_bypass, \
             patch('engine.tunnel.delete_host_bypass_route') as mock_del_bypass, \
             patch('engine.tunnel.find_interface_index_for_ip', return_value=17), \
             patch('engine.tunnel.profile', side_effect=lambda s: f'remote {s.ip} 53\n# {s.host}\n'), \
             patch('engine.probes.resolve', return_value={'Tokyo': '15.181.181.182'}), \
             patch('engine.probes.measure', side_effect=fake_probes_measure), \
             patch('controller.probes.measure', side_effect=fake_probes_measure), \
             patch('engine.sources', side_effect=lambda a: dict.fromkeys(a, primary_vpn.local or '192.168.1.5')), \
             patch('controller.scanner.probe_entrance_fast_icmp', side_effect=lambda ip, ev, timeout_ms=750: (FAKE_RTT.get(ip), 'icmp')), \
             patch('monitor.probes.probe_once', return_value=84.0), \
             patch('monitor.detect_game_connections', return_value=[]):

            ctrl = controller.RoutePilotController(
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
                auto_warm_fleet=False,
            )
            ctrl.servers = {s.host: s for s in SAMPLE_SERVERS}
            ctrl.catalog_status = 'ready'
            ctrl.engine.vpn = primary_vpn
            ctrl.engine._new_shadow_tunnel = make_shadow
            ctrl.engine.auth_cooldown_sec = 0.0
            ctrl._shadow_cooldown_sec = 0.05
            ctrl._shadow_between_sec = 0.02

            # 1. Fast-connect immediately opens ONLY 1 tunnel (Top-1) and enters Connected!
            self.assertTrue(ctrl.fast_connect('Tokyo')['ok'])
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and ctrl.get_state()['screen'] != 'connected':
                time.sleep(0.03)

            st = ctrl.get_state()
            self.assertEqual(st['screen'], 'connected')
            self.assertEqual(st['connection']['server']['host'], 'jp1245.nordvpn.com')
            self.assertEqual(len(primary_vpn.started_configs), 1)

            # Feed a telemetry snapshot so shadow probe compares against live 84.0 ms ping
            with ctrl._lock:
                ctrl.telemetry = {'current_ms': 84.0, 'avg_ms': 84.0}

            # 2. Background Dual-Wintun shadow probe discovers faster backup -> better_route populated!
            deadline2 = time.monotonic() + 5.0
            while time.monotonic() < deadline2 and ctrl.get_state()['better_route'] is None:
                time.sleep(0.04)

            st2 = ctrl.get_state()
            br = st2['better_route']
            self.assertIsNotNone(br)
            self.assertEqual(br['ms'], 62.0)
            self.assertGreaterEqual(br['saved_ms'], 20.0)
            self.assertIn(st2['shadow_status'], ('found', 'probing'))
            # Shadow tunnel must use zero-route options and Full VPN must add+clean bypass route
            self.assertTrue(len(shadow_tunnels) >= 1)
            self.assertIn('pull-filter ignore "redirect-gateway"', shadow_tunnels[0].started_configs[0])
            self.assertTrue(mock_add_bypass.called)
            self.assertTrue(mock_del_bypass.called)
            # Active Tunnel #1 stayed connected untouched throughout shadow probing!
            self.assertTrue(primary_vpn.alive())

            # 3. One-click Switch swaps Tunnel #1 cleanly to the better server and clears banner
            better_host = br['host']
            self.assertTrue(ctrl.switch_server(better_host)['ok'])
            deadline3 = time.monotonic() + 5.0
            while time.monotonic() < deadline3 and (
                ctrl.get_state()['screen'] != 'connected'
                or ctrl.get_state()['connection']['server']['host'] != better_host
            ):
                time.sleep(0.03)

            st3 = ctrl.get_state()
            self.assertEqual(st3['screen'], 'connected')
            self.assertEqual(st3['connection']['server']['host'], better_host)
            self.assertIsNone(st3['better_route'])
            ctrl.shutdown()

    def test_shadow_probe_aborts_cleanly_on_internal_ip_collision(self):
        primary_vpn = FakeTunnel()
        primary_vpn.proc = True
        primary_vpn.local = '10.100.0.2'

        colliding_shadow = FakeTunnel()
        def _collide_start(exe, config, login, cancel):
            colliding_shadow.proc = True
            colliding_shadow.local = '10.100.0.2'  # Same IP as Tunnel #1!
        colliding_shadow.start = _collide_start

        with patch('engine.tunnel.ready', return_value='openvpn.exe'), \
             patch('engine.tunnel.has_wintun', return_value=True), \
             patch('engine.tunnel.profile', return_value='remote 187.15.136.35 53\n'):
            eng = controller.Engine(lambda *_: None)
            eng.vpn = primary_vpn
            eng.split_mode = True
            eng._new_shadow_tunnel = lambda: colliding_shadow
            res = eng.shadow_probe_server(
                SAMPLE_SERVERS[1], LOGIN, threading.Event(), 'Tokyo', '15.181.181.182'
            )
            self.assertIsNone(res)
            # Colliding shadow was stopped, while Tunnel #1 stayed alive!
            self.assertFalse(colliding_shadow.alive())
            self.assertTrue(primary_vpn.alive())

    def test_dismiss_better_route_clears_banner(self):
        with patch('controller.vault.read', return_value=LOGIN):
            ctrl = controller.RoutePilotController(
                settings_path=self.settings_path,
                auto_refresh_catalog=False,
                auto_warm_fleet=False,
            )
            with ctrl._lock:
                ctrl.better_route = {
                    'host': 'jp1285.nordvpn.com', 'label': 'JP1285', 'city': 'Tokyo',
                    'ip': '187.15.136.35', 'load': 11, 'ms': 62.0, 'current_ms': 84.0,
                    'saved_ms': 22.0, 'saved_pct': 26.2, 'loss_pct': 0.0,
                }
                ctrl.shadow_status = 'found'
            self.assertIsNotNone(ctrl.get_state()['better_route'])
            self.assertTrue(ctrl.dismiss_better_route()['ok'])
            self.assertIsNone(ctrl.get_state()['better_route'])
            self.assertEqual(ctrl.get_state()['shadow_status'], 'done')
            ctrl.shutdown()


if __name__ == '__main__':
    unittest.main()
