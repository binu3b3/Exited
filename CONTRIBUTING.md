# Contributing to Exited

Use the [Windows development setup](README.md#technical-details). The unit tests and WebView2 smoke test use synthetic login data and need neither administrator privileges nor a NordVPN account. Run both before submitting a change. Test UI copy in English and Korean.

For bugs, include the release tag, Windows build, OpenVPN Community version, routing mode, and expected and actual behavior. Use fictional destinations and remove account data, command lines and network identifiers. Use [private reporting](SECURITY.md) for security issues.

Keep pull requests focused. Add a regression test for behavior changes. Don't commit credentials, build output, third-party executables or captured game data. Contributions are under the [MIT license](LICENSE).

## Packaging

From the repository root, run `.\.venv\Scripts\python.exe scripts\build_release.py` on Windows x64 with the development dependencies installed. The script runs unit tests, builds the folder distribution and writes a ZIP and `SHA256SUMS.txt` to `releases/`. Run `tests\smoke_ui.py` separately on an interactive Windows desktop. For a release, build from a clean checkout, test the extracted archive, and publish only that ZIP and checksum file from the matching tag. Never attach the entire local output directory.
