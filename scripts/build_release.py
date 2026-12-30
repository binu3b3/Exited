"""Test and package the standalone Windows x64 folder distribution with bundled OpenVPN 2.6 + Wintun."""
from hashlib import sha256
from importlib.metadata import distribution
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import urllib.request
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build' / 'release'
OUT = ROOT / 'releases'
VENDOR_OPENVPN = ROOT / 'vendor' / 'openvpn'
VERSION = '0.2'

OPENVPN_MSI_URL = 'https://swupdate.openvpn.org/community/releases/OpenVPN-2.6.22-I001-amd64.msi'
OPENVPN_MSI_SHA256 = '1e1bb9a712990d1b2b961de7e8df3384964e4fb6f6776a100840f0d9a82ed507'
OPENVPN_BIN_FILES = (
    'openvpn.exe',
    'libcrypto-3-x64.dll',
    'libssl-3-x64.dll',
    'libpkcs11-helper-1.dll',
    'vcruntime140.dll',
)

WINTUN_ZIP_URL = 'https://www.wintun.net/builds/wintun-0.14.1.zip'
WINTUN_ZIP_SHA256 = '07c256185d6ee3652e09fa55c0b673e2624b565e02c4b9091c79ca7d2f24ef51'
WINTUN_DLL_SHA256 = 'e5da8447dc2c320edc0fc52fa01885c103de8c118481f683643cacc3220dafce'


def _download_verified(url: str, dest: Path, expected_sha256: str) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and sha256(dest.read_bytes()).hexdigest().lower() == expected_sha256:
        return dest
    req = urllib.request.Request(url, headers={'User-Agent': 'Exited-Release-Builder/0.2'})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    digest = sha256(data).hexdigest().lower()
    if digest != expected_sha256:
        raise RuntimeError(f'SHA-256 mismatch for {url}: got {digest}, expected {expected_sha256}')
    dest.write_bytes(data)
    return dest


