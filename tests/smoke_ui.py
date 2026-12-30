"""End-to-end smoke test of Exited in Edge WebView2."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[1]
for _p in (_ROOT / 'src' / 'core', _ROOT / 'src'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import webview

from catalog import Server
from controller import RoutePilotController
import main as app_main
import vault


def main() -> None:
    tmp = tempfile.TemporaryDirectory()
    settings_path = Path(tmp.name) / 'routes.json'
    results: dict[str, object] = {}

    with patch('controller.vault.read', return_value=vault.Login('smoke', 'pass')), \
         patch('controller.autodetect.detect_os_locale', return_value=('en', False)):
        ctrl = RoutePilotController(
            settings_path=settings_path,
            auto_refresh_catalog=False,
            auto_warm_fleet=False,
        )
        ctrl.servers = {
            'jp1285.nordvpn.com': Server('jp1285.nordvpn.com', '187.15.136.35', 'Tokyo', 12),
        }
        ctrl.catalog_status = 'ready'
        bridge = app_main.DesktopBridge(ctrl)

        ui_index = _ROOT / 'src' / 'ui' / 'index.html'
        win = webview.create_window(
            'Exited Smoke',
            url=ui_index.as_uri(),
            js_api=bridge,
            width=524,
            height=860,
            resizable=False,
            frameless=True,
            easy_drag=False,
            background_color='#000000',
        )
        bridge.attach(win)

        def push_event(evt: dict) -> None:
            payload = json.dumps(evt, ensure_ascii=False)
            win.evaluate_js(
                f'(window.ExitedBridge || window.RoutePilotBridge).onEvent({payload});'
            )

        def verify():
            for _ in range(30):
                time.sleep(0.2)
                if win.evaluate_js("Boolean(document.querySelector('#s-alert'))"):
                    break
            try:
                # 1. Select screen checks
                base = win.evaluate_js("""(() => {
                    const f = document.querySelector('.city .flag');
                    const r = f ? f.getBoundingClientRect() : {width: 0, height: 0};
                    return {
                        title: document.title,
                        titlebar: document.querySelector('.tb-l').innerText.trim(),
                        remoteAssets: performance.getEntriesByType('resource').filter(r => /^https?:/.test(r.name)).length,
                        hasExitedBridge: Boolean(window.ExitedBridge),
                        hasAliasBridge: window.ExitedBridge === window.RoutePilotBridge,
                        screen: document.querySelector('.screen')?.dataset?.screen || 'none',
                        cities: document.querySelectorAll('.city:not(.city-add)').length,
                        add_card: Boolean(document.querySelector('#btn-add-ip')),
                        auto_card: Boolean(document.querySelector('#btn-auto')),
                        s_title: document.querySelector('.s-title')?.textContent || '',
                        alert_disp: getComputedStyle(document.querySelector('#s-alert')).display,
                        flag_rect: {w: Math.round(r.width), h: Math.round(r.height)},
                        lang_btn_present: Boolean(document.querySelector('#tb-lang')),
                        mode_toggle: Boolean(document.querySelector('.mode')),
                    };
                })()""")
                results['select'] = base

                # 2. Custom server modal: Split Tunnel reveals Target Applications selector
                win.evaluate_js("document.querySelector('#btn-add-ip')?.click();")
                time.sleep(0.25)
                win.evaluate_js("document.querySelector('#m-route-pills button[data-r=\"split\"]')?.click();")
                time.sleep(0.15)
                modal_check = win.evaluate_js("""(() => ({
                    splitFieldHidden: document.querySelector('#m-split-apps-field')?.hidden,
                    hasPickBtn: Boolean(document.querySelector('#m-app-pick')),
                }))()""")
                win.evaluate_js("document.querySelector('#m-cancel')?.click();")
                results['modal_split'] = modal_check

                # 3. Auto Mode: listening UI, fallback link, locating -> located, target_app chip
                st = ctrl.get_state()
                st['is_korean_os'] = True
                st['locale'] = 'en'
                st['screen'] = 'auto'
                st['auto_mode'] = {
                    'enabled': True, 'status': 'watching', 'game_detected': False,
                    'target_app': None, 'lobby_game': None, 'match': None, 'geo': None, 'message': '',
                }
                push_event({'type': 'state', 'state': st})
                time.sleep(0.3)
                auto_wait = win.evaluate_js("""(() => ({
                    detect: document.querySelector('#detect')?.textContent,
                    fallbackText: document.querySelector('#auto-fallback')?.textContent?.trim(),
                    fallbackHidden: document.querySelector('#auto-fallback')?.hidden,
                    chipHidden: document.querySelector('#auto-app-chip')?.hidden,
                }))()""")

                st['auto_mode'] = {
                    'enabled': True, 'status': 'locating', 'game_detected': True,
                    'target_app': 'MyGame.exe', 'lobby_game': 'MyGame',
                    'match': {'remote_ip': '192.0.2.45', 'remote_port': 7447, 'proto': 'UDP'},
                    'geo': None, 'message': '',
                }
                push_event({'type': 'state', 'state': st})
                time.sleep(0.25)
                auto_app = win.evaluate_js("""(() => ({
                    detect: document.querySelector('#detect')?.textContent,
                    chipHidden: document.querySelector('#auto-app-chip')?.hidden,
                    chipText: document.querySelector('#auto-app-name')?.textContent,
                    d0: document.querySelector('#detail-0')?.textContent,
                    d1: document.querySelector('#detail-1')?.textContent,
                }))()""")

                st['auto_mode']['geo'] = {'city': 'Chicago', 'country': 'US'}
                push_event({'type': 'state', 'state': st})
                time.sleep(0.2)
                auto_located = win.evaluate_js("""(() => ({
                    detect: document.querySelector('#detect')?.textContent,
                    d1: document.querySelector('#detail-1')?.textContent,
                    phase: document.querySelector('.screen')?.dataset?.phase,
                }))()""")
                results['auto'] = {
                    'wait': auto_wait,
                    'app': auto_app,
                    'located': auto_located,
                }

                # 4. Connected Direct (server=None, no savings %, no Load, unnamed game fallback)
                st['locale'] = 'en'
                st['screen'] = 'connected'
                st['auto_mode'] = {'enabled': False, 'status': 'idle', 'game_detected': False, 'target_app': None, 'lobby_game': None, 'match': None, 'geo': None, 'message': ''}
                st['connection'] = {
                    'active': True, 'mode': 'direct', 'region_id': 'Chicago',
                    'region_name': 'Chicago', 'region_name_ko': '시카고',
                    'region_icon_type': 'flag', 'region_icon_value': 'us',
                    'target': 'Chicago', 'target_ip': '192.0.2.45',
                    'server': None, 'tunnel_ip': None, 'driver': 'Direct',
                    'direct_baseline_ms': 47.0, 'auto_mode': True,
                }
                st['telemetry'] = None
                push_event({'type': 'state', 'state': st})
                time.sleep(0.25)
                direct_unmeasured = win.evaluate_js("""(() => ({
                    cur: document.querySelector('#cur')?.textContent,
                    tl: document.querySelector('#tl')?.textContent,
                    trx: document.querySelector('#trx')?.textContent,
                    sb: document.querySelector('#sb')?.textContent,
                    dir_cmp: document.querySelector('#dir-cmp')?.textContent,
                    session_text: document.querySelector('.session')?.textContent,
                }))()""")

                push_event({'type': 'telemetry', 'telemetry': {
                    'uptime_sec': 5, 'current_ms': 46.2, 'min_ms': 45.8, 'avg_ms': 46.2,
                    'p95_ms': 46.9, 'jitter_ms': 0.0, 'loss_pct': 0.0, 'sent': 5, 'received': 5,
                    'rx_kbps': 0.0, 'tx_kbps': 0.0, 'total_mb': 0.0, 'routed': True,
                    'history': [{'t': 0, 'ping': 46.0, 'lost': 0, 'jitter': 0.0, 'rx': 0.0, 'tx': 0.0}],
                    'games': [{'game': '', 'endpoints': [{'remote_ip': '192.0.2.45', 'remote_port': 7447, 'proto': 'UDP', 'routed_via_vpn': False}]}],
                }})
                time.sleep(0.2)
                direct_measured = win.evaluate_js("""(() => ({
                    tl: document.querySelector('#tl')?.textContent,
                    trx: document.querySelector('#trx')?.textContent,
                    gn: document.querySelector('#gn')?.textContent,
                    svd: document.querySelector('#svd')?.textContent,
                }))()""")
                results['direct'] = {'unmeasured': direct_unmeasured, 'measured': direct_measured}

                # 5. Connected VPN slower than baseline
                st['connection'] = {
                    'active': True, 'mode': 'vpn', 'routing_mode': 'split', 'region_id': 'Tokyo',
                    'region_name': 'Tokyo', 'region_name_ko': '도쿄',
                    'region_icon_type': 'flag', 'region_icon_value': 'jp',
                    'target': 'Tokyo', 'target_ip': '15.181.181.182',
                    'server': {'host': 'jp1285.nordvpn.com', 'label': 'JP1285', 'city': 'Tokyo', 'ip': '187.15.136.35', 'load': 14},
                    'tunnel_ip': '10.8.0.2', 'driver': 'WINTUN',
                    'direct_baseline_ms': 80.0, 'auto_mode': False,
                }
                push_event({'type': 'state', 'state': st})
                time.sleep(0.25)
                push_event({'type': 'telemetry', 'telemetry': {
                    'uptime_sec': 10, 'current_ms': 96.0, 'min_ms': 94.0, 'avg_ms': 95.5,
                    'p95_ms': 96.5, 'jitter_ms': 1.2, 'loss_pct': 0.0, 'sent': 10, 'received': 10,
                    'rx_kbps': 24.0, 'tx_kbps': 12.0, 'total_mb': 0.4, 'routed': True,
                    'history': [{'t': 0, 'ping': 96.0, 'lost': 0, 'jitter': 1.2, 'rx': 24.0, 'tx': 12.0}],
                    'games': [],
                }})
                time.sleep(0.2)
                vpn_slower = win.evaluate_js("""(() => ({
                    svd: document.querySelector('#svd')?.textContent,
                    svd_cls: document.querySelector('#svd')?.className,
                    dir_cmp: document.querySelector('#dir-cmp')?.textContent,
                    session_text: document.querySelector('.session')?.textContent,
                    banner_hidden_before: document.querySelector('#better-banner')?.hidden,
                }))()""")
                results['vpn_slower'] = vpn_slower

                # 6. One-Click Better-Route Banner updates live without remounting charts
                st['better_route'] = {
                    'host': 'jp1245.nordvpn.com', 'label': 'JP1245', 'city': 'Tokyo',
                    'ip': '187.15.134.20', 'load': 10, 'ms': 68.0, 'current_ms': 96.0,
                    'saved_ms': 28.0, 'saved_pct': 29.2, 'loss_pct': 0.0,
                }
                st['shadow_status'] = 'found'
                push_event({'type': 'state', 'state': st})
                time.sleep(0.2)
                banner_shown = win.evaluate_js("""(() => ({
                    hidden: document.querySelector('#better-banner')?.hidden,
                    sub: document.querySelector('#bb-sub')?.textContent,
                    hasSwitch: Boolean(document.querySelector('#btn-switch-route')),
                    curStillMeasured: document.querySelector('#cur')?.textContent,
                }))()""")
                results['better_banner'] = banner_shown
            finally:
                ctrl.shutdown()
                win.destroy()

        threading.Thread(target=verify, daemon=True).start()
        webview.start(gui='edgechromium')

    tmp.cleanup()
    print('SMOKE:', json.dumps(results, ensure_ascii=False))
    sel = results['select']
    assert sel['title'] == sel['titlebar'] == 'Exited', sel
    assert sel['remoteAssets'] == 0, sel
    assert sel['hasExitedBridge'] and sel['hasAliasBridge'], sel
    assert sel['screen'] == 'select', sel
    assert sel['cities'] == 12, sel
    assert sel['add_card'] and sel['auto_card'], sel
    assert sel['s_title'] == 'Select game server', sel
    assert sel['alert_disp'] == 'none', sel
    assert sel['flag_rect']['w'] > sel['flag_rect']['h'], sel
    assert sel['lang_btn_present'] is False, sel
    assert sel['mode_toggle'] is False, sel

    ms = results['modal_split']
    assert ms['splitFieldHidden'] is False and ms['hasPickBtn'] is True, ms

    auto = results['auto']
    assert 'Game not detected?' in auto['wait']['fallbackText'], auto
    assert 'Choose application.' in auto['wait']['fallbackText'], auto
    assert auto['wait']['fallbackHidden'] is False, auto
    assert auto['app']['chipHidden'] is False, auto
    assert 'MyGame.exe' in auto['app']['chipText'], auto
    assert auto['app']['d0'] == '192.0.2.45:7447 UDP', auto
    assert auto['located']['d1'] == 'Chicago, US', auto
    assert auto['located']['phase'] == 'located', auto

    direct = results['direct']
    assert direct['unmeasured']['cur'] == '—', direct
    assert direct['unmeasured']['tl'] == '—', direct
    assert 'Load' not in direct['unmeasured']['session_text'], direct
    assert direct['measured']['tl'] == '0.0', direct
    assert 'Game detected' in direct['measured']['gn'], direct

    vpn = results['vpn_slower']
    assert vpn['svd'].startswith('+'), vpn
    assert 'slower' in vpn['svd_cls'], vpn
    assert 'faster' not in vpn['dir_cmp'] and 'slower' in vpn['dir_cmp'], vpn
    assert '14%' in vpn['session_text'], vpn
    assert vpn['banner_hidden_before'] is True, vpn

    bb = results['better_banner']
    assert bb['hidden'] is False, bb
    assert 'JP1245' in bb['sub'] and '68.0' in bb['sub'], bb
    assert bb['hasSwitch'] is True, bb
    assert bb['curStillMeasured'] != '—', bb
    print('Exited Edge WebView2 smoke test OK')


if __name__ == '__main__':
    main()
