"""Unit tests for the RoutePilot Universal Online Game Detection Framework."""
from __future__ import annotations

from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import MagicMock

import game_framework as gf
from game_framework.adapters import (
    CatalogGameAdapter,
    GameSpec,
    GenericOnlineGameAdapter,
    LeagueOfLegendsAdapter,
    ValorantAdapter,
)
from game_framework.models import GameAdapter, GameSession, MatchPhase, ProcessInfo
from game_framework.signals import ProcessSnapshot


def _fake_psutil(
    *,
    conns_by_pid: dict[int, list] | None = None,
    cmdline_by_pid: dict[int, list[str]] | None = None,
    exe_by_pid: dict[int, str] | None = None,
):
    conns_by_pid = conns_by_pid or {}
    cmdline_by_pid = cmdline_by_pid or {}
    exe_by_pid = exe_by_pid or {}

    ps = MagicMock()

    def _proc(pid):
        p = MagicMock()
        p.net_connections.return_value = conns_by_pid.get(pid, [])
        p.cmdline.return_value = cmdline_by_pid.get(pid, [])
        p.exe.return_value = exe_by_pid.get(pid, '')
        return p

    ps.Process.side_effect = _proc
    return ps


def _make_conn(ip: str, port: int, *, udp: bool = True, local_ip: str = '192.168.1.5'):
    c = MagicMock()
    c.type = socket.SOCK_DGRAM if udp else socket.SOCK_STREAM
    c.status = 'NONE' if udp else 'ESTABLISHED'
    c.raddr = MagicMock(ip=ip, port=port)
    c.laddr = MagicMock(ip=local_ip, port=54000)
    return c


class ValorantAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / 'ShooterGame.log'

    def test_valorant_lifecycle_lobby_pregame_ingame_and_return_to_menu(self):
        adapter = ValorantAdapter(log_path=self.log)
        fw = gf.GameDetectionFramework([adapter])
        snap = ProcessSnapshot(
            [ProcessInfo(19544, 'VALORANT-Win64-Shipping.exe')],
            psutil_mod=_fake_psutil(),
        )

        # 1. Main Menu -> LOBBY (with full ping list containing atlanta/chicago, plus preferredgamepods=norcal,oregon)
        self.log.write_text(
            '[2026.12.29-18.18.52]LogGameFlowStateManager: Broadcasting state changed to MainMenu\n'
            '[2026.12.29-18.18.52]LogPlatformCommon: URL [GET https://glz-na-1.na.a.pvp.net/parties/v1/players/abc?aresriot.aws-atl2-prod.na-gp-atlanta-2=70&aresriot.aws-chi2-prod.na-gp-chicago-2=47&aresriot.aws-usw1-prod.na-gp-norcal-1=25&aresriot.aws-usw2-prod.na-gp-oregon-1=15&preferredgamepods=aresriot.aws-usw1-prod.na-gp-norcal-1,aresriot.aws-usw2-prod.na-gp-oregon-1]\n',
            encoding='utf-8',
        )
        active, lobby = fw.detect_active_match(snap)
        self.assertIsNone(active)
        self.assertIsNotNone(lobby)
        self.assertEqual(lobby.game_name, 'VALORANT')
        self.assertEqual(lobby.phase, MatchPhase.LOBBY)

        # 2. Agent Select -> PREGAME (still not active match)
        with open(self.log, 'a', encoding='utf-8') as fh:
            fh.write('[2026.12.29-18.20.10]LogGameFlowStateManager: Transitioning from MainMenu to TransitionToPregame\n')
        active2, lobby2 = fw.detect_active_match(snap)
        self.assertIsNone(active2)
        self.assertEqual(lobby2.phase, MatchPhase.PREGAME)

        # 3. Match starts -> IN_MATCH; must resolve to N. California (from preferredgamepods), NOT Atlanta or Chicago!
        with open(self.log, 'a', encoding='utf-8') as fh:
            fh.write(
                '[2026.12.29-18.20.46]LogPlatformSessionManager: Loopstate changed from PREGAME to INGAME\n'
                '[2026.12.29-18.20.47]LogTravelManager: Beginning travel to 192.207.0.1:7161\n'
                '[2026.12.29-18.20.51]LogMapLoadModel: Update: [Map Name: Ascent | Changed: FALSE]\n'
                '[2026.12.29-18.21.01]LogGameFlowStateManager: Broadcasting state changed to InGame\n'
            )
        active3, _ = fw.detect_active_match(snap)
        self.assertIsNotNone(active3)
        self.assertEqual(active3.game_id, 'valorant')
        self.assertEqual(active3.phase, MatchPhase.IN_MATCH)
        self.assertEqual(active3.server_ip, '192.207.0.1')
        self.assertEqual(active3.server_port, 7161)
        self.assertEqual(active3.map_name, 'Ascent')
        self.assertTrue(fw.is_session_active(active3, snap))

        loc = fw.resolve_location(active3)
        self.assertIsNotNone(loc)
        self.assertEqual(loc.city, 'N. California')
        self.assertEqual(loc.nearest_beacon, 'N. California')
        self.assertEqual(loc.source, 'gamepod')
        self.assertIn('San Francisco', loc.primary_cities)
        self.assertIn('Seattle', loc.primary_cities)

        # 4. Match ends & player returns to MainMenu while VALORANT exe stays open -> session ends!
        with open(self.log, 'a', encoding='utf-8') as fh:
            fh.write('[2026.12.29-18.55.00]LogGameFlowStateManager: Broadcasting state changed to MainMenu\n')
        self.assertFalse(fw.is_session_active(active3, snap))

    def test_valorant_gamepod_regions_map_accurately(self):
        adapter = ValorantAdapter(log_path=self.log)
        cases = [
            ('aresriot.aws-apne1-prod.ap-gp-tokyo-1', 'Tokyo', 'Tokyo'),
            ('aresriot.aws-apne2-prod.kr-gp-seoul-1', 'Seoul', 'Seoul'),
            ('aresriot.aws-usw2-prod.na-gp-oregon-1', 'Oregon', 'Oregon'),
            ('aresriot.aws-euc1-prod.eu-gp-frankfurt-1', 'Frankfurt', 'Frankfurt'),
        ]
        for pod, expected_city, expected_beacon in cases:
            sess = GameSession(
                game_id='valorant', game_name='VALORANT', vendor='Riot Games',
                process='VALORANT-Win64-Shipping.exe', pid=1, phase=MatchPhase.IN_MATCH,
                server_ip='192.207.0.1', server_port=7161, region_hint=pod,
            )
            loc = adapter.resolve_location(sess)
            self.assertEqual(loc.city, expected_city)
            self.assertEqual(loc.nearest_beacon, expected_beacon)

    def test_valorant_ignores_riot_xmpp_tcp_5223_and_prefers_log_match_ip(self):
        adapter = ValorantAdapter(log_path=self.log)
        fw = gf.GameDetectionFramework([adapter])
        # Simulate live Riot XMPP chat TCP:5223 + HTTPS TCP:443 sockets on VALORANT
        ps = _fake_psutil(
            conns_by_pid={
                4040: [
                    _make_conn('172.65.217.212', 5223, udp=False),
                    _make_conn('172.65.217.212', 443, udp=False),
                ]
            }
        )
        snap = ProcessSnapshot([ProcessInfo(4040, 'VALORANT-Win64-Shipping.exe')], psutil_mod=ps)

        # 1. In Lobby: TCP 5223 XMPP MUST NOT trigger match detection or appear in monitor endpoints
        self.log.write_text(
            '[2026.12.30-00.19.23]LogPlatformSessionManager: Loopstate changed from INVALID to MENUS\n',
            encoding='utf-8',
        )
        active, lobby = fw.detect_active_match(snap)
        self.assertIsNone(active)
        self.assertIsNotNone(lobby)
        self.assertEqual(lobby.phase, MatchPhase.LOBBY)
        mon_lobby = fw.monitor_games(snapshot=snap)
        self.assertEqual(mon_lobby[0]['endpoints'], [])

        # 2. In Match: ShooterGame.log UDP match server MUST take priority over TCP 5223
        with open(self.log, 'a', encoding='utf-8') as fh:
            fh.write(
                '[2026.12.30-00.20.20]LogPlatformSessionManager: Loopstate changed from MENUS to INGAME\n'
                '[2026.12.30-00.20.29]LogTravelManager: Beginning travel to 43.229.65.1:7056\n'
            )
        active2, _ = fw.detect_active_match(snap)
        self.assertIsNotNone(active2)
        self.assertEqual(active2.server_ip, '43.229.65.1')
        self.assertEqual(active2.server_port, 7056)
        self.assertEqual(active2.proto, 'UDP')
        self.assertEqual(active2.source, 'valorant_log')
        mon_match = fw.monitor_games(snapshot=snap)
        self.assertEqual(mon_match[0]['endpoints'][0]['remote_ip'], '43.229.65.1')
        self.assertEqual(mon_match[0]['endpoints'][0]['remote_port'], 7056)
        self.assertEqual(mon_match[0]['endpoints'][0]['proto'], 'UDP')


