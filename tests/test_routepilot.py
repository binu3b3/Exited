import threading
import unittest
from unittest.mock import Mock, patch

import catalog
import engine
import probes
import tunnel
import vault

SERVER = catalog.Server('jp1274.nordvpn.com', '187.15.136.26', 'Tokyo', 18)
LOGIN = vault.Login('synthetic-test', 'temporary-example')


class FakeTunnel:
    def __init__(self):
        self.proc = None
        self.local = None

    def start(self, exe, config, login, cancel):
        self.proc = True
        self.local = '10.8.0.2'

    def routed(self, addresses):
        return bool(self.proc)

    def stop(self):
        self.proc = self.local = None


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.cancel = threading.Event()
        self.runner = engine.Engine(lambda *args: self.events.append(args))
        self.vpn = self.runner.vpn = FakeTunnel()
        self.endpoints = {'Tokyo': '13.230.193.121', 'Oregon': '44.250.69.135'}
        self.warmup = Mock(return_value={'Tokyo': probes.Stats(2, (87., 88.))})
        for f in [patch('engine.probes.resolve', return_value=self.endpoints.copy()),
                  patch('engine.probes.measure', self.warmup),
                  patch('engine.tunnel.ready', return_value='test'),
                  patch('engine.tunnel.profile', return_value='profile'),
                  patch('engine.sources', side_effect=lambda a: dict.fromkeys(a, self.vpn.local or '192.168.0.2'))]:
            f.start()
            self.addCleanup(f.stop)

    def test_each_destination_selects_its_own_best_route(self):
        def fake_measure(addresses, cancel):
            self.assertEqual(addresses, self.endpoints)
            times = [89, 171] if self.vpn.proc else [235, 12]
            return {k: probes.Stats(10, (v,) * 10) for k, v in zip(addresses, times)}
        with patch('engine.measure', side_effect=fake_measure):
            self.assertEqual(self.runner.compare([SERVER], LOGIN, self.cancel), 0)
        results = {row[1]:row[2] for row in self.events if row[0] == 'result'}
        self.assertEqual(probes.best(results, 'Tokyo'), SERVER.host)
        self.assertEqual(probes.best(results, 'Oregon'), 'direct')
        self.assertIsNone(self.vpn.proc)
        self.runner.connect(SERVER, LOGIN, self.cancel)
        self.assertEqual(self.runner.active, SERVER.host)
        self.runner.disconnect()
        self.assertIsNone(self.runner.active)
        self.assertIsNone(self.vpn.proc)

    def test_cancel_while_measuring_cleans_up(self):
        with patch('engine.measure', side_effect=[{}, InterruptedError()]):
            with self.assertRaises(InterruptedError):
                self.runner.compare([SERVER], LOGIN, self.cancel)
        self.assertIsNone(self.vpn.proc)
        self.assertFalse(any(e[:2] == ('result', SERVER.host) for e in self.events))

    def test_disconnected_route_cannot_win(self):
        def interrupted(addresses, cancel):
            self.vpn.stop()
            return {'Tokyo': probes.Stats(10, (3,) * 10)}
        with patch('engine.measure', side_effect=interrupted):
            self.assertEqual(self.runner.compare([SERVER], LOGIN, self.cancel), 1)
        self.assertFalse(any(e[:2] == ('result', SERVER.host) for e in self.events))

    def test_auth_error_does_not_retry_next_server(self):
        with patch.object(self.vpn, 'start', side_effect=tunnel.LoginError('authentication')) as start, patch('engine.measure', return_value={}):
            with self.assertRaises(tunnel.LoginError):
                self.runner.compare([SERVER, SERVER], LOGIN, self.cancel)
            start.assert_called_once()
        self.assertIsNone(self.vpn.proc)

    def test_blank_login_cannot_start_openvpn(self):
        with self.assertRaises(tunnel.LoginError):
            self.runner.connect(SERVER, None, self.cancel)
        self.assertIsNone(self.vpn.proc)

    def test_cancel_before_dns_requests(self):
        self.cancel.set()
        with patch('engine.probes.resolve', side_effect=AssertionError):
            with self.assertRaises(InterruptedError):
                self.runner.compare([SERVER], LOGIN, self.cancel)

    def test_connected_without_received_packets_is_not_a_success(self):
        self.warmup.return_value = {'Tokyo': probes.Stats(2, ())}
        with patch('engine.measure', return_value={'Tokyo': probes.Stats(10, ())}), \
             patch('engine.tunnel.tcp_reachable', return_value=False, create=True), \
             patch('engine.tunnel.has_tap', return_value=False, create=True):
            failed = self.runner.compare([SERVER], LOGIN, self.cancel)
            self.assertEqual(failed, 1)
            self.assertTrue(any(e[:2] == ('failed', SERVER.host) for e in self.events))
            self.assertFalse(any(e[:2] == ('result', SERVER.host) for e in self.events))
            with self.assertRaises(tunnel.RouteError):
                self.runner.connect(SERVER, LOGIN, self.cancel)
        self.assertIsNone(self.runner.active)
        self.assertIsNone(self.vpn.proc)

    def test_retry_with_compatibility_driver_after_zero_inbound_traffic(self):
        self.warmup.side_effect = [{'Tokyo': probes.Stats(2, ())}, {'Tokyo': probes.Stats(2, (88.,))}]
        with patch('engine.tunnel.tcp_reachable', return_value=False, create=True), \
             patch('engine.tunnel.has_tap', return_value=True, create=True), \
             patch.object(self.vpn, 'start', wraps=self.vpn.start) as start:
            self.runner.connect(SERVER, LOGIN, self.cancel)
            self.assertEqual(start.call_count, 2)
            self.assertIn('windows-driver tap-windows6', start.call_args.args[1])
        self.assertEqual(self.runner.active, SERVER.host)
        self.runner.disconnect()

    def test_all_measurements_lost_after_warmup_do_not_count_as_success(self):
        with patch('engine.measure', side_effect=[{'Tokyo': probes.Stats(10, (235.,)*10)},
                                                  {'Tokyo': probes.Stats(10, ())}]):
            self.assertEqual(self.runner.compare([SERVER], LOGIN, self.cancel), 1)
        self.assertIsNone(self.vpn.proc)

    def test_baseline_only_needs_no_vpn_or_account(self):
        with patch('engine.measure', return_value={}), patch('engine.tunnel.ready', side_effect=AssertionError):
            self.runner.compare([], None, self.cancel)
        self.assertIn(('result', 'direct', {}), self.events)