def _openvpn_version(exe: Path) -> tuple[int, int, int] | None:
    if not exe.is_file():
        return None
    res = subprocess.run([str(exe), '--version'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=8)
    m = re.search(rb'OpenVPN (\d+)\.(\d+)\.(\d+)', res.stdout)
    return tuple(map(int, m.groups())) if m else None


def prepare_openvpn() -> Path:
    """Ensure vendor/openvpn contains verified OpenVPN 2.6.14+ binaries and WHQL-signed Wintun."""
    required = (*OPENVPN_BIN_FILES, 'wintun.dll')
    exe = VENDOR_OPENVPN / 'openvpn.exe'
    wintun = VENDOR_OPENVPN / 'wintun.dll'
    ver = _openvpn_version(exe)
    if (
        all((VENDOR_OPENVPN / name).is_file() for name in required)
        and ver is not None
        and ver >= (2, 6, 14)
        and sha256(wintun.read_bytes()).hexdigest().lower() == WINTUN_DLL_SHA256
    ):
        return VENDOR_OPENVPN

    stage = BUILD / 'vendor_stage'
    msi = _download_verified(OPENVPN_MSI_URL, stage / 'OpenVPN-2.6.22-I001-amd64.msi', OPENVPN_MSI_SHA256)
    wt_zip = _download_verified(WINTUN_ZIP_URL, stage / 'wintun-0.14.1.zip', WINTUN_ZIP_SHA256)

    ext = stage / 'extracted'
    if ext.exists():
        shutil.rmtree(ext)
    ext.mkdir(parents=True)
    subprocess.run(['msiexec.exe', '/a', str(msi), '/qn', f'TARGETDIR={ext}'], check=True)

    ovpn_bin = ext / 'OpenVPN' / 'bin'
    VENDOR_OPENVPN.mkdir(parents=True, exist_ok=True)
    for name in OPENVPN_BIN_FILES:
        shutil.copyfile(ovpn_bin / name, VENDOR_OPENVPN / name)

    with ZipFile(wt_zip) as z:
        dll_bytes = z.read('wintun/bin/amd64/wintun.dll')
        if sha256(dll_bytes).hexdigest().lower() != WINTUN_DLL_SHA256:
            raise RuntimeError('Unexpected wintun.dll SHA-256 inside official archive')
        (VENDOR_OPENVPN / 'wintun.dll').write_bytes(dll_bytes)

    ver = _openvpn_version(exe)
    if ver is None or ver < (2, 6, 14):
        raise RuntimeError(f'Bundled OpenVPN version check failed: {ver}')
    return VENDOR_OPENVPN


def copy_notices(app: Path) -> None:
    for name in ('LICENSE', 'README.md', 'THIRD_PARTY_NOTICES.md', 'SECURITY.md'):
        shutil.copyfile(ROOT / name, app / name)
    dest = app / 'licenses'
    shutil.copytree(ROOT / 'licenses', dest)
    shutil.copyfile(Path(sys.base_prefix) / 'LICENSE.txt', dest / 'Python.txt')
    for package in ('psutil', 'pywebview', 'pythonnet', 'clr_loader', 'bottle', 'cffi',
                    'pycparser', 'typing_extensions', 'packaging', 'setuptools', 'pyinstaller'):
        dist = distribution(package)
        notices = [p for p in dist.files or [] if p.parts[0].endswith('.dist-info')
                   and p.name.lower().startswith(('license', 'copying', 'authors'))]
        if not notices:
            raise RuntimeError(f'Missing license for {package}')
        for notice in notices:
            shutil.copyfile(notice.locate(), dest / f'{package}-{dist.version}-{notice.name}')


def main() -> None:
    if sys.platform != 'win32' or sys.maxsize <= 2**32 or platform.machine().upper() != 'AMD64':
        raise SystemExit('Use Windows and x64 Python.')
    openvpn_dir = prepare_openvpn()
    if (ROOT / 'tests').is_dir():
        subprocess.run([sys.executable, '-X', 'utf8', '-m', 'unittest', 'discover', '-s', 'tests', '-t', '.', '-q'],
                       cwd=ROOT, check=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(exist_ok=True)
    dist = BUILD / 'dist'
    icon = ROOT / 'assets' / 'exited.ico'
    subprocess.run([
        sys.executable, '-m', 'PyInstaller', '--clean', '--noconfirm', '--windowed', '--onedir', '--uac-admin', '--noupx',
        '--name', 'Exited', '--paths', ROOT / 'src' / 'core', '--distpath', dist,
        '--workpath', BUILD / 'work', '--specpath', BUILD, '--icon', icon,
        '--add-data', f'{icon};.',
        '--add-data', f'{ROOT / "src" / "ui"};ui',
        '--add-data', f'{openvpn_dir};openvpn',
        '--hidden-import', 'webview.platforms.winforms', '--hidden-import', 'webview.platforms.edgechromium',
        '--exclude-module', 'PIL', '--exclude-module', 'tkinter', '--exclude-module', 'keyring',
        ROOT / 'src' / 'main.py',
    ], cwd=ROOT, check=True)
    copy_notices(dist / 'Exited')
    archive = Path(shutil.make_archive(str(BUILD / f'Exited-{VERSION}-Windows-x64'), 'zip', dist, 'Exited'))
    with ZipFile(archive) as z:
        for name in (
            'Exited.exe',
            '_internal/ui/index.html',
            '_internal/ui/app.js',
            '_internal/ui/guide/51503341491601.png',
            '_internal/ui/guide/51503331965073.png',
            '_internal/ui/guide/51503341496337.png',
            '_internal/ui/guide/51503331966225.png',
            '_internal/openvpn/openvpn.exe',
            '_internal/openvpn/wintun.dll',
            '_internal/openvpn/libcrypto-3-x64.dll',
            '_internal/openvpn/libssl-3-x64.dll',
            'licenses/OpenVPN.txt',
            'licenses/Wintun.txt',
            'LICENSE',
        ):
            z.getinfo('Exited/' + name)
        for name in z.namelist():
            if Path(name).name.lower() in {'credentials.dat', 'routes.json'}:
                raise RuntimeError(f'Unexpected file in release: {name}')
        if z.testzip() is not None:
            raise RuntimeError('Invalid ZIP')
    digest = sha256(archive.read_bytes()).hexdigest()
    archive.replace(OUT / archive.name)
    checksum = f'{digest}  {archive.name}\n'
    (OUT / 'SHA256SUMS.txt').write_text(checksum, encoding='ascii', newline='\n')
    print(checksum)


if __name__ == '__main__':
    main()
