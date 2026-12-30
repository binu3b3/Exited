# Third-party software

The MIT license in `LICENSE` covers Exited's own code. Other components retain their respective licenses.

- [Geist and Geist Mono](https://github.com/vercel/geist-font) by the Geist project authors: SIL Open Font License 1.1, `licenses/Geist.txt`.
- [flag-icons](https://github.com/lipis/flag-icons) by Panayiotis Lipiridis: MIT, `licenses/flag-icons.txt`.
- [Microsoft WebView2 SDK](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3856.49) components distributed with pywebview: `licenses/WebView2-LICENSE.txt` and `licenses/WebView2-NOTICE.txt`.
- [proxy_tools](https://github.com/jtushman/proxy_tools): `licenses/proxy-tools.txt`.
- [OpenVPN Community 2.6.22](https://openvpn.net/community/) (including OpenSSL 3.6.3, LZO, and pkcs11-helper) bundled in Windows standalone packages: GNU General Public License v2 / respective component licenses, `licenses/OpenVPN.txt`. Official source code is available at `https://github.com/OpenVPN/openvpn` and `https://swupdate.openvpn.org/community/releases/`.
- [Wintun 0.14.1](https://www.wintun.net/) by WireGuard LLC (WHQL-signed `wintun.dll`) bundled in Windows standalone packages: GNU General Public License v2, `licenses/Wintun.txt`. Official source code is available at `https://git.zx2c4.com/wintun/`.
- In-app Nord Account walkthrough illustrations in `src/ui/guide/` use manual-setup reference screenshots from [NordVPN Support](https://support.nordvpn.com/hc/en-us/articles/19685514639633) (NordVPN / Nord Security).
- Native preview packages use [Tauri v2](https://tauri.app/) and Rust crates. See `licenses/rust/crates.txt` and the accompanying license files in the native ZIP. WebView2 is provided by Windows.
- Legacy Python Windows packages include Python, pywebview, psutil, Python.NET and their runtime dependencies. The build collects license files from the Python installation and installed distributions into `licenses/`. PyInstaller's bootloader is distributed under its license with the bootloader exception.

The Microsoft Edge WebView2 Runtime is installed separately on Windows. Exited is independent of NordVPN, OpenVPN, WireGuard, Microsoft, AWS, and the game publishers. Product and game names identify compatible services and applications only.
