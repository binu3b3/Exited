"""NordVPN standard OpenVPN UDP server catalog and route-test recommendations."""

from __future__ import annotations

import gzip
import io
import ipaddress
import json
import re
import urllib.request
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

API_URL = "https://api.nordvpn.com/v2/servers?limit=30000"
DEFAULT_TIMEOUT = 15.0
MAX_COMPRESSED_BYTES = 16 * 1024 * 1024
MAX_DECOMPRESSED_BYTES = 64 * 1024 * 1024

_REQUIRED_GROUP = "legacy_standard"
_EXCLUDED_GROUPS = frozenset(
    {
        "legacy_dedicated_ip",
        "legacy_double_vpn",
        "legacy_onion_over_vpn",
        "legacy_obfuscated_servers",
    }
)
_REQUIRED_TECH = "openvpn_udp"

# Strict single-label NordVPN server hostname, lowercase ASCII only.
_HOSTNAME_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.nordvpn\.com\Z",
    re.ASCII,
)

_PREFERRED_JP_HOST = "jp1274.nordvpn.com"
_JP_GSL_PREFIXES = ("187.15.136.", "187.15.135.", "187.15.134.")
_PREFERRED_JP_GSL_HOSTS = ("jp1285.nordvpn.com", "jp1274.nordvpn.com", "jp1260.nordvpn.com")
_SEATTLE_PACKETHUB_PREFIXES = ("187.15.92.", "187.15.96.")
_VANCOUVER_PREFERRED_PREFIX = "187.15.153."
_SEATTLE_ALT_PREFIX = "187.15.89."

_FALLBACK_GAMING_CITIES = (
    "Tokyo",
    "Osaka",
    "Seattle",
    "Vancouver",
    "Seoul",
    "Singapore",
    "San Francisco",
    "Chicago",
    "Los Angeles",
    "Hong Kong",
    "Taipei",
    "Dallas",
    "Toronto",
    "New York",
)


@dataclass(frozen=True, slots=True)
class Server:
    host: str
    ip: str
    city: str
    load: int


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_hostname(value: object) -> str | None:
    if not isinstance(value, str) or not value.isascii():
        return None
    host = value.lower()
    if len(host) > 253 or not _HOSTNAME_RE.match(host):
        return None
    return host


def _validate_public_ipv4(value: object) -> str | None:
    if not isinstance(value, str) or not value.isascii():
        return None
    try:
        addr = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError:
        return None
    if str(addr) != value:
        return None
    if not addr.is_global or (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    ):
        return None
    return value


