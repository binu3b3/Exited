# Exited for Windows — Native Rust Build

Exited v0.3 runs a native Rust/Tauri v2 backend and the local `src/ui` assets in Edge WebView2. There is no Python, .NET host, Node server or Python sidecar at runtime. Do not run multiple Exited clients at once.

## Run

Extract the entire ZIP to a fresh folder that other users cannot modify. Keep `openvpn/` beside `Exited.exe`. The release executable requests administrator access for Wintun and Windows routing. Windows x64, WebView2 and NordVPN service credentials are required. Existing `%LOCALAPPDATA%\RoutePilot\credentials.dat` (Windows DPAPI) and `routes.json` are shared with v0.2. Changes, including credential removal, affect both versions.

- **Select a card** to connect immediately. Templates default to full IPv4 routing. In Edit, choose split routing and optionally select apps. A backup check can start 15 seconds after a manual connection. Switching to a suggested route requires confirmation and interrupts the current connection.
- **Shift+click** or **Shift+Enter** a card to compare Direct and up to three candidates before connecting. Verification temporarily routes only the probe destination through each tunnel. Pick a row or the main action to connect. Esc cancels.
- **Auto Mode** watches for a game or the application you choose. Detection uses local process, socket and game-log metadata, and brief samples of local IPv4 UDP traffic. It can miss traffic or identify a relay instead of the final game server. Tests use a split route, not a system-wide VPN. For Valve SDR, verification requires an idle sibling in the same documented POP and at least 5 ms improvement; a direct relay at or below 18 ms stays direct. Relay and regional AWS probe RTTs are not scoreboard ping.
- **Back** keeps the connection alive. Use the bottom dock to reopen the dashboard. **Disconnect** or closing Exited stops the owned tunnel. Split routes are destination-based Windows `/32` routes, not process isolation. Other apps connecting to the same IP can be affected, including during tests. There is no kill switch or guarantee of IPv6 or DNS coverage.

The app contacts GitHub Releases and the NordVPN server catalog on startup. It fetches profiles from `downloads.nordcdn.com` and the public Valve directory from `api.steampowered.com` as needed. For unknown game/custom destination locations it can look up reverse DNS and send the destination IP to `ipwho.is` as in v0.2. No automatic installation of updates.

## Build from the repository

Install current stable Rust for `x86_64-pc-windows-msvc`, Visual Studio C++ Build Tools, Windows SDK and WebView2. No Tauri CLI or frontend dev server is required. In PowerShell:

```powershell
cargo test --locked --manifest-path src-tauri/Cargo.toml
cargo run --locked --manifest-path src-tauri/Cargo.toml
# Optional read-only check with a prepared vendor/openvpn folder: public server catalog + profile
cargo test --locked --manifest-path src-tauri/Cargo.toml public_profile_works -- --ignored
# Python 3.12 standard library is used only to assemble and verify the portable ZIP
py -3.12 scripts/build_native.py
```

Debug builds run without UAC and look in `vendor/openvpn/` if no adjacent runtime exists. The packaging script prepares the pinned runtime using the existing release helper if missing. It writes a separate ZIP and digest under `releases/`. Do not distribute `target/release/exited.exe` alone. The native CI checks and offline tests do not authenticate to a VPN, create adapters or change routes. Check live authentication, routing, disconnect/recovery and real matches in an isolated Windows test session before publishing.
