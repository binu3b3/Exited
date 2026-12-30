# Contributing to Exited

Use the [Windows development setup](README.md#technical-details). Verify UI copy in English and Korean and run `node --check src/ui/app.js` before submitting a change.

For bugs, include the release tag, Windows build, OpenVPN Community version, routing mode, and expected and actual behavior. Use fictional destinations and remove account data, command lines and network identifiers. Use [private reporting](SECURITY.md) for security issues.

Keep pull requests focused. Don't commit credentials, test files, build output, third-party executables or captured game data. Contributions are under the [MIT license](LICENSE).

## Packaging

From the repository root, run `.\.venv\Scripts\python.exe -X utf8 scripts\build_release.py` on Windows x64 with the development dependencies installed. The script builds the folder distribution and writes a ZIP and `SHA256SUMS.txt` to `releases/`. For a release, build from a clean checkout, test the extracted archive, and publish only that ZIP and checksum file from the matching tag. Never attach the entire local output directory.