def _validate_city(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    city = value.strip()
    if not city or any(ord(ch) < 32 or ord(ch) == 127 for ch in city):
        return None
    return city


def _extract_ip(raw_server: Mapping[str, Any]) -> str | None:
    ip = _validate_public_ipv4(raw_server.get("station"))
    if ip is not None:
        return ip
    raw_ips = raw_server.get("ips")
    if isinstance(raw_ips, list):
        for entry in raw_ips:
            if not isinstance(entry, Mapping) or entry.get("type") != "entry":
                continue
            nested = entry.get("ip")
            if isinstance(nested, Mapping) and nested.get("version") == 4:
                ip = _validate_public_ipv4(nested.get("ip"))
                if ip is not None:
                    return ip
    return None


def _read_limited(stream: Any, max_bytes: int, label: str) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = stream.read(min(65536, max_bytes - total + 1))
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValueError(f"{label} exceeded maximum allowed size of {max_bytes} bytes")
        chunks.append(chunk)
    return b"".join(chunks)


def parse_servers(payload: Mapping[str, Any]) -> list[Server]:
    """Parse and validate online standard OpenVPN UDP servers from a NordVPN v2 payload."""
    if not isinstance(payload, Mapping):
        raise ValueError("NordVPN payload must be a JSON object")

    raw_servers = payload.get("servers")
    raw_groups = payload.get("groups")
    raw_locations = payload.get("locations")
    raw_techs = payload.get("technologies")
    if not all(isinstance(x, list) for x in (raw_servers, raw_groups, raw_locations, raw_techs)):
        raise ValueError("NordVPN payload is missing required list sections")

    group_ids: dict[str, int] = {}
    for g in raw_groups:
        if isinstance(g, Mapping) and isinstance(g.get("identifier"), str) and _is_int(g.get("id")):
            group_ids[g["identifier"]] = g["id"]

    tech_ids: dict[str, int] = {}
    for t in raw_techs:
        if isinstance(t, Mapping) and isinstance(t.get("identifier"), str) and _is_int(t.get("id")):
            tech_ids[t["identifier"]] = t["id"]

    standard_gid = group_ids.get(_REQUIRED_GROUP)
    ovpn_udp_tid = tech_ids.get(_REQUIRED_TECH)
    if standard_gid is None or ovpn_udp_tid is None:
        return []

    excluded_gids = {group_ids[name] for name in _EXCLUDED_GROUPS if name in group_ids}

    city_by_loc: dict[int, str] = {}
    for loc in raw_locations:
        if not isinstance(loc, Mapping) or not _is_int(loc.get("id")):
            continue
        country = loc.get("country")
        city_obj = country.get("city") if isinstance(country, Mapping) else None
        city = _validate_city(city_obj.get("name") if isinstance(city_obj, Mapping) else None)
        if city is not None:
            city_by_loc[loc["id"]] = city

    by_host: dict[str, Server] = {}
    for item in raw_servers:
        if not isinstance(item, Mapping) or item.get("status") != "online":
            continue

        raw_gids = item.get("group_ids")
        if not isinstance(raw_gids, list):
            continue
        s_groups = {gid for gid in raw_gids if _is_int(gid)}
        if standard_gid not in s_groups or (excluded_gids and not s_groups.isdisjoint(excluded_gids)):
            continue

        s_techs = item.get("technologies")
        if not isinstance(s_techs, list) or not any(
            isinstance(t, Mapping)
            and _is_int(t.get("id"))
            and t.get("id") == ovpn_udp_tid
            and t.get("status") == "online"
            for t in s_techs
        ):
            continue

        host = _validate_hostname(item.get("hostname"))
        ip = _extract_ip(item)
        load = item.get("load")
        if host is None or ip is None or not _is_int(load) or load < 0:
            continue

        loc_ids = item.get("location_ids")
        city = None
        if isinstance(loc_ids, list):
            for lid in loc_ids:
                if _is_int(lid) and lid in city_by_loc:
                    city = city_by_loc[lid]
                    break
        if city is None:
            continue

        server = Server(host=host, ip=ip, city=city, load=load)
        prev = by_host.get(host)
        if prev is None or (server.load, server.ip, server.city) < (prev.load, prev.ip, prev.city):
            by_host[host] = server

    return sorted(by_host.values(), key=lambda s: s.host)


def fetch_servers(
    *,
    timeout: float = DEFAULT_TIMEOUT,
    max_compressed_bytes: int = MAX_COMPRESSED_BYTES,
    max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
) -> list[Server]:
    """Fetch online standard OpenVPN UDP servers from NordVPN's v2 API."""
    req = urllib.request.Request(
        API_URL,
        headers={
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "User-Agent": "nordvpn-route-tester/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        content_length = resp.headers.get("Content-Length")
        if content_length is not None:
            try:
                declared_len = int(content_length)
            except ValueError:
                declared_len = None
            if declared_len is not None and declared_len > max_compressed_bytes:
                raise ValueError(
                    f"Response Content-Length exceeded maximum allowed size of {max_compressed_bytes} bytes"
                )
        raw = _read_limited(resp, max_compressed_bytes, "Compressed response")
        encoding = (resp.headers.get("Content-Encoding") or "").lower()
        encodings = [part.strip() for part in encoding.split(",") if part.strip()]

    if "gzip" in encodings:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
            body = _read_limited(gz, max_decompressed_bytes, "Decompressed payload")
    else:
        if len(raw) > max_decompressed_bytes:
            raise ValueError(
                f"Response payload exceeded maximum allowed size of {max_decompressed_bytes} bytes"
            )
        body = raw

    payload = json.loads(body.decode("utf-8"))
    return parse_servers(payload)


def _prefix24(ip: str) -> str:
    parts = ip.split(".")
    return ".".join(parts[:3]) if len(parts) == 4 else ip


_SlotSpec = tuple[Callable[[Server], bool], Callable[[Server], bool] | None]

_DEFAULT_SLOTS: tuple[_SlotSpec, ...] = (
    (
        lambda s: s.host.lower() == _PREFERRED_JP_HOST,
        lambda s: s.city.casefold() == "tokyo",
    ),
    (
        lambda s: s.city.casefold() == "seattle" and s.ip.startswith(_SEATTLE_PACKETHUB_PREFIXES),
        lambda s: s.city.casefold() == "seattle",
    ),
    (
        lambda s: s.city.casefold() == "vancouver" and s.ip.startswith(_VANCOUVER_PREFERRED_PREFIX),
        lambda s: s.city.casefold() == "vancouver",
    ),
    (lambda s: s.city.casefold() == "seoul", None),
    (lambda s: s.city.casefold() == "singapore", None),
    (lambda s: s.city.casefold() == "san francisco", None),
    (lambda s: s.city.casefold() == "chicago", None),
    (
        lambda s: s.city.casefold() == "seattle" and s.ip.startswith(_SEATTLE_ALT_PREFIX),
        None,
    ),
)


def recommend(servers: list[Server], limit: int = 8) -> list[Server]:
    """Return deterministic, balanced default servers for Vancouver gaming to Asia and NA."""
    if limit <= 0 or not servers:
        return []

    by_host: dict[str, Server] = {}
    for server in servers:
        key = server.host.lower()
        prev = by_host.get(key)
        if prev is None or (server.load, server.ip, server.city) < (prev.load, prev.ip, prev.city):
            by_host[key] = server

    pool = sorted(by_host.values(), key=lambda s: (s.load, s.host.lower(), s.ip))

    slots: list[Server | None] = [None] * len(_DEFAULT_SLOTS)
    used_hosts: set[str] = set()

    # Pass 1: assign exact primary targets first so fallbacks cannot steal reserved subnets.
    for idx, (primary, _) in enumerate(_DEFAULT_SLOTS):
        for server in pool:
            h = server.host.lower()
            if h not in used_hosts and primary(server):
                slots[idx] = server
                used_hosts.add(h)
                break

    # Pass 2: fill missed primary slots that have a city-level fallback.
    used_prefixes = {_prefix24(s.ip) for s in slots if s is not None}
    for idx, (_, fallback) in enumerate(_DEFAULT_SLOTS):
        if slots[idx] is not None or fallback is None:
            continue
        candidates = [s for s in pool if s.host.lower() not in used_hosts and fallback(s)]
        if candidates:
            candidates.sort(key=lambda s: (_prefix24(s.ip) in used_prefixes, s.load, s.host.lower()))
            pick = candidates[0]
            slots[idx] = pick
            used_hosts.add(pick.host.lower())
            used_prefixes.add(_prefix24(pick.ip))

    chosen = [s for s in slots if s is not None]
    if len(chosen) >= limit:
        return chosen[:limit]

    city_counts = Counter(s.city.casefold() for s in chosen)
    prefix_counts = Counter(_prefix24(s.ip) for s in chosen)

    # Pass 3a: backfill missing slots with unseen backup Asia/NA gaming hubs.
    for city in _FALLBACK_GAMING_CITIES:
        if len(chosen) >= limit:
            break
        ck = city.casefold()
        if city_counts[ck] > 0:
            continue
        for server in pool:
            h = server.host.lower()
            if h not in used_hosts and server.city.casefold() == ck:
                chosen.append(server)
                used_hosts.add(h)
                city_counts[ck] += 1
                prefix_counts[_prefix24(server.ip)] += 1
                break

    # Pass 3b: fill any remaining slots favoring unseen cities, unseen /24s, and low load.
    while len(chosen) < limit:
        remaining = [s for s in pool if s.host.lower() not in used_hosts]
        if not remaining:
            break
        pick = min(
            remaining,
            key=lambda s: (
                city_counts[s.city.casefold()],
                prefix_counts[_prefix24(s.ip)],
                s.load,
                s.host.lower(),
            ),
        )
        chosen.append(pick)
        used_hosts.add(pick.host.lower())
        city_counts[pick.city.casefold()] += 1
        prefix_counts[_prefix24(pick.ip)] += 1

    return chosen


def _is_jp_gsl(server: Server) -> bool:
    return server.city.casefold() == "tokyo" and server.ip.startswith(_JP_GSL_PREFIXES)


def _region_slots(region: str) -> tuple[_SlotSpec, ...]:
    key = region.casefold().strip()
    jp_primary_1 = (
        lambda s: s.host.lower() == _PREFERRED_JP_GSL_HOSTS[0],
        _is_jp_gsl,
    )
    jp_primary_2 = (
        lambda s: s.host.lower() == _PREFERRED_JP_GSL_HOSTS[1],
        _is_jp_gsl,
    )
    jp_primary_3 = (
        lambda s: s.host.lower() == _PREFERRED_JP_GSL_HOSTS[2],
        lambda s: s.city.casefold() == "tokyo",
    )
    seattle_ph = (
        lambda s: s.city.casefold() == "seattle" and s.ip.startswith(_SEATTLE_PACKETHUB_PREFIXES),
        lambda s: s.city.casefold() == "seattle",
    )
    seattle_alt = (
        lambda s: s.city.casefold() == "seattle" and s.ip.startswith(_SEATTLE_ALT_PREFIX),
        lambda s: s.city.casefold() == "seattle",
    )
    vancouver_pref = (
        lambda s: s.city.casefold() == "vancouver" and s.ip.startswith(_VANCOUVER_PREFERRED_PREFIX),
        lambda s: s.city.casefold() == "vancouver",
    )

    if key == "tokyo":
        return (
            jp_primary_1,
            jp_primary_2,
            jp_primary_3,
            seattle_ph,
            (lambda s: s.city.casefold() == "tokyo" and not _is_jp_gsl(s), lambda s: s.city.casefold() == "tokyo"),
        )
    if key == "osaka":
        return (
            (lambda s: s.city.casefold() == "osaka", _is_jp_gsl),
            jp_primary_1,
            jp_primary_2,
            seattle_ph,
            jp_primary_3,
        )
    if key == "seoul":
        return (
            (lambda s: s.city.casefold() == "seoul", None),
            jp_primary_1,
            seattle_ph,
            jp_primary_2,
            (lambda s: s.city.casefold() == "seoul", None),
        )
    if key == "singapore":
        return (
            (lambda s: s.city.casefold() == "singapore", None),
            jp_primary_1,
            (lambda s: s.city.casefold() == "hong kong", None),
            seattle_ph,
            (lambda s: s.city.casefold() == "singapore", None),
        )
    if key == "hong kong":
        return (
            (lambda s: s.city.casefold() == "hong kong", None),
            jp_primary_1,
            (lambda s: s.city.casefold() == "singapore", None),
            seattle_ph,
            (lambda s: s.city.casefold() == "taipei", None),
        )
    if key == "oregon":
        return (
            seattle_ph,
            vancouver_pref,
            (lambda s: s.city.casefold() == "san francisco", None),
            seattle_alt,
            (lambda s: s.city.casefold() == "los angeles", None),
        )
    if key in ("n. california", "california"):
        return (
            (lambda s: s.city.casefold() == "san francisco", None),
            (lambda s: s.city.casefold() == "los angeles", None),
            seattle_ph,
            vancouver_pref,
            (lambda s: s.city.casefold() == "san francisco", None),
        )
    if key == "los angeles":
        return (
            (lambda s: s.city.casefold() == "los angeles", None),
            (lambda s: s.city.casefold() == "san francisco", None),
            seattle_ph,
            vancouver_pref,
            (lambda s: s.city.casefold() == "los angeles", None),
        )
    if key in ("chicago", "lol na"):
        return (
            (lambda s: s.city.casefold() == "chicago", None),
            seattle_ph,
            vancouver_pref,
            (lambda s: s.city.casefold() == "dallas", None),
            (lambda s: s.city.casefold() == "toronto", None),
        )
    return _DEFAULT_SLOTS


def candidates_for_region(
    servers: list[Server],
    region: str,
    custom_hosts: list[str] | None = None,
    limit: int = 4,
) -> list[Server]:
    """Select tailored, diverse VPN route candidates for a specific target game region."""
    if limit <= 0 or not servers:
        return []

    by_host: dict[str, Server] = {}
    for server in servers:
        key = server.host.lower()
        prev = by_host.get(key)
        if prev is None or (server.load, server.ip, server.city) < (prev.load, prev.ip, prev.city):
            by_host[key] = server

    chosen: list[Server] = []
    used_hosts: set[str] = set()

    if custom_hosts:
        for h in custom_hosts:
            s = by_host.get(h.lower())
            if s is not None and s.host.lower() not in used_hosts:
                chosen.append(s)
                used_hosts.add(s.host.lower())
                if len(chosen) >= limit:
                    return chosen

    pool = sorted(by_host.values(), key=lambda s: (s.load, s.host.lower(), s.ip))
    slots = _region_slots(region)
    used_prefixes = {_prefix24(s.ip) for s in chosen}

    for primary, fallback in slots:
        if len(chosen) >= limit:
            break
        pick = None
        for server in pool:
            h = server.host.lower()
            if h not in used_hosts and primary(server):
                pick = server
                break
        if pick is None and fallback is not None:
            candidates = [s for s in pool if s.host.lower() not in used_hosts and fallback(s)]
            if candidates:
                candidates.sort(key=lambda s: (_prefix24(s.ip) in used_prefixes, s.load, s.host.lower()))
                pick = candidates[0]
        if pick is not None:
            chosen.append(pick)
            used_hosts.add(pick.host.lower())
            used_prefixes.add(_prefix24(pick.ip))

    if len(chosen) < limit:
        for extra in recommend(pool, limit=limit + len(chosen)):
            if len(chosen) >= limit:
                break
            if extra.host.lower() not in used_hosts:
                chosen.append(extra)
                used_hosts.add(extra.host.lower())

    return chosen[:limit]
