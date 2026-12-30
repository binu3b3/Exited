"""Unit tests for catalog.py."""

from __future__ import annotations

import dataclasses
import gzip
import io
import json
import random
import unittest
from unittest import mock

import catalog
from catalog import Server, fetch_servers, parse_servers, recommend


def _make_payload(servers: list[dict]) -> dict:
    return {
        "groups": [
            {"id": 11, "identifier": "legacy_standard"},
            {"id": 15, "identifier": "legacy_p2p"},
            {"id": 9, "identifier": "legacy_dedicated_ip"},
            {"id": 1, "identifier": "legacy_double_vpn"},
            {"id": 3, "identifier": "legacy_onion_over_vpn"},
            {"id": 17, "identifier": "legacy_obfuscated_servers"},
            {"id": 21, "identifier": "the_americas"},
            {"id": 23, "identifier": "asia_pacific"},
        ],
        "technologies": [
            {"id": 3, "identifier": "openvpn_udp"},
            {"id": 5, "identifier": "openvpn_tcp"},
            {"id": 35, "identifier": "wireguard_udp"},
        ],
        "locations": [
            {"id": 1, "country": {"city": {"name": "Tokyo"}}},
            {"id": 2, "country": {"city": {"name": "Seattle"}}},
            {"id": 3, "country": {"city": {"name": "Vancouver"}}},
            {"id": 4, "country": {"city": {"name": "Seoul"}}},
            {"id": 5, "country": {"city": {"name": "Singapore"}}},
            {"id": 6, "country": {"city": {"name": "San Francisco"}}},
            {"id": 7, "country": {"city": {"name": "Chicago"}}},
        ],
        "servers": servers,
    }


def _raw_server(
    *,
    hostname: str = "jp1274.nordvpn.com",
    station: str = "187.15.136.26",
    load: int = 20,
    status: str = "online",
    group_ids: list[int] | None = None,
    tech_status: str | None = "online",
    location_ids: list[int] | None = None,
    ips: list[dict] | None = None,
) -> dict:
    techs = [{"id": 35, "status": "online"}]
    if tech_status is not None:
        techs.append({"id": 3, "status": tech_status})
    record: dict = {
        "hostname": hostname,
        "station": station,
        "load": load,
        "status": status,
        "group_ids": [11, 15, 23] if group_ids is None else group_ids,
        "technologies": techs,
        "location_ids": [1] if location_ids is None else location_ids,
    }
    if ips is not None:
        record["ips"] = ips
    return record


class _FakeHTTPResponse:
    def __init__(self, data: bytes, headers: dict[str, str] | None = None) -> None:
        self._buf = io.BytesIO(data)
        self.headers = headers or {}

    def read(self, amt: int = -1) -> bytes:
        return self._buf.read(amt)

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._buf.close()


class ServerModelTests(unittest.TestCase):
    def test_server_is_frozen_dataclass(self) -> None:
        srv = Server(host="jp1274.nordvpn.com", ip="187.15.136.26", city="Tokyo", load=22)
        self.assertEqual((srv.host, srv.ip, srv.city, srv.load), ("jp1274.nordvpn.com", "187.15.136.26", "Tokyo", 22))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            srv.load = 10  # type: ignore[misc]


