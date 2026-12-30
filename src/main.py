"""Exited desktop shell for Windows WebView2."""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from typing import Any

# Ensure src/core is importable when running `python src/main.py` directly.
_SRC_DIR = Path(__file__).resolve().parent
_CORE_DIR = _SRC_DIR / 'core'
if _CORE_DIR.is_dir() and str(_CORE_DIR) not in sys.path:
    sys.path.insert(0, str(_CORE_DIR))

import webview

from controller import RoutePilotController
import tunnel


def _ui_index_path() -> Path:
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        return Path(meipass) / 'ui' / 'index.html'
    return _SRC_DIR / 'ui' / 'index.html'


def _icon_path() -> Path:
    meipass = getattr(sys, '_MEIPASS', None)
    return (Path(meipass) if meipass else _SRC_DIR.parent / 'assets') / 'exited.ico'


class DesktopBridge:
    """Thin JS-callable facade delegating 1:1 to RoutePilotController."""

    def __init__(self, controller: RoutePilotController):
        self._ctrl = controller
        self._window: webview.Window | None = None
        self._closing = False

    def attach(self, window: webview.Window) -> None:
        self._window = window

    def get_state(self) -> dict[str, Any]:
        return self._ctrl.get_state()

    def save_credentials(self, username: str, password: str) -> dict[str, Any]:
        return self._ctrl.save_credentials(username, password)

    def delete_credentials(self) -> dict[str, Any]:
        return self._ctrl.delete_credentials()

    def open_nord_manual_url(self) -> dict[str, Any]:
        return self._ctrl.open_nord_manual_url()

    def check_for_updates(self) -> dict[str, Any]:
        return self._ctrl.check_for_updates()

    def open_update_url(self) -> dict[str, Any]:
        return self._ctrl.open_update_url()

    def refresh_catalog(self) -> dict[str, Any]:
        return self._ctrl.refresh_catalog()

    def refresh_fleet(self) -> dict[str, Any]:
        return self._ctrl.refresh_fleet()

    def search_servers(self, query: str = '', limit: int = 60) -> list[dict[str, Any]]:
        return self._ctrl.search_servers(query, limit)

    def update_settings(
        self,
        scan_mode: str = 'verify',
        riot_ip: str = '',
        custom_hosts: list[str] | None = None,
    ) -> dict[str, Any]:
        return self._ctrl.update_settings(scan_mode, riot_ip, custom_hosts)

    def set_locale(self, lang: str) -> dict[str, Any]:
        return self._ctrl.set_locale(lang)

    def save_region(self, region_data: dict[str, Any]) -> dict[str, Any]:
        return self._ctrl.save_region(region_data)

    def delete_region(self, region_id: str) -> dict[str, Any]:
        return self._ctrl.delete_region(region_id)

    def reset_regions(self) -> dict[str, Any]:
        return self._ctrl.reset_regions()

    def start_auto_mode(self) -> dict[str, Any]:
        return self._ctrl.start_auto_mode()

    def stop_auto_mode(self) -> dict[str, Any]:
        return self._ctrl.stop_auto_mode()

    def list_applications(self) -> list[dict[str, Any]]:
        return self._ctrl.list_applications()

    def set_auto_target_app(self, process_name: str | None = None) -> dict[str, Any]:
        return self._ctrl.set_auto_target_app(process_name)

    def browse_application(self) -> dict[str, Any]:
        if self._window is None:
            return {'ok': False}
        try:
            dlg_type = getattr(webview, 'FileDialog', None)
            mode = dlg_type.OPEN if dlg_type is not None else webview.OPEN_DIALOG
            picked = self._window.create_file_dialog(
                mode,
                allow_multiple=False,
                file_types=('Applications (*.exe)', 'All files (*.*)'),
            )
            if not picked:
                return {'ok': False}
            first = picked[0] if isinstance(picked, (list, tuple)) else str(picked)
            name = Path(first).name
            if not name:
                return {'ok': False}
            return {'ok': True, 'process': name, 'path': str(first)}
        except Exception:
            return {'ok': False}

    def start_scan(
        self,
        region_id: str,
        mode: str | None = None,
        force_rescan: bool = False,
    ) -> dict[str, Any]:
        return self._ctrl.start_scan(region_id, mode=mode, force_rescan=force_rescan)

    def fast_connect(
        self,
        region_id: str,
        force_rescan: bool = False,
    ) -> dict[str, Any]:
        return self._ctrl.fast_connect(region_id, force_rescan=force_rescan)

    def switch_server(self, host: str) -> dict[str, Any]:
        return self._ctrl.switch_server(host)

    def dismiss_better_route(self) -> dict[str, Any]:
        return self._ctrl.dismiss_better_route()

    def cancel_scan(self) -> dict[str, Any]:
        return self._ctrl.cancel_scan()

    def connect_optimal(self) -> dict[str, Any]:
        return self._ctrl.connect_optimal()

    def connect_server(self, host: str) -> dict[str, Any]:
        return self._ctrl.connect_server(host)

    def disconnect(self) -> dict[str, Any]:
        return self._ctrl.disconnect()

    def leave_connected(self) -> dict[str, Any]:
        return self._ctrl.leave_connected()

    def open_connected(self) -> dict[str, Any]:
        return self._ctrl.open_connected()

    def back_to_select(self) -> dict[str, Any]:
        return self._ctrl.back_to_select()

    def elevate(self) -> dict[str, Any]:
        res = self._ctrl.elevate()
        if res.get('ok') and res.get('should_exit') and self._window is not None:
            threading.Thread(target=self._close_after_elevate, daemon=True).start()
        return res

    def _close_after_elevate(self) -> None:
        self._closing = True
        self._ctrl.shutdown()
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                pass

    def window_minimize(self) -> dict[str, Any]:
        if self._window is not None:
            self._window.minimize()
        return {'ok': True}

    def window_close(self) -> dict[str, Any]:
        if self._closing:
            return {'ok': True}
        self._closing = True
        def _teardown():
            self._ctrl.shutdown()
            if self._window is not None:
                try:
                    self._window.destroy()
                except Exception:
                    pass
        threading.Thread(target=_teardown, name='window-close', daemon=True).start()
        return {'ok': True}


