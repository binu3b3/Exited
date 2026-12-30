"""UI-agnostic RoutePilot 2.0 application controller and state machine."""
from __future__ import annotations

import copy
import ctypes
import gc
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import time
from typing import Any, Callable
import webbrowser

import autodetect
import catalog
from catalog import Server
import engine
from engine import DIRECT, RIOT, Engine
import monitor
import probes
import riot_ping
import scanner
import tunnel
import updater
import vault

APP_VERSION = updater.APP_VERSION

NORD_MANUAL_URL = 'https://my.nordaccount.com/dashboard/nordvpn/manual-configuration/'
SETTINGS_PATH = Path(os.environ.get('LOCALAPPDATA') or Path.home() / '.config') / 'RoutePilot' / 'routes.json'
FLEET_CACHE_TTL_SEC = 180.0
MAX_ICON_DATA_LEN = 96_000

REGIONS: tuple[dict[str, Any], ...] = (
    {'id': 'Tokyo', 'name': 'Tokyo', 'name_ko': '도쿄', 'cc': 'jp', 'icon_type': 'flag', 'icon_value': 'jp', 'address': probes.TARGETS['Tokyo'], 'probe_type': 'udp_gamelift', 'routing_mode': 'full', 'city_hint': 'Tokyo', 'code': 'NRT', 'subtitle': 'AWS / Valorant / Riot', 'primary': True, 'is_template': True},
    {'id': 'Seoul', 'name': 'Seoul', 'name_ko': '서울', 'cc': 'kr', 'icon_type': 'flag', 'icon_value': 'kr', 'address': probes.TARGETS['Seoul'], 'probe_type': 'udp_gamelift', 'routing_mode': 'full', 'city_hint': 'Seoul', 'code': 'ICN', 'subtitle': 'KR / LoL / AWS', 'primary': True, 'is_template': True},
    {'id': 'Singapore', 'name': 'Singapore', 'name_ko': '싱가포르', 'cc': 'sg', 'icon_type': 'flag', 'icon_value': 'sg', 'address': probes.TARGETS['Singapore'], 'probe_type': 'udp_gamelift', 'routing_mode': 'full', 'city_hint': 'Singapore', 'code': 'SIN', 'subtitle': 'SEA / LoL / AWS', 'primary': True, 'is_template': True},
    {'id': 'Osaka', 'name': 'Osaka', 'name_ko': '오사카', 'cc': 'jp', 'icon_type': 'flag', 'icon_value': 'jp', 'address': probes.TARGETS['Osaka'], 'probe_type': 'udp_gamelift', 'routing_mode': 'full', 'city_hint': 'Osaka', 'code': 'KIX', 'subtitle': 'Japan West', 'primary': True, 'is_template': True},
    {'id': 'Hong Kong', 'name': 'Hong Kong', 'name_ko': '홍콩', 'cc': 'hk', 'icon_type': 'flag', 'icon_value': 'hk', 'address': probes.TARGETS['Hong Kong'], 'probe_type': 'udp_gamelift', 'routing_mode': 'full', 'city_hint': 'Hong Kong', 'code': 'HKG', 'subtitle': 'East Asia', 'primary': True, 'is_template': True},
    {'id': 'Sydney', 'name': 'Sydney', 'name_ko': '시드니', 'cc': 'au', 'icon_type': 'flag', 'icon_value': 'au', 'address': probes.TARGETS['Sydney'], 'probe_type': 'udp_gamelift', 'routing_mode': 'full', 'city_hint': 'Sydney', 'code': 'SYD', 'subtitle': 'Oceania', 'primary': True, 'is_template': True},
    {'id': 'Oregon', 'name': 'Oregon', 'name_ko': '오리건', 'cc': 'us', 'icon_type': 'flag', 'icon_value': 'us', 'address': probes.TARGETS['Oregon'], 'probe_type': 'udp_gamelift', 'routing_mode': 'full', 'city_hint': 'Oregon', 'code': 'PDX', 'subtitle': 'US West / Valorant', 'primary': True, 'is_template': True},
    {'id': 'N. California', 'name': 'N. California', 'name_ko': '북캘리포니아', 'cc': 'us', 'icon_type': 'flag', 'icon_value': 'us', 'address': probes.TARGETS['N. California'], 'probe_type': 'udp_gamelift', 'routing_mode': 'full', 'city_hint': 'N. California', 'code': 'SJC', 'subtitle': 'US West', 'primary': True, 'is_template': True},
    {'id': 'Los Angeles', 'name': 'Los Angeles', 'name_ko': '로스앤젤레스', 'cc': 'us', 'icon_type': 'flag', 'icon_value': 'us', 'address': probes.TARGETS['Los Angeles'], 'probe_type': 'udp_gamelift', 'routing_mode': 'full', 'city_hint': 'Los Angeles', 'code': 'LAX', 'subtitle': 'US West South', 'primary': True, 'is_template': True},
    {'id': 'Chicago', 'name': 'Chicago', 'name_ko': '시카고', 'cc': 'us', 'icon_type': 'flag', 'icon_value': 'us', 'address': probes.TARGETS['Chicago'], 'probe_type': 'udp_gamelift', 'routing_mode': 'full', 'city_hint': 'Chicago', 'code': 'ORD', 'subtitle': 'LoL NA / US Central', 'primary': True, 'is_template': True},
    {'id': 'Frankfurt', 'name': 'Frankfurt', 'name_ko': '프랑크푸르트', 'cc': 'de', 'icon_type': 'flag', 'icon_value': 'de', 'address': probes.TARGETS['Frankfurt'], 'probe_type': 'udp_gamelift', 'routing_mode': 'full', 'city_hint': 'Frankfurt', 'code': 'FRA', 'subtitle': 'EU Central', 'primary': True, 'is_template': True},
    {'id': 'London', 'name': 'London', 'name_ko': '런던', 'cc': 'gb', 'icon_type': 'flag', 'icon_value': 'gb', 'address': probes.TARGETS['London'], 'probe_type': 'udp_gamelift', 'routing_mode': 'full', 'city_hint': 'London', 'code': 'LHR', 'subtitle': 'EU West', 'primary': True, 'is_template': True},
)
REGION_IDS = {r['id'] for r in REGIONS} | {RIOT}
_TEMPLATE_BY_ID = {r['id']: r for r in REGIONS}

VALID_PROBE_TYPES = frozenset({'udp_gamelift', 'icmp', 'tcp'})
VALID_ROUTING_MODES = frozenset({'full', 'split'})
VALID_ICON_TYPES = frozenset({'flag', 'emoji', 'image'})
VALID_FLAG_CODES = frozenset({
    'jp', 'kr', 'sg', 'hk', 'au', 'us', 'de', 'gb', 'tw', 'ca', 'nl', 'fr', 'br', 'eu',
})

# Supported scan modes (Verify 3-candidate real split-tunnel probing is always the default; Instant removed):
SCAN_MODE_CANDIDATES = {
    'verify': 3,
    'thorough': 5,
}


def default_regions() -> list[dict[str, Any]]:
    return [dict(r) for r in REGIONS]


def normalize_scan_mode(mode: str | None) -> str:
    if not mode:
        return 'verify'
    m = mode.strip().lower()
    return m if m in SCAN_MODE_CANDIDATES else 'verify'


def server_label(host: str) -> str:
    return 'Direct' if host == DIRECT else host.split('.')[0].upper()


def _infer_probe_type(address: str, raw_probe_type: str | None) -> str:
    pt = (raw_probe_type or '').strip().lower()
    if pt in VALID_PROBE_TYPES:
        return pt
    low = address.lower()
    if 'gamelift-ping' in low and low.endswith('.api.aws'):
        return 'udp_gamelift'
    if ':' in address:
        return 'tcp'
    return 'icmp'


def sanitize_region_dict(raw: dict[str, Any], *, existing_id: str | None = None) -> dict[str, Any]:
    """Validate and normalize a template or custom server entry."""
    if not isinstance(raw, dict):
        raise ValueError('Invalid server data.')

    name = str(raw.get('name') or '').strip()
    if not name:
        raise ValueError('Enter a server name.')
    if len(name) > 40:
        raise ValueError('Server name must be 40 characters or fewer.')

    address_raw = str(raw.get('address') or '').strip()
    host, port, _is_ip = autodetect.parse_target_address(address_raw)
    canonical_addr = f'{host}:{port}' if port is not None else host

    probe_type = _infer_probe_type(canonical_addr, raw.get('probe_type'))
    if probe_type == 'tcp' and port is None:
        canonical_addr = f'{host}:443'

    icon_type = str(raw.get('icon_type') or 'flag').strip().lower()
    if icon_type not in VALID_ICON_TYPES:
        icon_type = 'flag'

    icon_value = str(raw.get('icon_value') or '').strip()
    cc = str(raw.get('cc') or '').strip().lower()
    if icon_type == 'flag':
        code = (icon_value or cc or 'us').lower()
        if code not in VALID_FLAG_CODES:
            code = 'us'
        icon_value = code
        cc = code
    elif icon_type == 'emoji':
        icon_value = (icon_value or '🌐')[:8]
        cc = cc if cc in VALID_FLAG_CODES else 'us'
    elif icon_type == 'image':
        if not icon_value.startswith('data:image/') or len(icon_value) > MAX_ICON_DATA_LEN:
            raise ValueError('Invalid or oversized icon image (max ~64 KB).')
        cc = cc if cc in VALID_FLAG_CODES else 'us'

    rid = str(existing_id or raw.get('id') or '').strip()
    if not rid:
        rid = f'custom-{secrets.token_hex(4)}'

    tmpl = _TEMPLATE_BY_ID.get(rid)
    name_ko = str(raw.get('name_ko') or '').strip()
    if not name_ko:
        name_ko = tmpl['name_ko'] if (tmpl and name == tmpl['name']) else name

    city_hint = str(raw.get('city_hint') or '').strip()
    routing_mode = str(raw.get('routing_mode') or 'full').strip().lower()
    if routing_mode not in VALID_ROUTING_MODES:
        routing_mode = 'full'
    raw_apps = raw.get('split_apps')
    split_apps: list[str] = []
    if isinstance(raw_apps, list):
        seen_apps: set[str] = set()
        for item in raw_apps:
            if not isinstance(item, str):
                continue
            clean_app = autodetect.sanitize_process_name(item)
            if clean_app and clean_app.lower() not in seen_apps:
                split_apps.append(clean_app)
                seen_apps.add(clean_app.lower())
            if len(split_apps) >= 8:
                break
    subtitle = str(raw.get('subtitle') or '').strip()[:48]
    if not subtitle:
        subtitle = canonical_addr

    return {
        'id': rid,
        'name': name,
        'name_ko': name_ko,
        'cc': cc,
        'icon_type': icon_type,
        'icon_value': icon_value,
        'address': canonical_addr,
        'probe_type': probe_type,
        'routing_mode': routing_mode,
        'split_apps': split_apps,
        'city_hint': city_hint,
        'code': str(raw.get('code') or (tmpl['code'] if tmpl else 'IP'))[:6],
        'subtitle': subtitle,
        'primary': True,
        'is_template': bool(tmpl is not None and raw.get('is_template', True)),
    }


def read_settings(path: Path = SETTINGS_PATH) -> dict[str, Any]:
    defaults: dict[str, Any] = {
        'scan_mode': 'verify',
        'riot_ip': '',
        'custom_hosts': [],
        'regions': None,  # None => not yet customized, seed from default templates
        'locale': None,
    }
    try:
        data = json.loads(path.read_text('utf-8'))
        if not isinstance(data, dict):
            return defaults
        hosts = data.get('hosts', [])
        if not isinstance(hosts, list) or not all(isinstance(h, str) for h in hosts):
            hosts = []
        riot_raw = data.get('riot', '')
        riot_ip = riot_ping.validate(riot_raw) if isinstance(riot_raw, str) and riot_raw.strip() else ''
        mode = normalize_scan_mode(data.get('scan_mode', 'verify'))

        regions_loaded: list[dict[str, Any]] | None = None
        if 'regions' in data and isinstance(data['regions'], list):
            parsed: list[dict[str, Any]] = []
            seen_ids: set[str] = set()
            for item in data['regions']:
                try:
                    clean = sanitize_region_dict(item)
                except ValueError:
                    continue
                if clean['id'] not in seen_ids:
                    parsed.append(clean)
                    seen_ids.add(clean['id'])
            regions_loaded = parsed

        saved_locale = data.get('locale')
        if saved_locale not in ('en', 'ko'):
            saved_locale = None

        return {
            'scan_mode': mode,
            'riot_ip': riot_ip,
            'custom_hosts': list(dict.fromkeys(h.lower() for h in hosts)),
            'regions': regions_loaded,
            'locale': saved_locale,
        }
    except (OSError, ValueError, TypeError, KeyError):
        return defaults


def save_settings(settings: dict[str, Any], path: Path = SETTINGS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        'hosts': list(settings.get('custom_hosts', [])),
        'riot': str(settings.get('riot_ip', '')),
        'scan_mode': normalize_scan_mode(settings.get('scan_mode', 'verify')),
    }
    if settings.get('regions') is not None:
        payload['regions'] = list(settings['regions'])
    if settings.get('locale') in ('en', 'ko'):
        payload['locale'] = settings['locale']
    tmp = path.with_suffix('.new')
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding='utf-8')
    tmp.replace(path)


def _stats_dict(stats: probes.Stats) -> dict[str, Any]:
    return {
        'median_ms': round(stats.median, 1) if stats.median is not None else None,
        'p95_ms': round(stats.p95, 1) if stats.p95 is not None else None,
        'jitter_ms': round(stats.jitter, 1) if stats.jitter is not None else None,
        'loss_pct': round(stats.loss, 1),
        'samples': len(stats.samples),
        'sent': stats.sent,
    }


def _server_dict(srv: Server) -> dict[str, Any]:
    return {
        'host': srv.host,
        'label': server_label(srv.host),
        'city': srv.city,
        'ip': srv.ip,
        'load': srv.load,
    }


