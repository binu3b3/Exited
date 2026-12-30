"""Test and package the Windows x64 folder distribution. Never bundle a VPN driver."""
from hashlib import sha256
from importlib.metadata import distribution
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build' / 'release'
OUT = ROOT / 'releases'
VERSION = '0.1'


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
    if (ROOT / 'tests').is_dir():
        subprocess.run([sys.executable, '-X', 'utf8', '-m', 'unittest', 'discover', '-s', 'tests', '-t', '.', '-q'],
                       cwd=ROOT, check=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(exist_ok=True)
    dist = BUILD / 'dist'
    icon = ROOT / 'assets' / 'exited.ico'
    subprocess.run([
        sys.executable, '-m', 'PyInstaller', '--clean', '--noconfirm', '--windowed', '--onedir', '--noupx',
        '--name', 'Exited', '--paths', ROOT / 'src' / 'core', '--distpath', dist,
        '--workpath', BUILD / 'work', '--specpath', BUILD, '--icon', icon,
        '--add-data', f'{icon};.', '--add-data', f'{ROOT / "src" / "ui"};ui',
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
            'LICENSE',
        ):
            z.getinfo('Exited/' + name)
        for name in z.namelist():
            if Path(name).name.lower() in {'openvpn.exe', 'wintun.dll', 'credentials.dat', 'routes.json'}:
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