def _maybe_auto_elevate() -> bool:
    """Relaunch elevated on Windows by default so users never need manual Admin restart."""
    if not tunnel.WINDOWS or tunnel.elevated():
        return False
    if '--no-elevate' in sys.argv or os.environ.get('EXITED_NO_ELEVATE') == '1':
        return False
    extra_args = [a for a in sys.argv[1:] if a != '--no-elevate']
    if getattr(sys, 'frozen', False):
        exe = sys.executable
        params = subprocess.list2cmdline([*extra_args, '--no-elevate'])
        cwd = str(Path(exe).parent)
    else:
        exe = sys.executable
        script = str(Path(__file__).resolve())
        params = subprocess.list2cmdline([script, *extra_args, '--no-elevate'])
        cwd = str(_SRC_DIR.parent)
    try:
        rc = ctypes.windll.shell32.ShellExecuteW(None, 'runas', exe, params, cwd, 1)
    except Exception:
        return False
    return bool(rc and rc > 32)


def main() -> None:
    if _maybe_auto_elevate():
        return
    if tunnel.WINDOWS:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    page_loaded = threading.Event()
    window_ref: list[webview.Window] = []

    def emit_to_ui(event: dict[str, Any]) -> None:
        if not page_loaded.is_set() or not window_ref:
            return
        payload = json.dumps(event, ensure_ascii=False)
        js = f'(window.ExitedBridge || window.RoutePilotBridge) && (window.ExitedBridge || window.RoutePilotBridge).onEvent({payload});'
        try:
            window_ref[0].evaluate_js(js)
        except Exception:
            pass

    ctrl = RoutePilotController(emit=emit_to_ui, auto_refresh_catalog=True)
    bridge = DesktopBridge(ctrl)

    ui_index = _ui_index_path()
    window = webview.create_window(
        'Exited',
        url=ui_index.as_uri(),
        js_api=bridge,
        width=524,
        height=860,
        resizable=False,
        frameless=True,
        easy_drag=False,
        background_color='#000000',
    )
    window_ref.append(window)
    bridge.attach(window)

    def on_loaded():
        page_loaded.set()
        emit_to_ui({'type': 'state', 'state': ctrl.get_state()})

    def on_closing():
        ctrl.shutdown()
        return True

    window.events.loaded += on_loaded
    window.events.closing += on_closing

    icon_path = _icon_path()
    gui = 'edgechromium' if tunnel.WINDOWS else None
    try:
        webview.start(
            gui=gui,
            icon=str(icon_path) if icon_path.exists() else None,
        )
    finally:
        ctrl.shutdown()


if __name__ == '__main__':
    main()