class ParseServersTests(unittest.TestCase):
    def test_filters_standard_online_openvpn_udp_and_normalizes_host(self) -> None:
        payload = _make_payload(
            [
                _raw_server(hostname="JP1274.NORDVPN.COM", station="187.15.136.26", load=22, location_ids=[1]),
                _raw_server(hostname="us13585.nordvpn.com", station="187.15.96.84", load=17, group_ids=[11, 21], location_ids=[2]),
                # Offline server
                _raw_server(hostname="jp100.nordvpn.com", station="187.15.136.10", status="offline"),
                # Offline openvpn_udp
                _raw_server(hostname="jp101.nordvpn.com", station="187.15.136.11", tech_status="offline"),
                # Missing openvpn_udp
                _raw_server(hostname="jp102.nordvpn.com", station="187.15.136.12", tech_status=None),
                # Dedicated-only
                _raw_server(hostname="us900.nordvpn.com", station="45.133.172.10", group_ids=[9, 21], location_ids=[2]),
                # Dedicated combined with legacy_standard (still excluded)
                _raw_server(hostname="us901.nordvpn.com", station="45.133.172.11", group_ids=[11, 9], location_ids=[2]),
                # Double VPN / Onion / Obfuscated
                _raw_server(hostname="us902.nordvpn.com", station="45.133.172.12", group_ids=[1, 21], location_ids=[2]),
                _raw_server(hostname="us903.nordvpn.com", station="45.133.172.13", group_ids=[3, 21], location_ids=[2]),
                _raw_server(hostname="us904.nordvpn.com", station="45.133.172.14", group_ids=[11, 17], location_ids=[2]),
                # Missing city / bool load / negative load
                _raw_server(hostname="jp103.nordvpn.com", station="187.15.136.13", location_ids=[999]),
                _raw_server(hostname="jp104.nordvpn.com", station="187.15.136.14", load=True),  # type: ignore[arg-type]
                _raw_server(hostname="jp105.nordvpn.com", station="187.15.136.15", load=-1),
            ]
        )

        result = parse_servers(payload)
        self.assertEqual(
            result,
            [
                Server(host="jp1274.nordvpn.com", ip="187.15.136.26", city="Tokyo", load=22),
                Server(host="us13585.nordvpn.com", ip="187.15.96.84", city="Seattle", load=17),
            ],
        )

    def test_strict_hostname_validation(self) -> None:
        bad_hosts = [
            "",
            "jp1274",
            "jp1274.example.com",
            "jp1274.nordvpn.com.evil.com",
            "uk765.proxy.nordvpn.com",
            "-jp1.nordvpn.com",
            "jp1-.nordvpn.com",
            "jp_1.nordvpn.com",
            "jp1.nordvpn.com.",
            "jp1.nordvpn.com\n",
            " jp1.nordvpn.com",
            "jp1.nordvpn.com;id",
            "jp１.nordvpn.com",
            f"{'a' * 64}.nordvpn.com",
        ]
        records = [_raw_server(hostname=h, station="187.15.136.26") for h in bad_hosts]
        records.append(_raw_server(hostname="us-ca12.nordvpn.com", station="187.15.136.27"))
        result = parse_servers(_make_payload(records))
        self.assertEqual([s.host for s in result], ["us-ca12.nordvpn.com"])

    def test_strict_public_ipv4_validation(self) -> None:
        bad_ips = [
            "",
            "10.0.0.1",
            "172.16.0.1",
            "192.168.1.1",
            "127.0.0.1",
            "169.254.1.1",
            "100.64.0.1",
            "224.0.0.1",
            "240.0.0.1",
            "0.0.0.0",
            "255.255.255.255",
            "192.0.2.1",
            "198.51.100.1",
            "203.0.113.1",
            "2001:db8::1",
            "999.1.1.1",
            " 187.15.136.26 ",
        ]
        records = [
            _raw_server(hostname=f"jp{i}.nordvpn.com", station=ip)
            for i, ip in enumerate(bad_ips, start=1)
        ]
        records.append(
            _raw_server(
                hostname="jp999.nordvpn.com",
                station="",
                ips=[{"type": "entry", "ip": {"ip": "187.15.136.29", "version": 4}}],
            )
        )
        result = parse_servers(_make_payload(records))
        self.assertEqual(
            result,
            [Server(host="jp999.nordvpn.com", ip="187.15.136.29", city="Tokyo", load=20)],
        )

    def test_invalid_payload_structure_raises(self) -> None:
        with self.assertRaises(ValueError):
            parse_servers([])  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            parse_servers({"servers": []})


