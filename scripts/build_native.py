"""Test and package the native Rust/Tauri Windows release. Python is a build tool only."""
from hashlib import sha256
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

from build_release import OUT, ROOT, prepare_openvpn

NATIVE = ROOT / 'src-tauri'
CARGO = shutil.which('cargo') or str(Path.home() / '.cargo/bin/cargo.exe')
# Only ship the pinned x64 files, never other files found in a vendor directory.
RUNTIME = {
    'openvpn.exe': '50abb4c0c450235e7414e7ffab1fadac9b2743e0b1be4ecaf6e5fd35ad6d3a21',
    'libcrypto-3-x64.dll': 'dd3f27b0aab3f78982bc6e871a77a58aa8bcbcc009873dd822b1ec4a05024a0f',
    'libssl-3-x64.dll': 'e05f72829416eec9574ede16983860ac397b301b3d2b05c7322c1da778c5aa96',
    'libpkcs11-helper-1.dll': '9374025d427704bc8706219da03c55539713e1b7764b0e9dc0c99ce78290e49f',
    'vcruntime140.dll': 'c51c64dfb7c445ecf0001f69c27e13299ddcfba0780efa72b866a7487b7491c7',
    'wintun.dll': 'e5da8447dc2c320edc0fc52fa01885c103de8c118481f683643cacc3220dafce',
}


def cargo(*args: str) -> None:
    subprocess.run([CARGO, *args], cwd=NATIVE, check=True)


def main() -> None:
    if platform.system() != 'Windows' or platform.machine().lower() not in ('amd64', 'x86_64'):
        raise SystemExit('Build on Windows x64 using the stable MSVC Rust toolchain.')
    cargo('test', '--locked')
    cargo('build', '--release', '--locked')
    metadata = json.loads(subprocess.check_output([
        CARGO, 'metadata', '--locked', '--format-version', '1', '--filter-platform', 'x86_64-pc-windows-msvc',
    ], cwd=NATIVE))
    version = next(p['version'] for p in metadata['packages'] if p['id'] == metadata['resolve']['root'])
    short_ver = version[:-2] if version.count('.') == 2 and version.endswith('.0') else version
    exe = Path(metadata['target_directory']) / 'release/exited.exe'
    runtime = ROOT / 'vendor/openvpn'
    if not all((runtime / name).exists() for name in RUNTIME):
        runtime = prepare_openvpn()
    OUT.mkdir(exist_ok=True)
    dest = OUT / f'Exited-{short_ver}-Windows-x64.zip'
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / dest.name
        # Some Cargo source archives normalize license mtimes to the Unix epoch.
        with ZipFile(archive, 'w', compression=ZIP_DEFLATED, strict_timestamps=False) as z:
            z.write(exe, 'Exited.exe')
            for name, expected in RUNTIME.items():
                data = (runtime / name).read_bytes()
                if sha256(data).hexdigest() != expected:
                    raise RuntimeError(f'Unexpected bundled runtime: {name}')
                z.writestr('openvpn/' + name, data)
            for name in ('LICENSE', 'THIRD_PARTY_NOTICES.md', 'SECURITY.md', 'docs/NATIVE.md'):
                z.write(ROOT / name, Path(name).name)
            for notice in (ROOT / 'licenses').glob('*.txt'):
                z.write(notice, 'licenses/' + notice.name)
            crates = []
            for p in metadata['packages']:
                if not p['source']:
                    continue
                key = f"{p['name']}-{p['version']}"
                crates.append(f"{key}: {p['license']} {p['repository'] or ''}")
                for item in Path(p['manifest_path']).parent.iterdir():
                    if item.is_file() and item.name.upper().startswith(('LICENSE', 'COPYING', 'NOTICE')):
                        z.write(item, f'licenses/rust/{key}/{item.name}')
            z.writestr('licenses/rust/crates.txt', '\n'.join(sorted(crates)) + '\n')
        with ZipFile(archive) as z:
            if z.testzip() or z.read('Exited.exe') != exe.read_bytes():
                raise RuntimeError('Package verification failed.')
        shutil.copy2(archive, dest)
    digest = sha256(dest.read_bytes()).hexdigest()
    checksum_line = f'{digest}  {dest.name}\n'
    dest.with_suffix('.zip.sha256').write_text(checksum_line, encoding='ascii')
    (OUT / 'SHA256SUMS.txt').write_text(checksum_line, encoding='ascii')
    print(f'{dest} ({dest.stat().st_size:,} bytes)\nSHA-256: {digest}')


if __name__ == '__main__':
    main()