class RoutePilotController:
    """Thread-safe headless core for RoutePilot 2.2.

    All UI templates interact exclusively through this controller's methods
    and subscribe to emitted JSON-serializable events.
    """

    def __init__(
        self,
        emit: Callable[[dict[str, Any]], None] | None = None,
        *,
        settings_path: Path = SETTINGS_PATH,
        auto_refresh_catalog: bool = True,
        auto_warm_fleet: bool = True,
        auto_check_updates: bool | None = None,
    ):
        self._emit_fn = emit or (lambda _evt: None)
        self._settings_path = settings_path
        self._auto_warm_fleet = auto_warm_fleet
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._fleet_cancel = threading.Event()
        self._auto_stop = threading.Event()
        self._auto_wake = threading.Event()
        self._shadow_stop = threading.Event()
        self._shadow_thread: threading.Thread | None = None
        self._shadow_cooldown_sec = 15.0
        self._shadow_between_sec = 12.0
        self._shadow_min_gain_ms = 8.0
        self._refined_fleet_cache: dict[tuple[float, str], scanner.FleetScanSummary] = {}
        self._worker: threading.Thread | None = None
        self._auto_thread: threading.Thread | None = None
        self._catalog_thread: threading.Thread | None = None
        self._fleet_thread: threading.Thread | None = None
        self._update_thread: threading.Thread | None = None
        self._catalog_ready = threading.Event()
        self._monitor: monitor.TelemetryMonitor | None = None

        self.engine = Engine(self._on_engine_event)
        self.servers: dict[str, Server] = {}
        self.fleet: scanner.FleetScanSummary | None = None
        self.fleet_status = 'idle'
        self.settings = read_settings(settings_path)

        # OS language detection: Korean UI is only available/shown on Korean PCs; default is English.
        detected_locale, is_ko_os = autodetect.detect_os_locale()
        self.is_korean_os = is_ko_os
        if is_ko_os:
            self.locale = self.settings.get('locale') or detected_locale
        else:
            self.locale = 'en'

        # Editable server list: starts with default 12 templates until user modifies/removes them.
        saved_regions = self.settings.get('regions')
        self.regions: list[dict[str, Any]] = (
            [dict(r) for r in saved_regions] if saved_regions is not None else default_regions()
        )

        self.has_credentials = False
        self.credentials_corrupt = False
        self._check_credentials_unlocked()

        self.screen = 'select' if self.has_credentials else 'onboarding'
        self.busy = False
        self.catalog_status = 'loading' if auto_refresh_catalog else 'idle'
        self.catalog_error: str | None = None
        self.error: dict[str, Any] | None = None

        self.scan: dict[str, Any] | None = None
        self.connection: dict[str, Any] | None = None
        self.telemetry: dict[str, Any] | None = None
        self.better_route: dict[str, Any] | None = None
        self.shadow_status: str = 'idle'  # 'idle' | 'cooldown' | 'probing' | 'found' | 'done'
        self.shadow_target: str | None = None
        self.update_info: dict[str, Any] | None = None
        self.auto_mode: dict[str, Any] = self._idle_auto_state()

        self._scan_total_vpn = 0
        self._scan_completed_steps = 0

        if auto_refresh_catalog:
            self.refresh_catalog()
        if auto_check_updates if auto_check_updates is not None else auto_refresh_catalog:
            self.check_for_updates()

    def _idle_auto_state(self) -> dict[str, Any]:
        return {
            'enabled': False,
            'status': 'idle',  # 'idle' | 'watching' | 'locating' | 'scanning' | 'connecting' | 'connected'
            'game_detected': False,
            'target_app': None,
            'lobby_game': None,
            'match': None,
            'geo': None,
            'message': '',
        }

    def _msg(self, en: str, ko: str) -> str:
        return ko if self.locale == 'ko' else en

    # ------------------------------------------------------------------
    # Event Emission & State Snapshot
    # ------------------------------------------------------------------

    def set_emitter(self, emit: Callable[[dict[str, Any]], None]) -> None:
        self._emit_fn = emit

    def _emit(self, event: dict[str, Any]) -> None:
        try:
            self._emit_fn(event)
        except Exception:
            pass

    def _emit_state(self) -> None:
        self._emit({'type': 'state', 'state': self.get_state()})

    def _toast(self, level: str, message: str) -> None:
        self._emit({'type': 'toast', 'level': level, 'message': message})

    def _check_credentials_unlocked(self) -> None:
        try:
            login = vault.read()
            self.has_credentials = login is not None
            self.credentials_corrupt = False
        except ValueError:
            self.has_credentials = False
            self.credentials_corrupt = True
        except Exception:
            self.has_credentials = False
            self.credentials_corrupt = False

    def _fleet_snapshot_unlocked(self) -> dict[str, Any] | None:
        if self.fleet is None:
            return None
        return {
            'total_servers': self.fleet.total_servers,
            'total_subnets': self.fleet.total_subnets,
            'alive_subnets': self.fleet.alive_subnets,
            'elapsed_sec': self.fleet.elapsed_sec,
            'age_sec': round(max(0.0, time.time() - self.fleet.scanned_at), 1),
        }

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                'version': APP_VERSION,
                'locale': self.locale,
                'is_korean_os': self.is_korean_os,
                'screen': self.screen,
                'busy': self.busy,
                'elevated': tunnel.elevated(),
                'openvpn_installed': tunnel.executable() is not None,
                'has_credentials': self.has_credentials,
                'credentials_corrupt': self.credentials_corrupt,
                'catalog_status': self.catalog_status,
                'catalog_count': len(self.servers),
                'catalog_error': self.catalog_error,
                'fleet_status': self.fleet_status,
                'fleet': self._fleet_snapshot_unlocked(),
                'regions': [dict(r) for r in self.regions],
                'settings': {
                    'scan_mode': self.settings.get('scan_mode', 'verify'),
                    'riot_ip': self.settings.get('riot_ip', ''),
                    'custom_hosts': list(self.settings.get('custom_hosts', [])),
                },
                'scan': copy.deepcopy(self.scan) if self.scan else None,
                'connection': dict(self.connection) if self.connection else None,
                'telemetry': dict(self.telemetry) if self.telemetry else None,
                'better_route': dict(self.better_route) if self.better_route else None,
                'shadow_status': self.shadow_status,
                'shadow_target': self.shadow_target,
                'update': dict(self.update_info) if self.update_info else None,
                'auto_mode': copy.deepcopy(self.auto_mode),
                'error': dict(self.error) if self.error else None,
            }

    # ------------------------------------------------------------------
    # Locale & Editable Server List (Templates + Custom IPs)
    # ------------------------------------------------------------------

    def set_locale(self, lang: str) -> dict[str, Any]:
        target = 'ko' if (lang == 'ko' and self.is_korean_os) else 'en'
        with self._lock:
            self.locale = target
            self.settings['locale'] = target
            try:
                save_settings(self.settings, self._settings_path)
            except OSError:
                pass
        self._emit_state()
        return {'ok': True, 'locale': target}

    def save_region(self, region_data: dict[str, Any]) -> dict[str, Any]:
        """Add a new custom IP/server or update an existing server template."""
        try:
            existing_id = str(region_data.get('id') or '').strip() or None
            clean = sanitize_region_dict(region_data, existing_id=existing_id)
        except ValueError as exc:
            return {'ok': False, 'error': str(exc)}

        with self._lock:
            updated = False
            for idx, existing in enumerate(self.regions):
                if existing['id'] == clean['id']:
                    self.regions[idx] = clean
                    updated = True
                    break
            if not updated:
                self.regions.append(clean)
            self.settings['regions'] = [dict(r) for r in self.regions]
            try:
                save_settings(self.settings, self._settings_path)
            except OSError:
                return {'ok': False, 'error': self._msg('Failed to save server configuration.', '서버 설정을 저장할 수 없습니다.')}

        self._emit_state()
        self._toast(
            'success',
            self._msg(f"Saved '{clean['name']}'.", f"'{clean['name_ko']}' 서버가 저장되었습니다."),
        )
        return {'ok': True, 'region': clean}

    def delete_region(self, region_id: str) -> dict[str, Any]:
        """Remove a server (template or custom) and persist the configuration."""
        with self._lock:
            before = len(self.regions)
            self.regions = [r for r in self.regions if r['id'] != region_id]
            if len(self.regions) == before:
                return {'ok': False, 'error': self._msg('Server not found.', '서버를 찾을 수 없습니다.')}
            self.settings['regions'] = [dict(r) for r in self.regions]
            try:
                save_settings(self.settings, self._settings_path)
            except OSError:
                return {'ok': False, 'error': self._msg('Failed to save server configuration.', '서버 설정을 저장할 수 없습니다.')}

        self._emit_state()
        self._toast('info', self._msg('Server removed.', '서버가 삭제되었습니다.'))
        return {'ok': True}

    def reset_regions(self) -> dict[str, Any]:
        """Restore the 12 built-in default server templates."""
        with self._lock:
            self.regions = default_regions()
            self.settings['regions'] = [dict(r) for r in self.regions]
            try:
                save_settings(self.settings, self._settings_path)
            except OSError:
                return {'ok': False, 'error': self._msg('Failed to reset templates.', '기본 템플릿을 복원할 수 없습니다.')}

        self._emit_state()
        self._toast('success', self._msg('Default server templates restored.', '기본 서버 템플릿이 복원되었습니다.'))
        return {'ok': True}

    def _find_region(self, region_id: str) -> dict[str, Any] | None:
        with self._lock:
            for r in self.regions:
                if r['id'] == region_id:
                    return dict(r)
        if region_id in _TEMPLATE_BY_ID:
            return dict(_TEMPLATE_BY_ID[region_id])
        return None

    # ------------------------------------------------------------------
    # Credentials & Onboarding
    # ------------------------------------------------------------------

    def save_credentials(self, username: str, password: str) -> dict[str, Any]:
        try:
            login = vault.Login((username or '').strip(), (password or '').strip())
            vault.save(login)
        except ValueError:
            return {
                'ok': False,
                'error': self._msg(
                    'Enter valid NordVPN manual-setup service credentials (ASCII, no spaces or angle brackets).',
                    '공백과 꺾쇠(<, >)가 없는 NordVPN 수동 설정 서비스 사용자 이름과 비밀번호를 입력하세요.',
                ),
            }
        except Exception:
            return {'ok': False, 'error': self._msg('Could not save credentials locally. Check write permissions.', '로컬 계정 파일을 저장할 수 없습니다. 쓰기 권한을 확인하세요.')}

        with self._lock:
            self.has_credentials = True
            self.credentials_corrupt = False
            self.error = None
            if self.screen == 'onboarding':
                self.screen = 'select'
        self._emit_state()
        self._toast('success', self._msg('NordVPN service credentials saved locally (DPAPI encrypted).', 'NordVPN 서비스 계정이 이 PC에 암호화 저장되었습니다.'))
        return {'ok': True}

    def delete_credentials(self) -> dict[str, Any]:
        with self._lock:
            if self.busy or self.connection or self.auto_mode.get('enabled'):
                return {'ok': False, 'error': self._msg('Disconnect or stop Auto Mode before removing credentials.', '연결 해제 또는 Auto Mode 중지 후에 계정을 삭제할 수 있습니다.')}
        try:
            vault.delete()
        except Exception:
            return {'ok': False, 'error': self._msg('Failed to delete saved credentials.', '저장된 계정을 삭제하지 못했습니다.')}

        with self._lock:
            self.has_credentials = False
            self.credentials_corrupt = False
            self.screen = 'onboarding'
            self.scan = None
            self.error = None
        self._emit_state()
        self._toast('info', self._msg('Saved service credentials removed.', '저장된 서비스 계정을 삭제했습니다.'))
        return {'ok': True}

    def open_nord_manual_url(self) -> dict[str, Any]:
        webbrowser.open(NORD_MANUAL_URL)
        return {'ok': True}

    def check_for_updates(self) -> dict[str, Any]:
        """Check GitHub Releases in a background thread without blocking UI startup."""
        with self._lock:
            if self._update_thread is not None and self._update_thread.is_alive():
                return {'ok': True, 'status': 'checking'}

        def _check():
            info = updater.check_latest_release(APP_VERSION)
            if info is None:
                return
            with self._lock:
                self.update_info = info
            if info.get('available'):
                self._emit_state()

        self._update_thread = threading.Thread(target=_check, name='update-check', daemon=True)
        self._update_thread.start()
        return {'ok': True, 'status': 'checking'}

    def open_update_url(self) -> dict[str, Any]:
        with self._lock:
            url = (self.update_info or {}).get('url')
        target_url = url if updater.is_safe_release_url(url) else f'{updater.RELEASES_URL}/latest'
        webbrowser.open(target_url)
        return {'ok': True, 'url': target_url}

    # ------------------------------------------------------------------
    # Settings, Server Catalog & Full-Fleet Warm Scan
    # ------------------------------------------------------------------

    def update_settings(
        self,
        scan_mode: str = 'verify',
        riot_ip: str = '',
        custom_hosts: list[str] | None = None,
    ) -> dict[str, Any]:
        raw_mode = (scan_mode or '').strip().lower()
        if raw_mode in ('fast', 'instant'):
            raw_mode = 'verify'
        if raw_mode not in SCAN_MODE_CANDIDATES:
            return {'ok': False, 'error': 'scan_mode must be "verify" or "thorough".'}
        clean_riot = ''
        if riot_ip and riot_ip.strip():
            try:
                clean_riot = riot_ping.validate(riot_ip.strip())
            except ValueError as exc:
                return {'ok': False, 'error': str(exc)}
        clean_hosts: list[str] = []
        if custom_hosts:
            if not isinstance(custom_hosts, list) or not all(isinstance(h, str) for h in custom_hosts):
                return {'ok': False, 'error': self._msg('Invalid custom host list format.', '잘못된 서버 목록 형식입니다.')}
            clean_hosts = list(dict.fromkeys(h.strip().lower() for h in custom_hosts if h.strip()))

        with self._lock:
            new_settings = dict(self.settings)
            new_settings.update({
                'scan_mode': raw_mode,
                'riot_ip': clean_riot,
                'custom_hosts': clean_hosts,
            })
        try:
            save_settings(new_settings, self._settings_path)
        except OSError:
            return {'ok': False, 'error': self._msg('Failed to save settings.', '설정을 저장할 수 없습니다. 쓰기 권한을 확인하세요.')}

        with self._lock:
            self.settings = new_settings
        self._emit_state()
        return {'ok': True, 'settings': {
            'scan_mode': raw_mode,
            'riot_ip': clean_riot,
            'custom_hosts': clean_hosts,
        }}

    def refresh_catalog(self) -> dict[str, Any]:
        with self._lock:
            if self._catalog_thread is not None and self._catalog_thread.is_alive():
                return {'ok': True, 'status': 'loading'}
            self.catalog_status = 'loading'
            self.catalog_error = None
            self._catalog_ready.clear()

        def _fetch():
            loaded_ok = False
            try:
                rows = catalog.fetch_servers()
                if not rows:
                    raise RuntimeError('No standard OpenVPN UDP servers available.')
                with self._lock:
                    self.servers = {s.host: s for s in rows}
                    self.catalog_status = 'ready'
                    self.catalog_error = None
                loaded_ok = True
            except Exception as exc:
                with self._lock:
                    self.catalog_status = 'error'
                    self.catalog_error = f'Failed to load NordVPN servers: {exc}'
            finally:
                self._catalog_ready.set()
                gc.collect()
                self._emit_state()
            if loaded_ok and self._auto_warm_fleet:
                self.refresh_fleet()

        self._catalog_thread = threading.Thread(target=_fetch, name='catalog-fetch', daemon=True)
        self._catalog_thread.start()
        self._emit_state()
        return {'ok': True, 'status': 'loading'}

    def refresh_fleet(self) -> dict[str, Any]:
        """Run a non-intrusive ~0.9s full-fleet ~480-subnet ICMP scan in the background."""
        with self._lock:
            if self.connection and self.connection.get('mode') == 'vpn':
                return {'ok': False, 'error': self._msg('Disconnect VPN before scanning the fleet.', 'VPN 연결 해제 후 전수 스캔할 수 있습니다.')}
            if self._fleet_thread is not None and self._fleet_thread.is_alive():
                return {'ok': True, 'status': 'scanning'}
            pool = list(self.servers.values())
            if not pool:
                return {'ok': False, 'error': self._msg('Server catalog is not ready yet.', '서버 목록이 아직 준비되지 않았습니다.')}
            self.fleet_status = 'scanning'
            self._fleet_cancel.clear()

        self._emit_state()

        def _scan():
            try:
                summary = scanner.scan_full_fleet(pool, self._fleet_cancel)
                with self._lock:
                    if not (self.connection and self.connection.get('mode') == 'vpn'):
                        self.fleet = summary
                    self.fleet_status = 'ready'
            except InterruptedError:
                with self._lock:
                    self.fleet_status = 'ready' if self.fleet else 'idle'
            except Exception:
                with self._lock:
                    self.fleet_status = 'error'
            finally:
                self._emit_state()

        self._fleet_thread = threading.Thread(target=_scan, name='fleet-scan', daemon=True)
        self._fleet_thread.start()
        return {'ok': True, 'status': 'scanning'}

    def search_servers(self, query: str = '', limit: int = 60) -> list[dict[str, Any]]:
        q = (query or '').strip().casefold()
        with self._lock:
            pool = list(self.servers.values())
            fleet_map: dict[str, float | None] = {}
            if self.fleet:
                for r in self.fleet.results:
                    fleet_map[scanner._prefix24(r.server.ip)] = r.entrance_ms
        if q:
            pool = [
                s for s in pool
                if q in s.host.casefold() or q in s.city.casefold() or q in s.ip
            ]
        pool.sort(key=lambda s: (
            fleet_map.get(scanner._prefix24(s.ip)) is None,
            fleet_map.get(scanner._prefix24(s.ip)) or float('inf'),
            s.load,
            s.city,
            s.host,
        ))
        out = []
        for s in pool[:max(1, min(200, int(limit)))]:
            d = _server_dict(s)
            d['entrance_ms'] = fleet_map.get(scanner._prefix24(s.ip))
            out.append(d)
        return out

    # ------------------------------------------------------------------
    # Target Resolution & Preflight
    # ------------------------------------------------------------------

    def _effective_target(self, region_id: str) -> tuple[str, str]:
        """Resolve legacy region_id to (probe_target, riot_ip_for_engine)."""
        riot_ip = self.settings.get('riot_ip', '')
        if region_id == RIOT:
            if riot_ip:
                return RIOT, riot_ip
            return 'Chicago', ''
        return region_id, ''

    def _resolve_region_plan(self, region_id: str) -> dict[str, Any]:
        """Resolve a template or custom region into concrete probe & city selection parameters."""
        if region_id == RIOT:
            probe_target, riot_ip = self._effective_target(region_id)
            return {
                'probe_target': probe_target,
                'riot_ip': riot_ip,
                'target_ip': riot_ip or None,
                'probe_type': 'icmp' if riot_ip else 'udp_gamelift',
                'probe_port': None,
                'scanner_region': probe_target,
                'primary_cities': None,
                'relay_cities': None,
                'geo': None,
            }

        reg = self._find_region(region_id)
        if reg is None:
            raise tunnel.RouteError(self._msg(f'Unknown server: {region_id}', f'지원하지 않는 지역입니다: {region_id}'))

        addr = str(reg.get('address') or '').strip()
        probe_type = _infer_probe_type(addr, reg.get('probe_type'))
        city_hint = str(reg.get('city_hint') or '').strip()

        # Built-in unmodified GameLift beacon template
        if (
            probe_type == 'udp_gamelift'
            and reg['id'] in probes.TARGETS
            and (not addr or addr == probes.TARGETS[reg['id']])
        ):
            return {
                'probe_target': reg['id'],
                'riot_ip': '',
                'target_ip': None,
                'probe_type': 'udp_gamelift',
                'probe_port': None,
                'scanner_region': city_hint or reg['id'],
                'primary_cities': None,
                'relay_cities': None,
                'geo': None,
            }

        # Custom IP or edited address
        try:
            target_ip, port = autodetect.resolve_target_ipv4(addr)
        except ValueError as exc:
            raise tunnel.RouteError(str(exc)) from exc

        primary_cities: tuple[str, ...] | None = None
        relay_cities: tuple[str, ...] | None = None
        scanner_region = city_hint if city_hint in scanner.REGION_CITY_PLAN else ''
        geo_dict: dict[str, Any] | None = None

        if not scanner_region:
            if city_hint:
                primary_cities = (city_hint,)
                relay_cities = ()
            else:
                geo = autodetect.geolocate_ip(target_ip)
                if geo is not None:
                    primary_cities = geo.primary_cities
                    relay_cities = geo.relay_cities
                    geo_dict = {
                        'city': geo.city,
                        'country': geo.country,
                        'cc': geo.cc,
                        'isp': geo.isp,
                    }
                else:
                    scanner_region = 'Tokyo'

        return {
            'probe_target': reg['id'],
            'riot_ip': '',
            'target_ip': target_ip,
            'probe_type': probe_type,
            'probe_port': port,
            'scanner_region': scanner_region or reg['id'],
            'primary_cities': primary_cities,
            'relay_cities': relay_cities,
            'geo': geo_dict,
        }

    def _preflight_vpn(self) -> tuple[vault.Login | None, dict[str, Any] | None]:
        if tunnel.executable() is None:
            return None, {
                'ok': False,
                'code': 'no_openvpn',
                'error': self._msg(
                    'Bundled OpenVPN files are missing. Re-extract the full ZIP and keep _internal beside Exited.exe.',
                    '내장 OpenVPN 파일을 찾을 수 없습니다. ZIP 전체를 다시 풀고 _internal 폴더를 Exited.exe 옆에 두세요.',
                ),
            }
        if not tunnel.elevated():
            return None, {
                'ok': False,
                'code': 'needs_admin',
                'error': self._msg(
                    'Administrator privileges are required for VPN route scanning and connection.',
                    '실시간 VPN 스캔 및 연결에는 관리자 권한이 필요합니다.',
                ),
            }
        try:
            login = vault.read()
        except ValueError:
            with self._lock:
                self.has_credentials = False
                self.credentials_corrupt = True
                self.screen = 'onboarding'
            self._emit_state()
            return None, {
                'ok': False,
                'code': 'credentials_corrupt',
                'error': self._msg('Saved credentials are corrupted. Please re-enter them.', '저장된 계정이 손상되었습니다. 다시 입력하세요.'),
            }
        except Exception:
            return None, {
                'ok': False,
                'code': 'vault_error',
                'error': self._msg('Could not read local credentials.', '로컬 계정 파일을 읽을 수 없습니다.'),
            }
        if login is None:
            with self._lock:
                self.has_credentials = False
                self.screen = 'onboarding'
            self._emit_state()
            return None, {
                'ok': False,
                'code': 'no_credentials',
                'error': self._msg('Enter your NordVPN service credentials first.', 'NordVPN 서비스 계정을 먼저 입력하세요.'),
            }
        return login, None

    def _get_or_scan_fleet(self, all_servers: list[Server], force_rescan: bool) -> scanner.FleetScanSummary:
        with self._lock:
            cached = self.fleet
        if (
            not force_rescan
            and cached is not None
            and cached.alive_subnets > 0
            and (time.time() - cached.scanned_at) < FLEET_CACHE_TTL_SEC
        ):
            return cached
        summary = scanner.scan_full_fleet(all_servers, self._cancel)
        with self._lock:
            self.fleet = summary
            self.fleet_status = 'ready'
            self._refined_fleet_cache.clear()
        return summary

    def _refine_fleet_for_region(
        self,
        fleet_summary: scanner.FleetScanSummary,
        scanner_region: str,
        *,
        primary_cities: tuple[str, ...] | None = None,
        relay_cities: tuple[str, ...] | None = None,
    ) -> scanner.FleetScanSummary:
        """Stage 1.5 deep micro-burst refinement on real large fleets (cached per scan+region)."""
        if fleet_summary.total_subnets < 20:
            return fleet_summary
        cache_key = (fleet_summary.scanned_at, f'{scanner_region}:{primary_cities}:{relay_cities}')
        with self._lock:
            cached = self._refined_fleet_cache.get(cache_key)
        if cached is not None:
            return cached
        refined = scanner.refine_fleet_for_region(
            fleet_summary,
            scanner_region,
            self._cancel,
            primary_cities_override=primary_cities,
            relay_cities_override=relay_cities,
        )
        with self._lock:
            self._refined_fleet_cache[cache_key] = refined
        return refined

    # ------------------------------------------------------------------
    # Fast-First Top-1 Connect + Background Dual-Wintun Shadow Optimizer
    # ------------------------------------------------------------------

    def _measure_quick_probe(
        self,
        probe_target: str,
        resolved_ip: str,
        probe_type: str,
        probe_port: int | None,
        cancel: threading.Event,
        *,
        samples: int = 3,
    ) -> probes.Stats:
        if probe_target == RIOT and probe_type == 'udp_gamelift':
            return riot_ping.measure(resolved_ip, cancel, samples)
        if probe_type in ('icmp', 'tcp'):
            return autodetect.measure_custom_target(
                resolved_ip,
                probe_type,
                cancel,
                port=probe_port,
                count=samples,
                name=probe_target,
            )
        return probes.measure({probe_target: resolved_ip}, cancel, samples)[probe_target]

    def _stop_shadow_optimizer(self, *, join: bool = False) -> None:
        self._shadow_stop.set()
        t = self._shadow_thread
        if join and t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=4.0)
        with self._lock:
            self._shadow_thread = None
            self.better_route = None
            self.shadow_status = 'idle'
            self.shadow_target = None

    def _start_shadow_optimizer(
        self,
        backup_servers: list[Server],
        login: vault.Login,
        *,
        target: str,
        target_ip: str,
        probe_type: str,
        probe_port: int | None,
        initial_vpn_ms: float | None = None,
    ) -> None:
        """Probe #2/#3 backup VPN servers in the background over a 2nd zero-route Wintun tunnel."""
        self._stop_shadow_optimizer(join=False)
        candidates = [s for s in (backup_servers or []) if s is not None][:2]
        if not candidates or not target_ip:
            with self._lock:
                self.shadow_status = 'done'
                self.shadow_target = None
            return

        stop_ev = threading.Event()
        with self._lock:
            self._shadow_stop = stop_ev
            self.better_route = None
            self.shadow_status = 'cooldown'
            self.shadow_target = None

        def _shadow_worker():
            try:
                if stop_ev.wait(self._shadow_cooldown_sec):
                    return
                best_found: dict[str, Any] | None = None
                for idx, srv in enumerate(candidates):
                    if idx > 0 and stop_ev.wait(self._shadow_between_sec):
                        return
                    with self._lock:
                        conn = self.connection
                        active_host = conn['server']['host'] if (conn and conn.get('server')) else None
                    if stop_ev.is_set() or not conn or conn.get('mode') != 'vpn' or active_host == srv.host:
                        return

                    with self._lock:
                        self.shadow_status = 'probing'
                        self.shadow_target = server_label(srv.host)
                    self._emit_state()

                    stats = self.engine.shadow_probe_server(
                        srv,
                        login,
                        stop_ev,
                        target,
                        target_ip,
                        probe_type=probe_type,
                        probe_port=probe_port,
                        samples=5,
                    )
                    if stop_ev.is_set():
                        return
                    if (
                        stats is None
                        or len(stats.samples) < 3
                        or stats.loss > 10.0
                        or stats.median is None
                    ):
                        continue

                    with self._lock:
                        conn_now = self.connection
                        tm_now = self.telemetry
                    if not conn_now or conn_now.get('mode') != 'vpn':
                        return

                    cur_ms = None
                    if tm_now:
                        cur_ms = tm_now.get('avg_ms') if tm_now.get('avg_ms') is not None else tm_now.get('current_ms')
                    if cur_ms is None:
                        cur_ms = initial_vpn_ms
                    if cur_ms is None or cur_ms <= 0:
                        continue

                    cand_ms = float(stats.median)
                    saved = cur_ms - cand_ms
                    saved_pct = (saved / cur_ms) * 100.0
                    is_better = (saved >= self._shadow_min_gain_ms) or (saved_pct >= 10.0 and saved >= 5.0)
                    if is_better and (best_found is None or cand_ms < best_found['ms']):
                        best_found = {
                            'host': srv.host,
                            'label': server_label(srv.host),
                            'city': srv.city,
                            'ip': srv.ip,
                            'load': srv.load,
                            'ms': round(cand_ms, 1),
                            'current_ms': round(float(cur_ms), 1),
                            'saved_ms': round(saved, 1),
                            'saved_pct': round(saved_pct, 1),
                            'loss_pct': round(stats.loss, 1),
                        }
                        with self._lock:
                            if not stop_ev.is_set() and self.connection and self.connection.get('mode') == 'vpn':
                                self.better_route = dict(best_found)
                                self.shadow_status = 'found'
                                self.shadow_target = best_found['label']
                        self._emit_state()
                        self._toast(
                            'info',
                            self._msg(
                                f"Faster route found: {best_found['label']} ({best_found['ms']} ms · −{best_found['saved_ms']} ms)",
                                f"더 빠른 경로 발견: {best_found['label']} ({best_found['ms']} ms · −{best_found['saved_ms']} ms)",
                            ),
                        )

                if not stop_ev.is_set():
                    with self._lock:
                        if self.connection and self.connection.get('mode') == 'vpn':
                            if self.better_route is None:
                                self.shadow_status = 'done'
                                self.shadow_target = None
                            else:
                                self.shadow_status = 'found'
                                self.shadow_target = self.better_route['label']
                    self._emit_state()
            except InterruptedError:
                pass
            except Exception:
                with self._lock:
                    if not stop_ev.is_set() and self.better_route is None:
                        self.shadow_status = 'done'
                        self.shadow_target = None
                self._emit_state()

        t = threading.Thread(target=_shadow_worker, name='shadow-probe', daemon=True)
        with self._lock:
            self._shadow_thread = t
        t.start()

    def dismiss_better_route(self) -> dict[str, Any]:
        """Dismiss the current better-route suggestion banner on the Connected screen."""
        with self._lock:
            self.better_route = None
            if self.shadow_status == 'found':
                self.shadow_status = 'done'
                self.shadow_target = None
        self._emit_state()
        return {'ok': True}

    def fast_connect(self, region_id: str, force_rescan: bool = False) -> dict[str, Any]:
        """Fast-First Top-1 connect (~3-4s): pick Top 1 via cached fleet + micro-burst,
        connect immediately with automatic failover, then shadow-probe #2/#3 in background.
        """
        if region_id != RIOT and self._find_region(region_id) is None:
            return {'ok': False, 'error': self._msg(f'Unsupported server: {region_id}', f'지원하지 않는 지역입니다: {region_id}')}

        login, err = self._preflight_vpn()
        if err is not None:
            with self._lock:
                self.error = err
            self._emit_state()
            return err

        with self._lock:
            if self.busy:
                return {'ok': False, 'error': self._msg('Another operation is already in progress.', '이미 다른 작업이 진행 중입니다.')}
            if self.connection:
                return {'ok': False, 'error': self._msg('Disconnect the active session first.', '먼저 현재 연결을 해제하세요.')}
            self.busy = True
            self._cancel.clear()
            self.error = None
            self.better_route = None
            self.shadow_status = 'idle'
            self.shadow_target = None
            self.screen = 'connecting'
            reg = self._find_region(region_id)
            self.scan = {
                'region_id': region_id,
                'region_name': reg['name'] if reg else region_id,
                'region_name_ko': reg['name_ko'] if reg else region_id,
                'region_icon_type': reg.get('icon_type', 'flag') if reg else 'flag',
                'region_icon_value': reg.get('icon_value', reg.get('cc', 'us')) if reg else 'us',
                'routing_mode': reg.get('routing_mode', 'full') if reg else 'full',
                'split_apps': list(reg.get('split_apps') or []) if reg else [],
                'target': region_id,
                'target_ip': None,
                'probe_type': reg.get('probe_type', 'udp_gamelift') if reg else 'udp_gamelift',
                'probe_port': None,
                'mode': 'fast',
                'fast_connect': True,
                'phase': 'connecting',
                'progress': 0.12,
                'message': self._msg('Selecting fastest node…', '최적 노드 선택 중…'),
                'fleet_stats': None,
                'prescreen': [],
                'routes': [],
                'winner': None,
                'estimated': False,
                'direct_ms': None,
                'best_ms': None,
                'saved_ms': None,
                'saved_pct': None,
                'auto_initiated': False,
            }
        self._emit_state()

        def _worker():
            try:
                if not self.servers:
                    if self.catalog_status != 'loading':
                        self.refresh_catalog()
                    self._catalog_ready.wait(timeout=12.0)
                    tunnel.checkpoint(self._cancel)
                with self._lock:
                    all_servers = list(self.servers.values())
                    custom_hosts = list(self.settings.get('custom_hosts', []))
                    routing_mode = self.scan.get('routing_mode', 'full') if self.scan else 'full'
                    split_apps = list(self.scan.get('split_apps') or []) if self.scan else []
                    region_name = self.scan.get('region_name', region_id) if self.scan else region_id
                    region_name_ko = self.scan.get('region_name_ko', region_id) if self.scan else region_id
                    region_icon_type = self.scan.get('region_icon_type', 'flag') if self.scan else 'flag'
                    region_icon_value = self.scan.get('region_icon_value', 'us') if self.scan else 'us'
                if not all_servers:
                    raise tunnel.RouteError(self._msg('Failed to load NordVPN server catalog.', 'NordVPN 서버 목록을 불러오지 못했습니다.'))

                plan = self._resolve_region_plan(region_id)
                probe_target = plan['probe_target']
                riot_ip = plan['riot_ip']
                target_ip = plan['target_ip']
                probe_type = plan['probe_type']
                probe_port = plan['probe_port']

                self._emit({'type': 'connect_stage', 'stage': 'select', 'detail': self._msg('5,000 nodes', '5,000노드 분석')})
                fleet_summary = self._get_or_scan_fleet(all_servers, force_rescan=bool(force_rescan))
                tunnel.checkpoint(self._cancel)
                refined_fleet = self._refine_fleet_for_region(
                    fleet_summary,
                    plan['scanner_region'],
                    primary_cities=plan['primary_cities'],
                    relay_cities=plan['relay_cities'],
                )
                tunnel.checkpoint(self._cancel)
                champions, _prescreen = scanner.select_champions_from_fleet(
                    refined_fleet,
                    all_servers,
                    plan['scanner_region'],
                    limit=4,
                    instant=False,
                    custom_hosts=custom_hosts,
                    primary_cities_override=plan['primary_cities'],
                    relay_cities_override=plan['relay_cities'],
                )
                tunnel.checkpoint(self._cancel)
                if not champions:
                    raise tunnel.RouteError(self._msg('No candidate VPN servers available.', '연결 가능한 VPN 서버가 없습니다.'))

                # Quick 3-packet Direct baseline (~0.7s) before connecting
                custom_targets = {probe_target: target_ip} if (target_ip and probe_target not in probes.TARGETS) else None
                self.engine.initialize(riot_ip, custom_targets=custom_targets)
                resolved_ip = self.engine.addresses.get(probe_target) or target_ip
                if not resolved_ip:
                    raise tunnel.RouteError(self._msg(f'Could not resolve target address ({probe_target}).', f'목적지 IP를 확인할 수 없습니다 ({probe_target}).'))

                direct_stats = self._measure_quick_probe(
                    probe_target, resolved_ip, probe_type, probe_port, self._cancel, samples=3
                )
                direct_ms = round(direct_stats.median, 1) if direct_stats.median is not None else None
                tunnel.checkpoint(self._cancel)

                with self._lock:
                    if self.scan:
                        self.scan['target'] = probe_target
                        self.scan['target_ip'] = resolved_ip
                        self.scan['probe_type'] = probe_type
                        self.scan['probe_port'] = probe_port
                        self.scan['direct_ms'] = direct_ms
                        self.scan['winner'] = champions[0].host
                        self.scan['message'] = self._msg(
                            f'Connecting to {server_label(champions[0].host)} ({champions[0].city})…',
                            f'{server_label(champions[0].host)} ({champions[0].city}) 빠른 연결 중…',
                        )
                self._emit_state()

                split_targets: dict[str, str] | None = None
                if routing_mode == 'split':
                    split_targets = {probe_target: resolved_ip}
                    if split_apps:
                        try:
                            for gm in autodetect.get_process_public_endpoints(split_apps, include_web_ports=True):
                                for ep in gm.get('endpoints', []):
                                    rip = ep.get('remote_ip')
                                    if rip:
                                        split_targets[f'app:{rip}'] = rip
                        except Exception:
                            pass
                    else:
                        try:
                            for gm in monitor.detect_game_connections(None):
                                for ep in gm.get('endpoints', []):
                                    rip = ep.get('remote_ip')
                                    rport = ep.get('remote_port')
                                    if rip and rport not in (53, 80, 123, 443, 5222, 5223, 5228, 8080, 8443):
                                        split_targets[f'game:{rip}'] = rip
                        except Exception:
                            pass

                connected_srv: Server | None = None
                connected_idx = 0
                last_error: str | None = None
                for idx, srv in enumerate(champions[:3]):
                    tunnel.checkpoint(self._cancel)
                    if idx > 0:
                        with self._lock:
                            if self.scan:
                                self.scan['winner'] = srv.host
                                self.scan['message'] = self._msg(
                                    f'Failover: connecting {server_label(srv.host)}…',
                                    f'자동 대체 연결: {server_label(srv.host)} 시도 중…',
                                )
                        self._emit_state()
                    try:
                        self.engine.connect(
                            srv,
                            login,
                            self._cancel,
                            riot=riot_ip,
                            custom_targets=custom_targets,
                            split_targets=split_targets,
                            probe_type=probe_type,
                            probe_port=probe_port,
                        )
                        connected_srv = srv
                        connected_idx = idx
                        break
                    except (tunnel.LoginError, InterruptedError, tunnel.CleanupError):
                        raise
                    except (tunnel.RouteError, OSError) as exc:
                        last_error = str(exc)
                        continue

                if connected_srv is None:
                    raise tunnel.RouteError(last_error or self._msg('VPN connection failed.', 'VPN 연결에 실패했습니다.'))

                eff_routing = 'split' if split_targets else 'full'
                backups = [s for s in champions[connected_idx + 1:] if s.host != connected_srv.host][:2]
                with self._lock:
                    self.busy = False
                    self.connection = {
                        'active': True,
                        'mode': 'vpn',
                        'routing_mode': eff_routing,
                        'split_apps': split_apps if eff_routing == 'split' else [],
                        'region_id': region_id,
                        'region_name': region_name,
                        'region_name_ko': region_name_ko,
                        'region_icon_type': region_icon_type,
                        'region_icon_value': region_icon_value,
                        'target': probe_target,
                        'target_ip': resolved_ip,
                        'probe_type': probe_type,
                        'probe_port': probe_port,
                        'server': _server_dict(connected_srv),
                        'tunnel_ip': self.engine.vpn.local,
                        'driver': self.engine.driver,
                        'direct_baseline_ms': direct_ms,
                        'connected_at': time.time(),
                        'auto_mode': False,
                    }
                    self.telemetry = None
                    self.screen = 'connected'

                self._start_monitor(
                    probe_target,
                    resolved_ip,
                    probe_type == 'icmp' or probe_target == RIOT,
                    direct_ms,
                    probe_type=probe_type,
                    probe_port=probe_port,
                    split_apps=split_apps if eff_routing == 'split' else None,
                )
                self._emit_state()
                self._toast(
                    'success',
                    self._msg(
                        f'Fast connected to {server_label(connected_srv.host)} ({connected_srv.city}) · Optimizing backups in background',
                        f'{server_label(connected_srv.host)} ({connected_srv.city}) 빠른 연결 완료 · 백그라운드 경로 최적화 대기',
                    ),
                )
                self._start_shadow_optimizer(
                    backups,
                    login,
                    target=probe_target,
                    target_ip=resolved_ip,
                    probe_type=probe_type,
                    probe_port=probe_port,
                )

            except InterruptedError:
                with self._lock:
                    self.busy = False
                    self.screen = 'select'
                self._emit_state()
                self._toast('info', self._msg('Connection cancelled.', '연결을 취소했습니다.'))
            except tunnel.LoginError as exc:
                with self._lock:
                    self.busy = False
                    self.error = {'code': 'auth_failed', 'error': str(exc)}
                    self.screen = 'select'
                self._emit_state()
                self._toast('error', str(exc))
            except (tunnel.RouteError, OSError) as exc:
                with self._lock:
                    self.busy = False
                    self.error = {'code': 'connect_error', 'error': str(exc)}
                    self.screen = 'select'
                self._emit_state()
                self._toast('error', str(exc))
            except Exception as exc:
                with self._lock:
                    self.busy = False
                    self.error = {'code': 'unexpected', 'error': f'Connect error: {type(exc).__name__}'}
                    self.screen = 'select'
                self._emit_state()
                self._toast('error', f'Connect error: {type(exc).__name__}')

        self._worker = threading.Thread(target=_worker, name='fast-connect', daemon=False)
        self._worker.start()
        return {'ok': True}

    def switch_server(self, host: str) -> dict[str, Any]:
        """One-click switch from the currently active VPN server to a better server,
        preserving routing mode, split_apps, target, Direct baseline, and Auto Mode state.
        """
        login, err = self._preflight_vpn()
        if err is not None:
            return err

        with self._lock:
            if self.busy:
                return {'ok': False, 'error': self._msg('Another operation is in progress.', '다른 작업이 진행 중입니다.')}
            if not self.connection or self.connection.get('mode') != 'vpn':
                return {'ok': False, 'error': self._msg('No active VPN connection to switch.', '전환할 활성 VPN 연결이 없습니다.')}
            srv = self.servers.get(host)
            if srv is None:
                return {'ok': False, 'error': self._msg('Target VPN server not found.', '대상 VPN 서버 정보를 찾을 수 없습니다.')}
            prev_conn = dict(self.connection)
            self.busy = True
            self._cancel.clear()
            self.error = None
            self.better_route = None
            self.shadow_status = 'idle'
            self.shadow_target = None
            self.screen = 'connecting'
            self.scan = {
                'region_id': prev_conn['region_id'],
                'region_name': prev_conn['region_name'],
                'region_name_ko': prev_conn['region_name_ko'],
                'region_icon_type': prev_conn.get('region_icon_type', 'flag'),
                'region_icon_value': prev_conn.get('region_icon_value', 'us'),
                'routing_mode': prev_conn.get('routing_mode', 'full'),
                'split_apps': list(prev_conn.get('split_apps') or []),
                'target': prev_conn['target'],
                'target_ip': prev_conn['target_ip'],
                'probe_type': prev_conn.get('probe_type', 'udp_gamelift'),
                'probe_port': prev_conn.get('probe_port'),
                'mode': 'fast',
                'fast_connect': True,
                'phase': 'connecting',
                'progress': 0.35,
                'winner': srv.host,
                'direct_ms': prev_conn.get('direct_baseline_ms'),
                'message': self._msg(
                    f'Switching to {server_label(srv.host)} ({srv.city})…',
                    f'{server_label(srv.host)} ({srv.city}) 서버로 전환 중…',
                ),
                'routes': [],
            }
        self._emit_state()

        def _worker():
            self._stop_shadow_optimizer(join=True)
            self._stop_monitor()
            prev_split_targets = dict(self.engine.split_targets) if (self.engine.split_mode and self.engine.split_targets) else None
            try:
                try:
                    self.engine.disconnect()
                except Exception:
                    pass

                tunnel.checkpoint(self._cancel)
                probe_target = prev_conn['target']
                target_ip = prev_conn['target_ip']
                probe_type = prev_conn.get('probe_type', 'udp_gamelift')
                probe_port = prev_conn.get('probe_port')
                routing_mode = prev_conn.get('routing_mode', 'full')
                split_apps = list(prev_conn.get('split_apps') or [])
                riot_ip = self.settings.get('riot_ip', '') if prev_conn['region_id'] == RIOT else ''
                custom_targets = {probe_target: target_ip} if (target_ip and probe_target not in probes.TARGETS) else None

                split_targets: dict[str, str] | None = None
                if routing_mode == 'split':
                    split_targets = dict(prev_split_targets or {})
                    if target_ip:
                        split_targets[probe_target] = target_ip
                    if split_apps:
                        try:
                            for gm in autodetect.get_process_public_endpoints(split_apps, include_web_ports=True):
                                for ep in gm.get('endpoints', []):
                                    rip = ep.get('remote_ip')
                                    if rip:
                                        split_targets[f'app:{rip}'] = rip
                        except Exception:
                            pass

                self.engine.connect(
                    srv,
                    login,
                    self._cancel,
                    riot=riot_ip,
                    custom_targets=custom_targets,
                    split_targets=split_targets,
                    probe_type=probe_type,
                    probe_port=probe_port,
                )

                eff_routing = 'split' if split_targets else 'full'
                with self._lock:
                    self.busy = False
                    self.connection = {
                        **prev_conn,
                        'routing_mode': eff_routing,
                        'split_apps': split_apps if eff_routing == 'split' else [],
                        'server': _server_dict(srv),
                        'tunnel_ip': self.engine.vpn.local,
                        'driver': self.engine.driver,
                        'connected_at': time.time(),
                    }
                    self.telemetry = None
                    self.shadow_status = 'done'
                    self.shadow_target = None
                    self.screen = 'connected'

                if target_ip:
                    self._start_monitor(
                        probe_target,
                        target_ip,
                        probe_type == 'icmp' or probe_target == RIOT,
                        prev_conn.get('direct_baseline_ms'),
                        probe_type=probe_type,
                        probe_port=probe_port,
                        split_apps=split_apps if eff_routing == 'split' else None,
                    )
                self._emit_state()
                self._toast(
                    'success',
                    self._msg(
                        f'Switched to {server_label(srv.host)} ({srv.city})',
                        f'{server_label(srv.host)} ({srv.city}) 서버로 전환 완료',
                    ),
                )
            except Exception as exc:
                with self._lock:
                    self.busy = False
                    self.connection = None
                    self.telemetry = None
                    self.error = {'code': 'switch_error', 'error': str(exc)}
                    self.screen = 'select'
                self._emit_state()
                self._toast('error', str(exc))

        self._worker = threading.Thread(target=_worker, name='route-switch', daemon=False)
        self._worker.start()
        return {'ok': True}

    # ------------------------------------------------------------------
    # Real-Time 5,000-Node Scan (Instant / Verify / Thorough)
    # ------------------------------------------------------------------

    def start_scan(
        self,
        region_id: str,
        mode: str | None = None,
        force_rescan: bool = False,
    ) -> dict[str, Any]:
        if region_id != RIOT and self._find_region(region_id) is None:
            return {'ok': False, 'error': self._msg(f'Unsupported server: {region_id}', f'지원하지 않는 지역입니다: {region_id}')}

        active_mode = normalize_scan_mode(mode or self.settings.get('scan_mode', 'verify'))

        login, err = self._preflight_vpn()
        if err is not None:
            with self._lock:
                self.error = err
            self._emit_state()
            return err

        with self._lock:
            if self.busy:
                return {'ok': False, 'error': self._msg('Another operation is already in progress.', '이미 다른 작업이 진행 중입니다.')}
            if self.connection:
                return {'ok': False, 'error': self._msg('Disconnect the active session first.', '먼저 현재 연결을 해제하세요.')}
            self.busy = True
            self._cancel.clear()
            self.error = None
            self.screen = 'scanning'
            self._scan_total_vpn = 0
            self._scan_completed_steps = 0
            reg = self._find_region(region_id)
            self.scan = {
                'region_id': region_id,
                'region_name': reg['name'] if reg else region_id,
                'region_name_ko': reg['name_ko'] if reg else region_id,
                'region_icon_type': reg.get('icon_type', 'flag') if reg else 'flag',
                'region_icon_value': reg.get('icon_value', reg.get('cc', 'us')) if reg else 'us',
                'routing_mode': reg.get('routing_mode', 'full') if reg else 'full',
                'split_apps': list(reg.get('split_apps') or []) if reg else [],
                'target': region_id,
                'target_ip': None,
                'probe_type': reg.get('probe_type', 'udp_gamelift') if reg else 'udp_gamelift',
                'probe_port': None,
                'mode': active_mode,
                'phase': 'prescreen',
                'progress': 0.05,
                'message': self._msg('Scanning 5,000 global VPN nodes (/24 subnets)...', '전 세계 5,000노드(/24 대역) 실시간 전수 스캔 중...'),
                'fleet_stats': None,
                'prescreen': [],
                'routes': [],
                'winner': None,
                'estimated': False,
                'direct_ms': None,
                'best_ms': None,
                'saved_ms': None,
                'saved_pct': None,
                'auto_initiated': False,
            }
        self._emit_state()

        def _worker():
            try:
                if not self.servers:
                    if self.catalog_status != 'loading':
                        self.refresh_catalog()
                    self._catalog_ready.wait(timeout=12.0)
                    tunnel.checkpoint(self._cancel)
                with self._lock:
                    all_servers = list(self.servers.values())
                    custom_hosts = list(self.settings.get('custom_hosts', []))
                if not all_servers:
                    raise tunnel.RouteError(self._msg('Failed to load NordVPN server catalog. Check internet connection.', 'NordVPN 서버 목록을 불러오지 못했습니다. 인터넷 연결을 확인하세요.'))

                plan = self._resolve_region_plan(region_id)
                probe_target = plan['probe_target']
                riot_ip = plan['riot_ip']
                target_ip = plan['target_ip']
                probe_type = plan['probe_type']
                probe_port = plan['probe_port']
                limit = SCAN_MODE_CANDIDATES.get(active_mode, 3)

                fleet_summary = self._get_or_scan_fleet(all_servers, force_rescan=bool(force_rescan))
                tunnel.checkpoint(self._cancel)
                refined_fleet = self._refine_fleet_for_region(
                    fleet_summary,
                    plan['scanner_region'],
                    primary_cities=plan['primary_cities'],
                    relay_cities=plan['relay_cities'],
                )
                tunnel.checkpoint(self._cancel)

                champions, prescreen_all = scanner.select_champions_from_fleet(
                    refined_fleet,
                    all_servers,
                    plan['scanner_region'],
                    limit=limit,
                    instant=False,
                    custom_hosts=custom_hosts,
                    primary_cities_override=plan['primary_cities'],
                    relay_cities_override=plan['relay_cities'],
                )
                tunnel.checkpoint(self._cancel)

                self._execute_scan_stages(
                    fleet_summary=fleet_summary,
                    champions=champions,
                    prescreen_all=prescreen_all,
                    probe_target=probe_target,
                    target_ip=target_ip,
                    probe_type=probe_type,
                    probe_port=probe_port,
                    riot_ip=riot_ip,
                    active_mode=active_mode,
                    login=login,
                    go_to_ready=True,
                )

            except InterruptedError:
                with self._lock:
                    self.busy = False
                    if self.scan:
                        self.scan['phase'] = 'cancelled'
                        self.scan['message'] = self._msg('Scan cancelled.', '스캔을 취소했습니다.')
                    self.screen = 'select'
                self._emit_state()
                self._toast('info', self._msg('Route scan cancelled.', '경로 스캔을 취소했습니다.'))
            except tunnel.LoginError as exc:
                with self._lock:
                    self.busy = False
                    self.error = {'code': 'auth_failed', 'error': str(exc)}
                    self.screen = 'select'
                self._emit_state()
                self._toast('error', str(exc))
            except (tunnel.RouteError, OSError) as exc:
                with self._lock:
                    self.busy = False
                    self.error = {'code': 'scan_error', 'error': str(exc)}
                    self.screen = 'select'
                self._emit_state()
                self._toast('error', str(exc))
            except Exception as exc:
                with self._lock:
                    self.busy = False
                    self.error = {'code': 'unexpected', 'error': f'Scan error: {type(exc).__name__}'}
                    self.screen = 'select'
                self._emit_state()
                self._toast('error', f'Scan error: {type(exc).__name__}')

        self._worker = threading.Thread(target=_worker, name='route-scan', daemon=False)
        self._worker.start()
        return {'ok': True}

    def _execute_scan_stages(
        self,
        *,
        fleet_summary: scanner.FleetScanSummary,
        champions: list[Server],
        prescreen_all: list[scanner.PrescreenResult],
        probe_target: str,
        target_ip: str | None,
        probe_type: str,
        probe_port: int | None,
        riot_ip: str,
        active_mode: str,
        login: vault.Login | None,
        go_to_ready: bool,
    ) -> dict[str, Any]:
        selected_hosts = {s.host for s in champions}
        entrance_map = {r.server.host: r.entrance_ms for r in prescreen_all}
        bucket_map = {r.server.host: r.bucket for r in prescreen_all}
        prescreen_view = [
            {
                'host': r.server.host,
                'label': server_label(r.server.host),
                'city': r.server.city,
                'ip': r.server.ip,
                'load': r.server.load,
                'entrance_ms': r.entrance_ms,
                'bucket': r.bucket,
                'selected': r.server.host in selected_hosts,
            }
            for r in prescreen_all[:14]
        ]

        fleet_stats = {
            'total_servers': fleet_summary.total_servers,
            'total_subnets': fleet_summary.total_subnets,
            'alive_subnets': fleet_summary.alive_subnets,
            'elapsed_sec': fleet_summary.elapsed_sec,
        }

        route_rows = [
            {
                'id': DIRECT,
                'label': self._msg('Direct', '직결'),
                'city': self._msg('Local ISP', '현재 회선'),
                'ip': None,
                'load': None,
                'entrance_ms': None,
                'status': 'pending',
                'probes': [],
                'median_ms': None,
                'p95_ms': None,
                'jitter_ms': None,
                'loss_pct': None,
                'samples': 0,
                'sent': 0,
                'estimated': False,
                'error': None,
            }
        ]
        for srv in champions:
            route_rows.append({
                'id': srv.host,
                'label': server_label(srv.host),
                'city': srv.city,
                'ip': srv.ip,
                'load': srv.load,
                'entrance_ms': entrance_map.get(srv.host),
                'bucket': bucket_map.get(srv.host, 'global'),
                'status': 'pending',
                'probes': [],
                'median_ms': None,
                'p95_ms': None,
                'jitter_ms': None,
                'loss_pct': None,
                'samples': 0,
                'sent': 0,
                'estimated': False,
                'error': None,
            })

        fleet_rtts = [r.entrance_ms for r in fleet_summary.results]

        with self._lock:
            self._scan_total_vpn = len(champions)
            self._scan_completed_steps = 0
            self.scan['target'] = probe_target
            self.scan['target_ip'] = target_ip
            self.scan['probe_type'] = probe_type
            self.scan['probe_port'] = probe_port
            self.scan['phase'] = 'direct'
            self.scan['progress'] = 0.16
            self.scan['fleet_stats'] = fleet_stats
            self.scan['fleet_rtts'] = fleet_rtts
            self.scan['message'] = self._msg(
                f"{fleet_summary.total_servers:,} nodes scanned in {fleet_summary.elapsed_sec}s · Measuring direct baseline...",
                f"{fleet_summary.total_servers:,}노드({fleet_summary.total_subnets}개 대역) {fleet_summary.elapsed_sec}초 스캔 완료 · 직결 기준 핑 측정 중...",
            )
            self.scan['prescreen'] = prescreen_view
            self.scan['routes'] = route_rows
        self._emit_state()

        # Real OpenVPN split-tunnel end-to-end verification (3 candidates by default)
        summary = self.engine.scan_target(
            probe_target,
            champions,
            login,
            self._cancel,
            riot=riot_ip,
            samples=6,
            target_ip=target_ip,
            probe_type=probe_type,
            probe_port=probe_port,
        )

        with self._lock:
            winner = summary['winner']
            self.scan['target_ip'] = summary['ip']
            self.scan['winner'] = winner
            self.scan['direct_ms'] = round(summary['direct_ms'], 1) if summary['direct_ms'] is not None else None
            self.scan['best_ms'] = round(summary['best_ms'], 1) if summary['best_ms'] is not None else None
            self.scan['saved_ms'] = round(summary['saved_ms'], 1) if summary['saved_ms'] is not None else None
            self.scan['saved_pct'] = round(summary['saved_pct'], 1) if summary['saved_pct'] is not None else None
            self.scan['phase'] = 'complete'
            self.scan['progress'] = 1.0
            self.scan['routes'].sort(
                key=lambda r: (
                    r['id'] != winner,
                    r['status'] != 'done',
                    r['median_ms'] if r['median_ms'] is not None else float('inf'),
                )
            )
            if winner == DIRECT:
                self.scan['message'] = self._msg(f"Direct route is fastest ({self.scan['best_ms']} ms)", f"직결 경로가 가장 빠릅니다 ({self.scan['best_ms']} ms)")
            elif winner:
                self.scan['message'] = self._msg(f"Verified · Optimal: {server_label(winner)} ({self.scan['best_ms']} ms)", f"검증 완료 · 최적 서버: {server_label(winner)} ({self.scan['best_ms']} ms)")
            else:
                self.scan['message'] = self._msg('No responsive route found.', '응답 가능한 경로를 찾지 못했습니다.')
            if go_to_ready:
                self.busy = False
                self.screen = 'ready'
        self._emit_state()
        return dict(self.scan)

    # ------------------------------------------------------------------
    # Auto Mode (Experimental): Automatic Game Match Detection & Connect
    # ------------------------------------------------------------------

    def list_applications(self) -> list[dict[str, Any]]:
        """List running user/game applications for direct Split Tunnel selection."""
        return autodetect.list_running_applications()

    def set_auto_target_app(self, process_name: str | None) -> dict[str, Any]:
        """Select (or clear) a specific application to watch & split-tunnel in Auto Mode."""
        clean = autodetect.sanitize_process_name(process_name or '')
        with self._lock:
            if not self.auto_mode.get('enabled'):
                return {'ok': False, 'error': self._msg('Auto Mode is not active.', 'Auto Mode가 실행 중이 아닙니다.')}
            self.auto_mode['target_app'] = clean or None
            if clean:
                display, _ = autodetect._friendly_app_name(clean)
                self.auto_mode['message'] = self._msg(
                    f'Watching {display} ({clean}) for server traffic · Split Tunnel',
                    f'{display} ({clean}) 서버 연결 감지 대기 중 · 분할 터널',
                )
            else:
                self.auto_mode['message'] = self._msg(
                    'Waiting for a game match to start...',
                    '게임 매치 시작 대기 중...',
                )
        self._auto_wake.set()
        self._emit_state()
        return {'ok': True, 'target_app': clean or None}

    def start_auto_mode(self) -> dict[str, Any]:
        """Start Experimental Auto Mode: watches for a game match, geolocates IP, connects lowest-ping VPN."""
        login, err = self._preflight_vpn()
        if err is not None:
            with self._lock:
                self.error = err
            self._emit_state()
            return err

        with self._lock:
            if self.busy or self.connection:
                return {'ok': False, 'error': self._msg('Finish or disconnect the current session first.', '현재 연결이나 작업을 먼저 종료하세요.')}
            if self.auto_mode.get('enabled'):
                return {'ok': True}
            self._auto_stop.clear()
            self._auto_wake.clear()
            self._cancel.clear()
            self.error = None
            self.screen = 'auto'
            self.auto_mode = {
                'enabled': True,
                'status': 'watching',
                'game_detected': False,
                'target_app': None,
                'lobby_game': None,
                'match': None,
                'geo': None,
                'message': self._msg(
                    'Waiting for a game match to start (e.g. after LoL Champion Select)...',
                    '게임 매치 시작 대기 중 (롤은 챔피언 선택 종료 후 자동 감지)...',
                ),
            }
        self._emit_state()

        self._auto_thread = threading.Thread(
            target=self._auto_watch_loop,
            args=(login,),
            name='auto-mode-watcher',
            daemon=True,
        )
        self._auto_thread.start()
        return {'ok': True}

    def stop_auto_mode(self) -> dict[str, Any]:
        """Stop Auto Mode, cancel any in-flight scan, and disconnect if active."""
        self._auto_stop.set()
        self._auto_wake.set()
        self._cancel.set()
        has_conn = False
        with self._lock:
            has_conn = self.connection is not None or self.engine.vpn.alive()
            self.auto_mode = self._idle_auto_state()
            if not has_conn and not self.busy:
                self.screen = 'select'
        if has_conn:
            return self.disconnect(target_screen='select')
        self._emit_state()
        return {'ok': True}

    def _auto_watch_loop(self, login: vault.Login) -> None:
        while not self._auto_stop.is_set():
            # Keep fleet warm in background while watching
            if self.servers and self.fleet is None and self.fleet_status == 'idle':
                self.refresh_fleet()

            with self._lock:
                target_app = self.auto_mode.get('target_app')

            if target_app:
                match, proc_running = autodetect.detect_match_for_process(target_app)
                display_app, _ = autodetect._friendly_app_name(target_app)
                lobby_hint = display_app if proc_running else None
            else:
                match, lobby_hint = autodetect.detect_active_match()

            if self._auto_stop.is_set():
                return

            if match is None:
                changed = False
                detected_flag = bool(lobby_hint)
                with self._lock:
                    if (
                        self.auto_mode.get('lobby_game') != lobby_hint
                        or self.auto_mode.get('game_detected') != detected_flag
                        or self.auto_mode.get('status') != 'watching'
                    ):
                        self.auto_mode['game_detected'] = detected_flag
                        self.auto_mode['lobby_game'] = lobby_hint
                        self.auto_mode['status'] = 'watching'
                        self.auto_mode['match'] = None
                        self.auto_mode['geo'] = None
                        if lobby_hint:
                            self.auto_mode['message'] = self._msg(
                                f'{lobby_hint} detected · Waiting for server connection...',
                                f'{lobby_hint} 감지됨 · 서버 접속 대기 중...',
                            )
                        elif target_app:
                            self.auto_mode['message'] = self._msg(
                                f'Waiting for {target_app} to launch...',
                                f'{target_app} 실행 대기 중...',
                            )
                        else:
                            self.auto_mode['message'] = self._msg(
                                'Waiting for a game match to start...',
                                '게임 매치 시작 대기 중...',
                            )
                        changed = True
                if changed:
                    self._emit_state()
                self._auto_wake.wait(2.0)
                self._auto_wake.clear()
                continue

            # Match server detected!
            forced_apps = [target_app] if target_app else None
            self._handle_auto_match(match, login, forced_split_apps=forced_apps)
            if self._auto_stop.is_set():
                return

            # While connected in Auto Mode, wait for the match to finish (process exit OR return to MainMenu!),
            # then cleanly disconnect and return to Auto Mode watching standby.
            while not self._auto_stop.is_set():
                with self._lock:
                    still_connected = self.connection is not None and self.auto_mode.get('enabled')
                if not still_connected:
                    return
                still_in_match = (
                    autodetect.is_match_active(match)
                    if match._session is not None
                    else autodetect.is_pid_running(match.pid)
                )
                if not still_in_match:
                    self._toast(
                        'info',
                        self._msg(
                            f'{match.game} match ended · Returning to Auto Mode standby.',
                            f'{match.game} 매치 종료됨 · Auto Mode 대기로 복귀합니다.',
                        ),
                    )
                    self._stop_shadow_optimizer(join=False)
                    self._stop_monitor()
                    try:
                        self.engine.disconnect()
                    except Exception:
                        pass
                    with self._lock:
                        self.connection = None
                        self.telemetry = None
                        self.busy = False
                        if self.auto_mode.get('enabled'):
                            self.screen = 'auto'
                            self.auto_mode['status'] = 'watching'
                            self.auto_mode['game_detected'] = False
                            self.auto_mode['match'] = None
                            self.auto_mode['geo'] = None
                            self.auto_mode['message'] = self._msg(
                                'Match ended · Waiting for next game...',
                                '매치 종료 · 다음 게임 대기 중...',
                            )
                    self._emit_state()
                    break
                self._auto_stop.wait(2.5)

    def _handle_auto_match(
        self,
        match: autodetect.DetectedMatch,
        login: vault.Login,
        *,
        forced_split_apps: list[str] | None = None,
    ) -> None:
        match_dict = {
            'game': match.game,
            'vendor': match.vendor,
            'process': match.process,
            'pid': match.pid,
            'remote_ip': match.remote_ip,
            'remote_port': match.remote_port,
            'proto': match.proto,
        }
        with self._lock:
            self.busy = True
            self._cancel.clear()
            self.auto_mode['game_detected'] = True
            self.auto_mode['status'] = 'locating'
            self.auto_mode['match'] = match_dict
            self.auto_mode['message'] = self._msg(
                f'{match.game} match detected ({match.remote_ip}) · Locating server...',
                f'{match.game} 매치 감지 ({match.remote_ip}) · 서버 위치 인식 중...',
            )
        self._emit_state()

        try:
            if not self.servers:
                if self.catalog_status != 'loading':
                    self.refresh_catalog()
                self._catalog_ready.wait(timeout=12.0)
            if self._auto_stop.is_set() or self._cancel.is_set():
                raise InterruptedError
            with self._lock:
                all_servers = list(self.servers.values())
                custom_hosts = list(self.settings.get('custom_hosts', []))
                active_mode = normalize_scan_mode(self.settings.get('scan_mode', 'verify'))
            if not all_servers:
                raise tunnel.RouteError(self._msg('NordVPN server list unavailable.', 'NordVPN 서버 목록을 불러올 수 없습니다.'))

            geo = autodetect.geolocate_match(match)
            geo_dict = None
            if geo is not None:
                geo_dict = {
                    'city': geo.city,
                    'country': geo.country,
                    'cc': geo.cc,
                    'isp': geo.isp,
                    'primary_cities': list(geo.primary_cities),
                    'nearest_beacon': geo.nearest_beacon,
                }
                primary_cities = geo.primary_cities
                relay_cities = geo.relay_cities
                region_cc = geo.cc if geo.cc in VALID_FLAG_CODES else 'us'
                display_loc = f'{geo.city}, {geo.country}' if geo.city else geo.country
                nearest_beacon = geo.nearest_beacon
            else:
                primary_cities = ('Chicago', 'Tokyo')
                relay_cities = ('Seattle', 'Seoul', 'Frankfurt')
                region_cc = 'us'
                display_loc = match.remote_ip
                nearest_beacon = 'Chicago'

            # Decide best latency probe method for the detected match IP
            probe_target = f'Auto · {match.game}'
            target_ip: str | None = match.remote_ip
            probe_type = 'icmp'
            probe_port: int | None = None

            icmp_rtt = autodetect.probe_icmp_once(match.remote_ip, self._cancel, timeout=0.8)
            if icmp_rtt is None:
                if match.proto == 'TCP' and autodetect.probe_tcp_once(match.remote_ip, match.remote_port, timeout=0.8) is not None:
                    probe_type = 'tcp'
                    probe_port = match.remote_port
                else:
                    # Game server drops ICMP; use nearest regional GameLift beacon as latency proxy
                    probe_target = nearest_beacon
                    target_ip = None
                    probe_type = 'udp_gamelift'

            with self._lock:
                self.auto_mode['geo'] = geo_dict
                self.auto_mode['status'] = 'connecting'
                self.auto_mode['message'] = self._msg(
                    f'Located {display_loc} · Selecting fastest VPN node…',
                    f'서버 위치: {display_loc} · 최적 VPN 노드 선택 중…',
                )
                self.screen = 'connecting'
                self._scan_total_vpn = 0
                self._scan_completed_steps = 0
                self.scan = {
                    'region_id': f'auto:{match.remote_ip}',
                    'region_name': f'{match.game} ({display_loc})',
                    'region_name_ko': f'{match.game} ({display_loc})',
                    'region_icon_type': 'flag' if region_cc in VALID_FLAG_CODES else 'emoji',
                    'region_icon_value': region_cc if region_cc in VALID_FLAG_CODES else '⚡',
                    'routing_mode': 'split',  # Auto Mode routes ONLY game traffic via split tunnel!
                    'target': probe_target,
                    'target_ip': target_ip or match.remote_ip,
                    'probe_type': probe_type,
                    'probe_port': probe_port,
                    'mode': 'fast',
                    'fast_connect': True,
                    'phase': 'connecting',
                    'progress': 0.15,
                    'message': self.auto_mode['message'],
                    'fleet_stats': None,
                    'prescreen': [],
                    'routes': [],
                    'winner': None,
                    'estimated': False,
                    'direct_ms': None,
                    'best_ms': None,
                    'saved_ms': None,
                    'saved_pct': None,
                    'auto_initiated': True,
                }
            self._emit_state()

            fleet_summary = self._get_or_scan_fleet(all_servers, force_rescan=False)
            if self._auto_stop.is_set() or self._cancel.is_set():
                raise InterruptedError
            refined_fleet = self._refine_fleet_for_region(
                fleet_summary,
                nearest_beacon,
                primary_cities=primary_cities,
                relay_cities=relay_cities,
            )
            if self._auto_stop.is_set() or self._cancel.is_set():
                raise InterruptedError

            champions, _prescreen_all = scanner.select_champions_from_fleet(
                refined_fleet,
                all_servers,
                nearest_beacon,
                limit=4,
                instant=False,
                custom_hosts=custom_hosts,
                primary_cities_override=primary_cities,
                relay_cities_override=relay_cities,
            )
            if not champions:
                raise tunnel.RouteError(self._msg('No candidate VPN servers available.', '연결 가능한 VPN 서버가 없습니다.'))

            # Fast-First Top-1 Auto Mode: quick Direct baseline -> connect Top 1 immediately!
            # Valve SDR games (CS2, Dota 2, Deadlock) already route over Valve's private backbone
            # via the nearest front relay:
            #  1) If Direct RTT to that front relay is already <= 18 ms, NEVER hijack the active
            #     match socket with a VPN test (which forces Valve SDR to fail over to a slower relay!).
            #  2) Otherwise, probe a sibling relay IP in the same POP first so CS2's live match
            #     connection stays untouched unless VPN genuinely beats Direct by >= 5 ms, and only
            #     then route the full POP relay cluster cleanly together!
            is_valve_sdr = match.game_id in ('cs2', 'dota2', 'deadlock')
            valve_pop_ips: list[str] = []
            valve_probe_ip: str | None = None
            if is_valve_sdr and target_ip:
                try:
                    from game_framework.adapters.valve_sdr import get_valve_pop_relay_ips
                    valve_pop_ips = get_valve_pop_relay_ips(match.remote_ip, match.platform_id)
                    sibling = next((rip for rip in valve_pop_ips if rip != match.remote_ip), None)
                    if sibling:
                        valve_probe_ip = sibling
                except Exception:
                    valve_pop_ips = []

            probe_samples = 5 if is_valve_sdr else 3
            min_gain_ms = 5.0 if is_valve_sdr else 3.0

            effective_probe_ip = valve_probe_ip or target_ip
            custom_targets = {probe_target: effective_probe_ip} if effective_probe_ip else None
            self.engine.initialize('', custom_targets=custom_targets)
            resolved_probe_ip = self.engine.addresses.get(probe_target) or effective_probe_ip or match.remote_ip
            direct_stats = self._measure_quick_probe(
                probe_target, resolved_probe_ip, probe_type, probe_port, self._cancel, samples=probe_samples
            )
            direct_ms_res = round(direct_stats.median, 1) if direct_stats.median is not None else None
            if self._auto_stop.is_set() or self._cancel.is_set():
                raise InterruptedError

            if is_valve_sdr and direct_ms_res is not None and direct_ms_res <= 18.0:
                with self._lock:
                    self.scan['target_ip'] = match.remote_ip
                    self.scan['direct_ms'] = direct_ms_res
                    self.scan['winner'] = DIRECT
                    self.busy = False
                    self.auto_mode['status'] = 'connected'
                self._toast(
                    'info',
                    self._msg(
                        f'{match.game} Valve SDR direct relay is already optimal ({direct_ms_res} ms) · Staying Direct.',
                        f'{match.game} Valve SDR 직결 릴레이({direct_ms_res} ms)가 이미 최적입니다 · 직결 유지 (인게임 핑은 Valve 백본 전체 RTT 기준).',
                    ),
                )
                self._start_direct_monitoring()
                return

            with self._lock:
                self.scan['target_ip'] = resolved_probe_ip
                self.scan['direct_ms'] = direct_ms_res
                self.scan['winner'] = champions[0].host
                self.auto_mode['message'] = self._msg(
                    f'Auto-connecting to {server_label(champions[0].host)}…',
                    f'{server_label(champions[0].host)} 서버로 빠른 자동 연결 중…',
                )
                self.scan['message'] = self.auto_mode['message']
            self._emit_state()

            connected_srv: Server | None = None
            connected_idx = 0
            last_error: str | None = None
            # Auto Mode uses Split Tunnel by default: route ONLY the detected game's match server
            # IP(s) and telemetry probe target through VPN, keeping the rest of the PC on local ISP!
            # For Valve SDR with a sibling relay IP, route ONLY the sibling IP during verification
            # so the live CS2 match connection is never disrupted if VPN isn't faster.
            split_targets: dict[str, str] = {probe_target: resolved_probe_ip}
            deferred_valve_ips: list[str] = []
            if is_valve_sdr and valve_probe_ip:
                deferred_valve_ips = list(dict.fromkeys([match.remote_ip, *valve_pop_ips]))
            elif match.remote_ip and match.remote_ip != resolved_probe_ip:
                split_targets[f'game:{match.remote_ip}'] = match.remote_ip
            active_split_apps = list(forced_split_apps or ([match.process] if match.source == 'manual_app' else []))
            if active_split_apps and not (is_valve_sdr and valve_probe_ip):
                try:
                    for gm in autodetect.get_process_public_endpoints(active_split_apps, include_web_ports=True):
                        for ep in gm.get('endpoints', []):
                            rip = ep.get('remote_ip')
                            if rip:
                                split_targets[f'app:{rip}'] = rip
                except Exception:
                    pass
            for idx, srv in enumerate(champions[:3]):
                if self._auto_stop.is_set() or self._cancel.is_set():
                    raise InterruptedError
                try:
                    self.engine.connect(
                        srv,
                        login,
                        self._cancel,
                        custom_targets=custom_targets,
                        split_targets=split_targets,
                        probe_type=probe_type,
                        probe_port=probe_port,
                    )
                    connected_srv = srv
                    connected_idx = idx
                    break
                except (tunnel.LoginError, InterruptedError, tunnel.CleanupError):
                    raise
                except (tunnel.RouteError, OSError) as exc:
                    last_error = str(exc)
                    continue

            if connected_srv is None:
                raise tunnel.RouteError(last_error or self._msg('Auto-connect failed.', '자동 연결에 실패했습니다.'))

            # Quick post-connect verification: never keep VPN in Auto Mode if gain < threshold!
            vpn_stats = self._measure_quick_probe(
                probe_target, resolved_probe_ip, probe_type, probe_port, self._cancel, samples=probe_samples
            )
            vpn_ms_res = round(vpn_stats.median, 1) if vpn_stats.median is not None else None
            if (
                direct_ms_res is not None
                and vpn_ms_res is not None
                and (direct_ms_res - vpn_ms_res) < min_gain_ms
            ):
                try:
                    self.engine.disconnect()
                except Exception:
                    pass
                with self._lock:
                    self.busy = False
                    self.auto_mode['status'] = 'connected'
                self._start_direct_monitoring()
                return

            # VPN genuinely beats Direct! For Valve SDR, now route the entire POP relay cluster
            # atomically so CS2 doesn't split traffic across VPN + Direct relays.
            if is_valve_sdr:
                for rip in deferred_valve_ips or valve_pop_ips:
                    if rip and rip != resolved_probe_ip:
                        try:
                            self.engine.ensure_split_route(rip)
                        except Exception:
                            pass

            resolved_ip = self.engine.addresses.get(probe_target) or target_ip or match.remote_ip
            direct_ms = direct_ms_res
            backups = [s for s in champions[connected_idx + 1:] if s.host != connected_srv.host][:2]
            with self._lock:
                self.busy = False
                self.auto_mode['status'] = 'connected'
                self.connection = {
                    'active': True,
                    'mode': 'vpn',
                    'routing_mode': 'split',
                    'split_apps': active_split_apps,
                    'region_id': self.scan['region_id'],
                    'region_name': self.scan['region_name'],
                    'region_name_ko': self.scan['region_name_ko'],
                    'region_icon_type': self.scan['region_icon_type'],
                    'region_icon_value': self.scan['region_icon_value'],
                    'target': probe_target,
                    'target_ip': resolved_ip,
                    'probe_type': probe_type,
                    'probe_port': probe_port,
                    'server': _server_dict(connected_srv),
                    'tunnel_ip': self.engine.vpn.local,
                    'driver': self.engine.driver,
                    'direct_baseline_ms': direct_ms,
                    'connected_at': time.time(),
                    'auto_mode': True,
                }
                self.telemetry = None
                self.screen = 'connected'

            self._start_monitor(
                probe_target,
                resolved_ip,
                probe_type == 'icmp',
                direct_ms,
                probe_type=probe_type,
                probe_port=probe_port,
                split_apps=active_split_apps,
            )
            self._emit_state()
            self._toast(
                'success',
                self._msg(
                    f'Auto Mode Split Tunnel connected: {server_label(connected_srv.host)} ({connected_srv.city}) for {match.game}',
                    f'Auto Mode 분할 터널 연결 완료: {match.game} 트래픽만 {server_label(connected_srv.host)} ({connected_srv.city}) 경유',
                ),
            )
            self._start_shadow_optimizer(
                backups,
                login,
                target=probe_target,
                target_ip=resolved_ip,
                probe_type=probe_type,
                probe_port=probe_port,
                initial_vpn_ms=vpn_ms_res,
            )

        except InterruptedError:
            with self._lock:
                self.busy = False
                if not self.auto_mode.get('enabled'):
                    self.screen = 'select'
                else:
                    self.screen = 'auto'
                    self.auto_mode['status'] = 'watching'
            self._emit_state()
        except Exception as exc:
            with self._lock:
                self.busy = False
                self.error = {'code': 'auto_error', 'error': str(exc)}
                if self.auto_mode.get('enabled'):
                    self.screen = 'auto'
                    self.auto_mode['status'] = 'watching'
                    self.auto_mode['message'] = str(exc)
                else:
                    self.screen = 'select'
            self._emit_state()
            self._toast('error', str(exc))
            self._auto_stop.wait(5.0)

    # ------------------------------------------------------------------
    # Engine Events & Cancel
    # ------------------------------------------------------------------

    def _on_engine_event(self, kind: str, *args: Any) -> None:
        if kind == 'connect_stage':
            stage, detail = args
            self._emit({'type': 'connect_stage', 'stage': stage, 'detail': detail})
            return

        if kind == 'scan_probe':
            route_id, seq, rtt = args
            with self._lock:
                if self.scan:
                    for row in self.scan['routes']:
                        if row['id'] == route_id:
                            row.setdefault('probes', []).append(rtt)
                            break
            self._emit({'type': 'probe', 'route_id': route_id, 'seq': seq, 'rtt': rtt})
            return

        with self._lock:
            if not self.scan:
                return
            total_steps = 1 + max(1, self._scan_total_vpn)

            def _route(route_id: str) -> dict[str, Any] | None:
                for row in self.scan['routes']:
                    if row['id'] == route_id:
                        return row
                return None

            if kind == 'scan_begin':
                _, ip, _ = args
                self.scan['target_ip'] = ip
            elif kind == 'scan_step':
                route_id, idx, total = args
                row = _route(route_id)
                if row:
                    row['status'] = 'testing' if route_id == DIRECT else 'connecting'
                if route_id == DIRECT:
                    self.scan['phase'] = 'direct'
                    self.scan['message'] = self._msg('Measuring Direct baseline ping...', '직결(Direct) 기준 핑 측정 중...')
                    self.scan['progress'] = 0.20
                else:
                    self.scan['phase'] = 'vpn'
                    self.scan['message'] = self._msg(
                        f'Connecting {server_label(route_id)} tunnel... ({idx}/{total})',
                        f'{server_label(route_id)} 터널 검증 연결 중... ({idx}/{total})',
                    )
                    self.scan['progress'] = round(0.18 + 0.78 * (self._scan_completed_steps / total_steps), 3)
            elif kind == 'checking':
                host = args[0]
                row = _route(host)
                if row:
                    row['status'] = 'checking'
                self.scan['message'] = self._msg(
                    f'Verifying {server_label(host)} tunnel traffic...',
                    f'{server_label(host)} 터널 데이터 수신 검증 중...',
                )
                self.scan['progress'] = min(0.95, round(self.scan['progress'] + 0.04, 3))
            elif kind == 'retry':
                host = args[0]
                drv = args[1] if len(args) > 1 else 'fallback'
                row = _route(host)
                if row:
                    row['status'] = 'retrying'
                self.scan['message'] = self._msg(
                    f'Retrying {server_label(host)} with {drv} driver...',
                    f'{server_label(host)} {drv} 드라이버로 자동 재시도 중...',
                )
            elif kind == 'scan_testing':
                host = args[0]
                row = _route(host)
                if row:
                    row['status'] = 'testing'
                self.scan['message'] = self._msg(
                    f'Probing live latency via {server_label(host)}...',
                    f'{server_label(host)} 실제 게임 핑 측정 중...',
                )
                self.scan['progress'] = min(0.96, round(self.scan['progress'] + 0.05, 3))
            elif kind == 'scan_result':
                route_id, stats = args
                self._scan_completed_steps += 1
                row = _route(route_id)
                if row:
                    row['status'] = 'done'
                    row.update(_stats_dict(stats))
                self.scan['progress'] = round(0.18 + 0.78 * (self._scan_completed_steps / total_steps), 3)
            elif kind == 'scan_failed':
                route_id, msg = args
                self._scan_completed_steps += 1
                row = _route(route_id)
                if row:
                    row['status'] = 'failed'
                    row['error'] = msg
                self.scan['progress'] = round(0.18 + 0.78 * (self._scan_completed_steps / total_steps), 3)

        self._emit_state()

    def cancel_scan(self) -> dict[str, Any]:
        self._cancel.set()
        with self._lock:
            if self.auto_mode.get('enabled'):
                self._auto_stop.set()
                self.auto_mode = self._idle_auto_state()
            if self.scan and self.busy:
                self.scan['message'] = self._msg('Stopping... cleaning up open tunnel.', '중지 중... 열린 터널을 안전하게 정리합니다.')
        self._emit_state()
        return {'ok': True}

    # ------------------------------------------------------------------
    # One-Click Connect (with Automatic Failover) & Live Telemetry
    # ------------------------------------------------------------------

    def connect_optimal(self) -> dict[str, Any]:
        with self._lock:
            if not self.scan or self.scan.get('phase') != 'complete':
                return {'ok': False, 'error': self._msg('Select a server to scan routes first.', '먼저 지역을 선택해 경로를 스캔하세요.')}
            winner = self.scan.get('winner')
            if not winner:
                return {'ok': False, 'error': self._msg('No optimal route available to connect.', '연결할 수 있는 최적 경로가 없습니다.')}
            if winner == DIRECT:
                return self._start_direct_monitoring()
            fallback_hosts = [
                r['id'] for r in self.scan.get('routes', [])
                if r['id'] != DIRECT and r['status'] in ('done', 'ready') and r['id'] != winner
            ]
        return self._connect_vpn_candidates([winner] + fallback_hosts)

    def connect_server(self, host: str) -> dict[str, Any]:
        if host == DIRECT:
            return self._start_direct_monitoring()
        return self._connect_vpn_candidates([host])

    def _start_direct_monitoring(self) -> dict[str, Any]:
        with self._lock:
            if self.busy:
                return {'ok': False, 'error': self._msg('Another operation is in progress.', '다른 작업이 진행 중입니다.')}
            region_id = self.scan['region_id'] if self.scan else 'Tokyo'
            probe_target = self.scan.get('target', region_id) if self.scan else region_id
            probe_type = self.scan.get('probe_type', 'udp_gamelift') if self.scan else 'udp_gamelift'
            probe_port = self.scan.get('probe_port') if self.scan else None
            target_ip = self.scan.get('target_ip') if self.scan else None
            direct_ms = self.scan.get('direct_ms') if self.scan else None
            region_name = self.scan.get('region_name', region_id) if self.scan else region_id
            region_name_ko = self.scan.get('region_name_ko', region_id) if self.scan else region_id
            region_icon_type = self.scan.get('region_icon_type', 'flag') if self.scan else 'flag'
            region_icon_value = self.scan.get('region_icon_value', 'us') if self.scan else 'us'
            is_auto = bool(self.auto_mode.get('enabled'))

        if not target_ip:
            try:
                _pt, riot_ip = self._effective_target(region_id)
                self.engine.initialize(riot_ip)
                target_ip = self.engine.addresses.get(probe_target)
            except tunnel.RouteError as exc:
                return {'ok': False, 'error': str(exc)}
        if not target_ip:
            return {'ok': False, 'error': self._msg('Could not resolve destination IP.', '목적지 IP를 확인할 수 없습니다.')}

        with self._lock:
            self.connection = {
                'active': True,
                'mode': 'direct',
                'region_id': region_id,
                'region_name': region_name,
                'region_name_ko': region_name_ko,
                'region_icon_type': region_icon_type,
                'region_icon_value': region_icon_value,
                'target': probe_target,
                'target_ip': target_ip,
                'probe_type': probe_type,
                'probe_port': probe_port,
                'server': None,
                'tunnel_ip': None,
                'driver': 'Direct',
                'direct_baseline_ms': direct_ms,
                'connected_at': time.time(),
                'auto_mode': is_auto,
            }
            self.telemetry = None
            self.screen = 'connected'
            self.error = None

        self._start_monitor(
            probe_target,
            target_ip,
            probe_type == 'icmp' or probe_target == RIOT,
            direct_ms,
            probe_type=probe_type,
            probe_port=probe_port,
        )
        self._emit_state()
        self._toast(
            'success',
            self._msg(f'Direct route monitoring started ({region_name}).', f'{region_name_ko} 직결(Direct) 최적 경로 모니터링 시작'),
        )
        return {'ok': True}

    def _connect_vpn_candidates(self, hosts: list[str]) -> dict[str, Any]:
        login, err = self._preflight_vpn()
        if err is not None:
            with self._lock:
                self.error = err
            self._emit_state()
            return err

        with self._lock:
            if self.busy or self.connection:
                return {'ok': False, 'error': self._msg('Already connected or busy.', '이미 연결되었거나 작업 중입니다.')}
            servers_to_try = [self.servers[h] for h in hosts if h in self.servers]
            if not servers_to_try:
                return {'ok': False, 'error': self._msg('Selected VPN server not found.', '선택한 VPN 서버 정보를 찾을 수 없습니다.')}
            region_id = self.scan['region_id'] if self.scan else 'Tokyo'
            probe_target = self.scan.get('target', region_id) if self.scan else region_id
            probe_type = self.scan.get('probe_type', 'udp_gamelift') if self.scan else 'udp_gamelift'
            probe_port = self.scan.get('probe_port') if self.scan else None
            scan_target_ip = self.scan.get('target_ip') if self.scan else None
            routing_mode = self.scan.get('routing_mode', 'full') if self.scan else 'full'
            split_apps = list(self.scan.get('split_apps') or []) if self.scan else []
            direct_ms = self.scan.get('direct_ms') if self.scan else None
            region_name = self.scan.get('region_name', region_id) if self.scan else region_id
            region_name_ko = self.scan.get('region_name_ko', region_id) if self.scan else region_id
            region_icon_type = self.scan.get('region_icon_type', 'flag') if self.scan else 'flag'
            region_icon_value = self.scan.get('region_icon_value', 'us') if self.scan else 'us'
            riot_ip = self.settings.get('riot_ip', '') if region_id == RIOT else ''

            self.busy = True
            self._cancel.clear()
            self.error = None
            self.screen = 'connecting'
            if self.scan:
                self.scan['message'] = self._msg(
                    f'Connecting to {server_label(servers_to_try[0].host)}...',
                    f'{server_label(servers_to_try[0].host)} 연결 중...',
                )
        self._emit_state()

        def _worker():
            last_error: str | None = None
            connected_srv: Server | None = None
            custom_targets = {probe_target: scan_target_ip} if (scan_target_ip and probe_target not in probes.TARGETS) else None
            split_targets: dict[str, str] | None = None
            if routing_mode == 'split':
                split_targets = {}
                if scan_target_ip:
                    split_targets[probe_target] = scan_target_ip
                if split_apps:
                    try:
                        for gm in autodetect.get_process_public_endpoints(split_apps, include_web_ports=True):
                            for ep in gm.get('endpoints', []):
                                rip = ep.get('remote_ip')
                                if rip:
                                    split_targets[f'app:{rip}'] = rip
                    except Exception:
                        pass
                else:
                    # Include any currently active game's match server IP(s) in the split tunnel
                    try:
                        for gm in monitor.detect_game_connections(None):
                            for ep in gm.get('endpoints', []):
                                rip = ep.get('remote_ip')
                                rport = ep.get('remote_port')
                                if rip and rport not in (53, 80, 123, 443, 5222, 5223, 5228, 8080, 8443):
                                    split_targets[f'game:{rip}'] = rip
                    except Exception:
                        pass
                if not split_targets:
                    split_targets = None
            try:
                for idx, srv in enumerate(servers_to_try):
                    tunnel.checkpoint(self._cancel)
                    if idx > 0:
                        with self._lock:
                            if self.scan:
                                self.scan['message'] = self._msg(
                                    f'Failover: trying {server_label(srv.host)}...',
                                    f'자동 대체 연결: {server_label(srv.host)} 시도 중...',
                                )
                        self._emit_state()
                    try:
                        self.engine.connect(
                            srv,
                            login,
                            self._cancel,
                            riot=riot_ip,
                            custom_targets=custom_targets,
                            split_targets=split_targets,
                            probe_type=probe_type,
                            probe_port=probe_port,
                        )
                        connected_srv = srv
                        break
                    except (tunnel.LoginError, InterruptedError, tunnel.CleanupError):
                        raise
                    except (tunnel.RouteError, OSError) as exc:
                        last_error = str(exc)
                        continue

                if connected_srv is None:
                    raise tunnel.RouteError(last_error or self._msg('VPN connection failed.', 'VPN 연결에 실패했습니다.'))

                target_ip = self.engine.addresses.get(probe_target) or scan_target_ip
                eff_routing = 'split' if split_targets else 'full'
                with self._lock:
                    self.busy = False
                    self.connection = {
                        'active': True,
                        'mode': 'vpn',
                        'routing_mode': eff_routing,
                        'split_apps': split_apps if eff_routing == 'split' else [],
                        'region_id': region_id,
                        'region_name': region_name,
                        'region_name_ko': region_name_ko,
                        'region_icon_type': region_icon_type,
                        'region_icon_value': region_icon_value,
                        'target': probe_target,
                        'target_ip': target_ip,
                        'probe_type': probe_type,
                        'probe_port': probe_port,
                        'server': _server_dict(connected_srv),
                        'tunnel_ip': self.engine.vpn.local,
                        'driver': self.engine.driver,
                        'direct_baseline_ms': direct_ms,
                        'connected_at': time.time(),
                        'auto_mode': False,
                    }
                    self.telemetry = None
                    self.screen = 'connected'
                if target_ip:
                    self._start_monitor(
                        probe_target,
                        target_ip,
                        probe_type == 'icmp' or probe_target == RIOT,
                        direct_ms,
                        probe_type=probe_type,
                        probe_port=probe_port,
                        split_apps=split_apps if eff_routing == 'split' else None,
                    )
                self._emit_state()
                toast_msg = (
                    self._msg(
                        f'Connected to {server_label(connected_srv.host)} · Split Tunnel active',
                        f'{server_label(connected_srv.host)} 연결 완료 · 분할 터널(게임 트래픽 전용) 적용됨',
                    )
                    if eff_routing == 'split'
                    else self._msg(
                        f'Connected to {server_label(connected_srv.host)} · Full IPv4 routing active',
                        f'{server_label(connected_srv.host)} 연결 완료 · PC 전체 IPv4 라우팅 적용됨',
                    )
                )
                self._toast('success', toast_msg)

            except InterruptedError:
                with self._lock:
                    self.busy = False
                    self.screen = 'ready' if self.scan else 'select'
                self._emit_state()
            except Exception as exc:
                with self._lock:
                    self.busy = False
                    self.error = {'code': 'connect_error', 'error': str(exc)}
                    self.screen = 'ready' if self.scan else 'select'
                self._emit_state()
                self._toast('error', str(exc))

        self._worker = threading.Thread(target=_worker, name='route-connect', daemon=False)
        self._worker.start()
        return {'ok': True}

    def _start_monitor(
        self,
        target: str,
        target_ip: str,
        is_icmp: bool,
        direct_ms: float | None,
        *,
        probe_type: str | None = None,
        probe_port: int | None = None,
        split_apps: list[str] | None = None,
    ) -> None:
        self._stop_monitor()

        def _on_tick(snapshot: dict[str, Any]) -> None:
            with self._lock:
                self.telemetry = snapshot
            self._emit({'type': 'telemetry', 'telemetry': snapshot})

        def _on_dropped() -> None:
            self._handle_dropped_tunnel()

        mon = monitor.TelemetryMonitor(
            engine=self.engine,
            target=target,
            target_ip=target_ip,
            is_icmp=is_icmp,
            direct_baseline_ms=direct_ms,
            on_update=_on_tick,
            on_dropped=_on_dropped,
            probe_type=probe_type,
            probe_port=probe_port,
            split_apps=split_apps,
        )
        self._monitor = mon
        mon.start()

    def _stop_monitor(self) -> None:
        mon = self._monitor
        self._monitor = None
        if mon is not None:
            mon.stop()

    def _handle_dropped_tunnel(self) -> None:
        self._stop_shadow_optimizer(join=False)
        self._stop_monitor()
        self._auto_stop.set()
        try:
            self.engine.disconnect()
        except Exception:
            pass
        with self._lock:
            self.connection = None
            self.telemetry = None
            self.busy = False
            self.auto_mode = self._idle_auto_state()
            self.screen = 'select'
            self.error = {
                'code': 'tunnel_dropped',
                'error': self._msg(
                    'VPN tunnel dropped unexpectedly. Restored default routing.',
                    'VPN 터널이 예기치 않게 끊어져 기본 경로로 복구했습니다.',
                ),
            }
        self._emit_state()
        self._toast(
            'warning',
            self._msg(
                'VPN tunnel dropped. Restored original route safely.',
                'VPN 연결이 끊어져 원래 경로로 안전하게 복구했습니다.',
            ),
        )

    # ------------------------------------------------------------------
    # Disconnect, Navigation, Elevation, Shutdown
    # ------------------------------------------------------------------

    def disconnect(self, *, target_screen: str = 'select') -> dict[str, Any]:
        self._auto_stop.set()
        self._stop_shadow_optimizer(join=False)
        with self._lock:
            if self.busy:
                return {'ok': False, 'error': self._msg('Wait for the current operation to finish.', '작업이 끝난 뒤 연결을 해제하세요.')}
            self.auto_mode = self._idle_auto_state()
            if not self.connection and not self.engine.vpn.alive():
                self.screen = target_screen
                self._emit_state()
                return {'ok': True}
            self.busy = True
        self._emit_state()

        def _worker():
            self._stop_shadow_optimizer(join=True)
            self._stop_monitor()
            err_msg = None
            try:
                self.engine.disconnect()
            except Exception as exc:
                err_msg = str(exc)
            with self._lock:
                self.busy = False
                self.connection = None
                self.telemetry = None
                self.screen = target_screen
                if err_msg:
                    self.error = {'code': 'disconnect_error', 'error': err_msg}
            self._emit_state()
            if err_msg:
                self._toast('error', err_msg)
            else:
                self._toast(
                    'info',
                    self._msg(
                        'Disconnected and restored default network routing.',
                        '연결을 해제하고 기본 네트워크 경로로 복구했습니다.',
                    ),
                )

        self._worker = threading.Thread(target=_worker, name='route-disconnect', daemon=False)
        self._worker.start()
        return {'ok': True}

    def leave_connected(self) -> dict[str, Any]:
        """Return to the Select screen WITHOUT disconnecting the active VPN or telemetry."""
        with self._lock:
            if self.busy:
                return {'ok': False, 'error': self._msg('Wait for the current operation to finish.', '작업이 끝난 뒤 이동하세요.')}
            self.screen = 'select'
            self.error = None
        self._emit_state()
        return {'ok': True}

    def open_connected(self) -> dict[str, Any]:
        """Return to the live Connected monitoring screen when a connection is active."""
        with self._lock:
            if not self.connection:
                return {'ok': False, 'error': self._msg('No active connection.', '활성화된 연결이 없습니다.')}
            self.screen = 'connected'
            self.error = None
        self._emit_state()
        return {'ok': True}

    def back_to_select(self) -> dict[str, Any]:
        with self._lock:
            if self.busy:
                self._cancel.set()
                return {'ok': True}
            if self.connection:
                # Keep connection alive and show persistent bottom-right status dock!
                self.screen = 'select'
                self.error = None
                self._emit_state()
                return {'ok': True}
            self._auto_stop.set()
            self.auto_mode = self._idle_auto_state()
            self.screen = 'select'
            self.error = None
        self._emit_state()
        return {'ok': True}

    def elevate(self) -> dict[str, Any]:
        if not tunnel.WINDOWS:
            return {'ok': False, 'error': self._msg('Auto-elevation is only supported on Windows.', 'Windows에서만 자동 권한 상승을 지원합니다.')}
        with self._lock:
            if self.busy or self.connection:
                return {'ok': False, 'error': self._msg('Finish the current operation first.', '현재 작업을 마친 뒤 다시 시도하세요.')}
        if getattr(sys, 'frozen', False):
            exe = sys.executable
            params = None
            cwd = str(Path(exe).parent)
        else:
            exe = sys.executable
            script = str(Path(__file__).resolve().parents[1] / 'main.py')
            params = f'"{script}"'
            cwd = str(Path(__file__).resolve().parents[2])
        rc = ctypes.windll.shell32.ShellExecuteW(None, 'runas', exe, params, cwd, 1)
        if rc > 32:
            return {'ok': True, 'should_exit': True}
        return {'ok': False, 'error': self._msg('Administrator elevation was cancelled.', '관리자 권한 요청이 취소되었습니다.')}

    def shutdown(self) -> None:
        """Clean synchronous teardown called before the desktop window exits."""
        self._auto_stop.set()
        self._auto_wake.set()
        self._cancel.set()
        self._fleet_cancel.set()
        self._stop_shadow_optimizer(join=True)
        self._stop_monitor()
        worker = self._worker
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=8.0)
        auto_t = self._auto_thread
        if auto_t is not None and auto_t.is_alive() and auto_t is not threading.current_thread():
            auto_t.join(timeout=3.0)
        try:
            self.engine.disconnect()
        except Exception:
            try:
                self.engine.vpn.stop()
            except Exception:
                pass
        try:
            import game_framework as gf
            gf.stop_default_sniffer()
        except Exception:
            pass