class FetchServersTests(unittest.TestCase):
    def test_fetches_gzip_with_timeout_and_expected_url(self) -> None:
        payload = _make_payload([_raw_server()])
        compressed = gzip.compress(json.dumps(payload).encode("utf-8"))
        fake_resp = _FakeHTTPResponse(
            compressed,
            headers={"Content-Encoding": "gzip", "Content-Length": str(len(compressed))},
        )
        with mock.patch("catalog.urllib.request.urlopen", return_value=fake_resp) as mocked:
            servers = fetch_servers(timeout=7.5)

        self.assertEqual(len(servers), 1)
        self.assertEqual(servers[0].host, "jp1274.nordvpn.com")
        req, = mocked.call_args.args
        self.assertEqual(req.full_url, catalog.API_URL)
        self.assertEqual(req.get_header("Accept-encoding"), "gzip")
        self.assertEqual(mocked.call_args.kwargs["timeout"], 7.5)

    def test_fetches_uncompressed_json(self) -> None:
        raw = json.dumps(_make_payload([_raw_server()])).encode("utf-8")
        fake_resp = _FakeHTTPResponse(raw, headers={"Content-Type": "application/json"})
        with mock.patch("catalog.urllib.request.urlopen", return_value=fake_resp):
            servers = fetch_servers()
        self.assertEqual(len(servers), 1)

    def test_rejects_oversized_compressed_and_gzip_bomb(self) -> None:
        raw = b"x" * 2048
        # Declared Content-Length exceeds limit
        resp_header = _FakeHTTPResponse(raw, headers={"Content-Length": "4096"})
        with mock.patch("catalog.urllib.request.urlopen", return_value=resp_header):
            with self.assertRaises(ValueError):
                fetch_servers(max_compressed_bytes=1024)

        # Stream exceeds limit without Content-Length
        resp_stream = _FakeHTTPResponse(raw, headers={})
        with mock.patch("catalog.urllib.request.urlopen", return_value=resp_stream):
            with self.assertRaises(ValueError):
                fetch_servers(max_compressed_bytes=1024)

        # Gzip bomb: small compressed size, large decompressed size
        bomb = gzip.compress(b" " * 50000)
        self.assertLess(len(bomb), 1024)
        resp_bomb = _FakeHTTPResponse(bomb, headers={"Content-Encoding": "gzip"})
        with mock.patch("catalog.urllib.request.urlopen", return_value=resp_bomb):
            with self.assertRaises(ValueError):
                fetch_servers(max_compressed_bytes=4096, max_decompressed_bytes=8192)


