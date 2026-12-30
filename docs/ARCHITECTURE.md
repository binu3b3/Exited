# Exited architecture

`src/main.py` hosts the local `src/ui/` files in Edge WebView2. Its `DesktopBridge` delegates to `RoutePilotController` in `src/core/controller.py`. The internal name and `%LOCALAPPDATA%\RoutePilot` path preserve existing settings.

## Connection lifecycle

1. `catalog.py` fetches the NordVPN server catalog. `scanner.py` groups online OpenVPN UDP entries by IPv4 `/24`, measures representative servers and refines candidates for the selected destination. The catalog and measurements stay in memory.
2. A region card invokes `fast_connect`. The controller measures a Direct baseline and attempts the leading VPN candidate with fallback candidates. This is different from `start_scan`, which collects comparative measurements and returns a ranked result.
3. `engine.py` orchestrates `tunnel.py`. Only a system OpenVPN Community installation under the machine's Program Files directory is considered. The driver plan depends on available adapters and driver support. Exited does not install a driver.
4. `monitor.py` samples latency, adapter traffic and routing. Split routing adds IPv4 host routes for detected destinations, not per-process firewall rules. A separate temporary probe tunnel requires Wintun support. A better route is a suggestion, not an instruction to reconnect.
5. Disconnect or shutdown stops monitoring and background probes, clears dynamic routes and signals the owned OpenVPN process. There is no kill switch. Restoration after a forced exit is not guaranteed.

[Auto Mode](GAME_FRAMEWORK.md) uses game-specific and generic signals. Match and custom addresses share the same geolocation resolver. It checks known networks and reverse DNS before querying ipwho.is over HTTPS.

## Credentials and tunnel control

`vault.py` uses Windows user-scoped DPAPI. `tunnel.py` validates the chosen hostname, IP and downloaded profile, then builds a restricted configuration instead of executing arbitrary profile directives. The child receives credentials over stdin with `--auth-nocache`. Before releasing the management hold, Exited verifies that the loopback peer belongs to that child process. Errors do not trigger a system-wide OpenVPN shutdown.