class SafetyTests(unittest.TestCase):
    def test_broken_vault_entry_is_removable(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'credentials.dat'
            p.write_text('synthetic corrupt value', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '손상'):
                vault.read(p)
            vault.delete(p)
            self.assertFalse(p.exists())
            self.assertIsNone(vault.read(p))

    def test_management_auth_error_without_final_newline(self):
        t = tunnel.Tunnel()
        t.channel = Mock()
        t.channel.recv.side_effect = [b'>INFO:OpenVPN Management Interface Version 4\r\n>HOLD:Waiting\r\n',
                                      b'>STATE:1,EXITING,auth-failure', b'']
        with self.assertRaises(tunnel.LoginError):
            t._until_connected(threading.Event())
        self.assertIsNone(t.local)

    def test_only_connected_success_with_tunnel_address_is_ready(self):
        t = tunnel.Tunnel()
        t.channel = Mock()
        t.channel.recv.side_effect = [b'>INFO:OpenVPN Management Interface Version 4\r\n>HOLD:Waiting\r\n',
                                      b'>STATE:0,AUTH,,,,\n>STATE:1,CONNE', b'CTED,SUCCESS,10.4.2.6,1.1.1.1,1231\r\n']
        t._until_connected(threading.Event())
        self.assertEqual(t.local, '10.4.2.6')

    def test_credentials_cannot_add_profile_lines(self):
        for password in ('', 'p\nup file', '</auth-user-pass>', 'password\x00'):
            with self.assertRaises(ValueError):
                vault.Login('test', password)
        self.assertNotIn(LOGIN.password, repr(LOGIN))

    def test_nord_26_profile_preserves_tls_crypt_without_legacy_framing(self):
        raw = (f'client\ndev tun\nproto udp\nremote {SERVER.ip} 53\nverify-x509-name CN={SERVER.host}\n'
               'remote-cert-tls server\ntls-version-min 1.2\n<ca>\n-----BEGIN CERTIFICATE-----\nQUJD\n'
               '-----END CERTIFICATE-----\n</ca>\n<tls-crypt>\n# key\n-----BEGIN OpenVPN Static key V1-----\n'
               + 'a'*32 + '\n' + ('b'*32+'\n')*15 + '-----END OpenVPN Static key V1-----\n</tls-crypt>\n')
        response = Mock()
        response.geturl.return_value = ('https://downloads.nordcdn.com/configs/files/ovpn_udp/servers/'
                                        f'{SERVER.host}.udp_2.6.ovpn')
        response.read.return_value = raw.encode()
        with patch('tunnel.urlopen') as fetch:
            fetch.return_value.__enter__.return_value = response
            cfg = tunnel.profile(SERVER)
        self.assertEqual(fetch.call_args.args[0], response.geturl.return_value)
        self.assertIn(f'remote {SERVER.ip} 53\n', cfg)
        self.assertIn('<tls-crypt>', cfg)
        self.assertNotIn('key-direction', cfg)
        self.assertNotIn('<tls-auth>', cfg)
        self.assertNotIn('comp-lzo', cfg)

    def test_profile_pins_selected_server_ignores_other_options(self):
        text = f'''proto udp
remote {SERVER.ip} 53
verify-x509-name CN={SERVER.host}
remote-cert-tls server
up some-file
plugin ignore-me
<ca>
-----BEGIN CERTIFICATE-----
QUJD
-----END CERTIFICATE-----
</ca>
<tls-crypt>
-----BEGIN OpenVPN Static key V1-----
''' + ('a' * 32 + '\n') * 16 + '-----END OpenVPN Static key V1-----\n</tls-crypt>'
        cfg = tunnel.parse_profile(SERVER.host, SERVER.ip, text)
        self.assertNotIn('some-file', cfg)
        self.assertNotIn('plugin', cfg)
        self.assertIn(f'verify-x509-name {SERVER.host} name', cfg)
        with self.assertRaises(tunnel.RouteError):
            tunnel.parse_profile('jp1275.nordvpn.com', SERVER.ip, text)
        with self.assertRaises(tunnel.RouteError):
            tunnel.parse_profile(SERVER.host, '1.1.1.1', text)


if __name__ == '__main__':
    unittest.main()
