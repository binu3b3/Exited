# Security policy

Please [report a vulnerability privately](https://github.com/binu3b3/Exited/security/advisories/new). Do not post security details in public issues. Include the release tag or commit, Windows and OpenVPN versions, steps to reproduce with synthetic data, and the impact. Only the latest stable release receives fixes.

Never send service credentials, `credentials.dat`, `routes.json`, OpenVPN profiles, raw game logs, process command lines, or unredacted screenshots. If you exposed credentials, reset them through Nord Account. Deleting the local copy does not revoke them.

## Limits

- Exited optimizes IPv4 routes. It has no kill switch and does not guarantee DNS or IPv6 traffic uses the VPN. A connection failure can send traffic over your normal network.
- Split routing applies to destinations across Windows, not to isolated processes. Auto Mode is experimental.
- The app runs privileged code with bundled OpenVPN and Wintun binaries. Use the official release, compare its SHA-256 against the published digest and extract it into a fresh directory other users cannot modify. Never mix in files from another release. Keep Windows and WebView2 updated.
- Windows DPAPI protects credentials at rest for the current user. It cannot protect against malware running as that user or an administrator.