class RecommendTests(unittest.TestCase):
    def _fixture(self) -> list[Server]:
        return [
            # Tokyo (jp1274 intentionally higher load than jp1000 to prove explicit preference)
            Server("jp1000.nordvpn.com", "185.156.46.10", "Tokyo", 8),
            Server("jp1274.nordvpn.com", "187.15.136.26", "Tokyo", 22),
            # Seattle PacketHub 92 & 96, Seattle 89, and Seattle other
            Server("us13500.nordvpn.com", "187.15.92.10", "Seattle", 21),
            Server("us13585.nordvpn.com", "187.15.96.84", "Seattle", 17),
            Server("us12964.nordvpn.com", "187.15.89.38", "Seattle", 20),
            Server("us12973.nordvpn.com", "187.15.89.3", "Seattle", 25),
            Server("us11000.nordvpn.com", "45.133.172.5", "Seattle", 5),
            # Vancouver 187.15.153 and other Vancouver
            Server("ca2227.nordvpn.com", "187.15.153.108", "Vancouver", 13),
            Server("ca2232.nordvpn.com", "187.15.153.118", "Vancouver", 16),
            Server("ca1000.nordvpn.com", "89.187.162.10", "Vancouver", 4),
            # Seoul
            Server("kr101.nordvpn.com", "194.35.233.10", "Seoul", 28),
            Server("kr102.nordvpn.com", "194.35.233.11", "Seoul", 14),
            # Singapore
            Server("sg501.nordvpn.com", "89.187.165.10", "Singapore", 19),
            Server("sg502.nordvpn.com", "89.187.165.11", "Singapore", 31),
            # San Francisco
            Server("us8001.nordvpn.com", "45.133.173.10", "San Francisco", 15),
            Server("us8002.nordvpn.com", "45.133.173.11", "San Francisco", 15),
            # Chicago
            Server("us7001.nordvpn.com", "45.133.174.10", "Chicago", 11),
            # Extra backup hubs
            Server("jp2001.nordvpn.com", "185.156.47.10", "Osaka", 12),
            Server("us9001.nordvpn.com", "45.133.175.10", "Los Angeles", 9),
            Server("hk101.nordvpn.com", "185.156.48.10", "Hong Kong", 18),
        ]

    def test_default_eight_balanced_candidates_and_determinism(self) -> None:
        servers = self._fixture()
        original = list(servers)
        picked = recommend(servers)

        self.assertEqual(servers, original)
        self.assertEqual(
            [s.host for s in picked],
            [
                "jp1274.nordvpn.com",   # jp1274 (GSL Tokyo)
                "us13585.nordvpn.com",  # Seattle PacketHub 187.15.92/96 (lowest load)
                "ca2227.nordvpn.com",   # Vancouver 187.15.153 (lowest load)
                "kr102.nordvpn.com",    # Seoul (lowest load)
                "sg501.nordvpn.com",    # Singapore (lowest load)
                "us8001.nordvpn.com",   # San Francisco (tie-break by host)
                "us7001.nordvpn.com",   # Chicago
                "us12964.nordvpn.com",  # Seattle 187.15.89 (lowest load)
            ],
        )

        # Deterministic across permutations
        rng = random.Random(42)
        for _ in range(10):
            shuffled = list(servers)
            rng.shuffle(shuffled)
            self.assertEqual(recommend(shuffled), picked)

    def test_missing_jp1274_falls_back_to_tokyo_without_synthesizing(self) -> None:
        servers = [s for s in self._fixture() if s.host != "jp1274.nordvpn.com"]
        picked = recommend(servers)
        self.assertEqual(len(picked), 8)
        self.assertNotIn("jp1274.nordvpn.com", [s.host for s in picked])
        self.assertEqual(picked[0].host, "jp1000.nordvpn.com")
        self.assertTrue(set(picked).issubset(set(servers)))

    def test_missing_seattle_packethub_preserves_seattle_89(self) -> None:
        servers = [
            s for s in self._fixture()
            if not s.ip.startswith(("187.15.92.", "187.15.96."))
        ]
        picked = recommend(servers)
        hosts = [s.host for s in picked]
        self.assertEqual(len(picked), 8)
        self.assertIn("us11000.nordvpn.com", hosts)  # fallback Seattle
        self.assertIn("us12964.nordvpn.com", hosts)  # Seattle 187.15.89 preserved

    def test_missing_cities_backfills_with_diversity_and_low_load(self) -> None:
        servers = [
            s for s in self._fixture()
            if s.city not in {"Seoul", "Singapore"}
        ]
        picked = recommend(servers, limit=8)
        self.assertEqual(len(picked), 8)
        self.assertEqual(len({s.host for s in picked}), 8)
        self.assertTrue(set(picked).issubset(set(servers)))
        picked_cities = {s.city for s in picked}
        self.assertIn("Osaka", picked_cities)
        self.assertIn("Los Angeles", picked_cities)

    def test_non_target_cities_only_favors_city_diversity_and_low_load(self) -> None:
        servers = [
            Server("fr1.nordvpn.com", "185.156.50.1", "Paris", 5),
            Server("fr2.nordvpn.com", "185.156.50.2", "Paris", 6),
            Server("de1.nordvpn.com", "185.156.51.1", "Frankfurt", 12),
            Server("uk1.nordvpn.com", "185.156.52.1", "London", 9),
        ]
        picked = recommend(servers, limit=3)
        self.assertEqual([s.host for s in picked], ["fr1.nordvpn.com", "uk1.nordvpn.com", "de1.nordvpn.com"])

    def test_edge_limits_and_empty_inputs(self) -> None:
        servers = self._fixture()
        self.assertEqual(recommend([]), [])
        self.assertEqual(recommend(servers, limit=0), [])
        self.assertEqual(recommend(servers, limit=-5), [])
        self.assertEqual(len(recommend(servers, limit=3)), 3)
        self.assertEqual(len(recommend(servers, limit=50)), len(servers))


if __name__ == "__main__":
    unittest.main()
