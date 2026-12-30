# WebView2 bridge

`src/main.py` defines `DesktopBridge`, the JavaScript API exposed by pywebview. The client loads local files only. Do not navigate this privileged window to external pages or log bridge arguments. Keep credentials out of snapshots and events.

After `pywebviewready`, call `await window.pywebview.api.get_state()` for the initial snapshot. `window.ExitedBridge.onEvent(event)` receives updates. A method returning `{ok: true}` can mean that a worker started. Use subsequent state events to determine whether it connected.

| Action | Bridge methods | Observable state |
| --- | --- | --- |
| Onboarding | `save_credentials`, `delete_credentials`, `open_nord_manual_url` | `has_credentials` means saved, not authenticated. |
| Regions | `save_region`, `delete_region`, `reset_regions` | `regions` contains presets and custom destinations. |
| Manual connection | `fast_connect`, `cancel_scan`, `disconnect` | `connecting` precedes `connected`. A failure returns an error. |
| Comparison | `start_scan`, `connect_optimal`, `connect_server` | `scan` holds progress, available routes and winner. |
| Auto Mode | `start_auto_mode`, `set_auto_target_app`, `stop_auto_mode` | `auto_mode` distinguishes waiting, detection and location resolution. |
| Dashboard | `leave_connected`, `open_connected`, `switch_server`, `dismiss_better_route` | `connection` remains active when viewing the selection screen. |

`state` events carry a snapshot, `telemetry` events refresh plots and `toast` events carry short messages. See `tests/smoke_ui.py` for synthetic examples that exercise the actual local UI in WebView2.