class UniversalFrameworkTests(unittest.TestCase):
    def test_generic_adapter_detects_unlisted_steam_game_and_ignores_browsers(self):
        fw = gf.build_default_framework()
        ps = _fake_psutil(
            conns_by_pid={
                100: [_make_conn('8.8.8.8', 443, udp=False)],
                200: [_make_conn('1.2.3.4', 27015, udp=True)],
            },
            exe_by_pid={
                100: r'C:\Program Files\Google\Chrome\Application\chrome.exe',
                200: r'C:\Program Files (x86)\Steam\steamapps\common\MonsterHunterWilds\MonsterHunterWilds.exe',
            },
        )
        snap = ProcessSnapshot(
            [
                ProcessInfo(100, 'chrome.exe'),
                ProcessInfo(200, 'MonsterHunterWilds.exe'),
            ],
            psutil_mod=ps,
        )
        active, _ = fw.detect_active_match(snap)
        self.assertIsNotNone(active)
        self.assertEqual(active.game_name, 'MonsterHunterWilds')
        self.assertEqual(active.server_ip, '1.2.3.4')
        self.assertEqual(active.server_port, 27015)
        self.assertEqual(active.source, 'generic_heuristic')

    def test_catalog_adapter_detects_mmo_tcp_and_ignores_https_443(self):
        spec = GameSpec('lostark', 'Lost Ark', 'Smilegate', ('lostark.exe',), prefer_udp=False)
        fw = gf.GameDetectionFramework([CatalogGameAdapter(spec)])
        ps = _fake_psutil(
            conns_by_pid={
                300: [
                    _make_conn('104.16.55.40', 443, udp=False),
                    _make_conn('13.230.10.20', 6040, udp=False),
                ]
            }
        )
        snap = ProcessSnapshot([ProcessInfo(300, 'LOSTARK.exe')], psutil_mod=ps)
        active, _ = fw.detect_active_match(snap)
        self.assertIsNotNone(active)
        self.assertEqual(active.game_name, 'Lost Ark')
        self.assertEqual(active.server_ip, '13.230.10.20')
        self.assertEqual(active.server_port, 6040)

    def test_custom_adapter_plugin_registration_and_priority(self):
        class CustomFutureGameAdapter(GameAdapter):
            game_id = 'future_fps'
            display_name = 'Future FPS'
            vendor = 'Future Studio'
            priority = 120
            process_names = frozenset({'futurefps.exe'})

            def detect(self, snapshot):
                procs = snapshot.find_by_names(self.process_names)
                if not procs:
                    return None
                return GameSession(
                    game_id=self.game_id, game_name=self.display_name, vendor=self.vendor,
                    process=procs[0].name, pid=procs[0].pid, phase=MatchPhase.IN_MATCH,
                    server_ip='52.192.1.10', server_port=7777, proto='UDP', source='custom_plugin',
                )

        fw = gf.build_default_framework()
        fw.register(CustomFutureGameAdapter())
        snap = ProcessSnapshot([ProcessInfo(999, 'FutureFPS.exe')], psutil_mod=_fake_psutil())
        active, _ = fw.detect_active_match(snap)
        self.assertIsNotNone(active)
        self.assertEqual(active.game_id, 'future_fps')
        self.assertEqual(active.source, 'custom_plugin')


if __name__ == '__main__':
    unittest.main()
