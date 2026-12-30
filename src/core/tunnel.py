"""Single owned OpenVPN child. No password files, shell commands or global VPN kill."""
import ctypes
import ipaddress
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
from threading import Event
from urllib.request import urlopen

import psutil

from vault import Login
from windows_tools import system_tool

WINDOWS = sys.platform == 'win32'
FLAGS = subprocess.CREATE_NO_WINDOW if WINDOWS else 0
ROUTE = system_tool('route.exe') if WINDOWS else 'route'


class RouteError(Exception):
    pass


class LoginError(RouteError):
    pass


class CleanupError(RouteError):
    pass


def elevated():
    if WINDOWS:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    return os.geteuid() == 0


def executable():
    # Prefer the bundled OpenVPN + Wintun runtime (standalone zero-install),
    # then fall back to a system OpenVPN Community installation in Program Files.
    if WINDOWS:
        roots = []
        meipass = getattr(sys, '_MEIPASS', None)
        if meipass:
            roots.append(Path(meipass) / 'openvpn')
        if getattr(sys, 'frozen', False):
            exe_dir = Path(sys.executable).resolve().parent
            roots.append(exe_dir / '_internal' / 'openvpn')
            roots.append(exe_dir / 'openvpn')
        else:
            roots.append(Path(__file__).resolve().parents[2] / 'vendor' / 'openvpn')
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows\CurrentVersion',
                                0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                roots.append(Path(winreg.QueryValueEx(k, 'ProgramFilesDir')[0]) / 'OpenVPN' / 'bin')
        except OSError:
            pass
        name = 'openvpn.exe'
    else:
        roots = [Path(d) for d in ('/usr/sbin', '/usr/local/sbin', '/opt/homebrew/sbin')]
        name = 'openvpn'
    return next((d / name for d in roots if (d / name).is_file()), None)


def has_wintun(exe):
    if not WINDOWS or exe is None:
        return False
    try:
        return (Path(exe).parent / 'wintun.dll').is_file()
    except OSError:
        return False


def has_dco(exe):
    if not WINDOWS or exe is None:
        return False
    try:
        result = subprocess.run([exe, '--show-adapters'], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=4, creationflags=FLAGS)
        return b'ovpn-dco' in result.stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False


def ready(owned_pids: set[int] | None = None):
    exe = executable()
    if exe is None:
        raise RouteError(
            'Bundled OpenVPN files are missing. Re-extract the full ZIP (keep _internal) or install OpenVPN Community x64. / '
            '내장 OpenVPN 파일을 찾을 수 없습니다. ZIP 전체를 다시 압축 해제(_internal 유지)하거나 OpenVPN Community x64를 설치하세요.'
        )
    if not elevated():
        raise RouteError('VPN을 사용하려면 앱을 관리자 권한으로 다시 여세요.')
    try:
        check = subprocess.run([exe, '--version'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               timeout=4, creationflags=FLAGS)
        m = re.search(rb'OpenVPN (\d+)\.(\d+)\.(\d+)', check.stdout)
        if check.returncode not in (0, 1) or not m or tuple(map(int, m.groups())) < (2, 6, 14):
            raise RouteError('Update OpenVPN Community (2.6.14+). / OpenVPN Community를 최신 버전으로 업데이트하세요.')
    except (OSError, subprocess.SubprocessError) as exc:
        raise RouteError('OpenVPN 버전을 확인할 수 없습니다.') from exc
    allowed = set(owned_pids or ())
    for p in psutil.process_iter(['pid', 'name']):
        if (p.info.get('name') or '').lower() in ('openvpn.exe', 'openvpn'):
            if p.info.get('pid') not in allowed:
                raise RouteError('이미 OpenVPN이 실행 중입니다. 기존 VPN을 먼저 해제하세요.')
    return exe


def has_tap(exe):
    if not WINDOWS:
        return False
    try:
        result = subprocess.run([exe, '--show-adapters'], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=4, creationflags=FLAGS)
        return b'tap-windows6' in result.stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False


def tcp_reachable(local):
    # Diagnostic only. This must never become a latency sample for a game.
    try:
        with socket.create_connection(('1.1.1.1', 443), timeout=1.5, source_address=(local, 0)):
            return True
    except OSError:
        return False


def profile(server):
    host = server.host
    if not re.fullmatch(r'[a-z]{2}\d{1,7}\.nordvpn\.com', host):
        raise RouteError('NordVPN 서버 이름을 확인하세요.')
    # The legacy .udp.ovpn uses different ports and comp-lzo framing. Its
    # control channel can connect while the data channel silently drops traffic.
    url = f'https://downloads.nordcdn.com/configs/files/ovpn_udp/servers/{host}.udp_2.6.ovpn'
    try:
        with urlopen(url, timeout=8) as response:
            if response.geturl() != url:
                raise RouteError('프로필 다운로드 주소가 변경되었습니다.')
            raw = response.read(32769)
        if len(raw) > 32768:
            raise RouteError('OpenVPN 프로필 크기가 비정상입니다.')
        return parse_profile(host, server.ip, raw.decode('ascii').replace('\r\n', '\n'))
    except (UnicodeError, OSError, ValueError) as exc:
        raise RouteError('공식 UDP 프로필을 받지 못했습니다. 목록을 새로 고치세요.') from exc


def parse_profile(host, ip, text):
    # Reconstruct a minimal profile. Never execute downloaded scripts, plugins,
    # paths, auth directives, or a remote other than the selected API entry.
    ports = re.findall(rf'(?m)^remote {re.escape(ip)} (\d{{1,5}}) *$', text)
    ca = re.search(r'<ca>\s*(-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+-----END CERTIFICATE-----)\s*</ca>', text)
    key = re.search(r'<tls-crypt>\s*(?:#[^\n]*\n)*(-----BEGIN OpenVPN Static key V1-----\n(?:[0-9a-fA-F]{32}\n){16}-----END OpenVPN Static key V1-----)\s*</tls-crypt>', text)
    addr = ipaddress.IPv4Address(ip)
    if not (re.fullmatch(r'[a-z]{2}\d{1,7}\.nordvpn\.com', host)
            and addr.is_global and not addr.is_multicast and 0 < len(ports) <= 12
            and all(0 < int(p) <= 65535 for p in ports) and ca and key
            and 'proto udp' in text.splitlines() and 'remote-cert-tls server' in text.splitlines()
            and f'verify-x509-name CN={host}' in text.splitlines()):
        raise RouteError('공식 프로필과 서버 정보가 맞지 않습니다. 목록을 새로 고치세요.')
    remotes = '\n'.join(f'remote {ip} {p}' for p in ports)
    return f'''client
dev tun
proto udp4
{remotes}
nobind
ping-timer-rem
explicit-exit-notify 2
remote-cert-tls server
verify-x509-name {host} name
tls-version-min 1.2
reneg-sec 0
script-security 1
ping 10
ping-restart 60
auth-retry none
verb 3
<ca>
{ca[1]}
</ca>
<tls-crypt>
{key[1]}
</tls-crypt>
'''


def split_tunnel_options(ips) -> str:
    """Build OpenVPN directives to route ONLY the given /32 probe or game IPs through the tunnel.

    Keeps the PC's default gateway and DNS untouched so browsers, Discord, downloads,
    and other apps stay on the local ISP while game traffic routes through VPN.
    """
    unique_ips: list[str] = []
    for ip in ips:
        addr = str(ipaddress.IPv4Address(ip))
        if addr not in unique_ips:
            unique_ips.append(addr)
    lines = [
        'pull-filter ignore "redirect-gateway"',
        'pull-filter ignore "dhcp-option"',
        'pull-filter ignore "route "',
        'pull-filter ignore "route-ipv6"',
    ]
    for ip in unique_ips:
        lines.append(f'route {ip} 255.255.255.255 vpn_gateway')
    return '\n'.join(lines) + '\n'


def shadow_tunnel_options() -> str:
    """OpenVPN options for a zero-route background Dual-Wintun shadow probe tunnel.

    Installs ZERO OS routes or DNS changes and forces Wintun so the active game
    VPN tunnel (Tunnel #1) and OS routing table remain 100% untouched.
    """
    lines = [
        'pull-filter ignore "redirect-gateway"',
        'pull-filter ignore "dhcp-option"',
        'pull-filter ignore "route "',
        'pull-filter ignore "route-ipv6"',
    ]
    if WINDOWS:
        lines.extend([
            'disable-dco',
            'windows-driver wintun',
        ])
    return '\n'.join(lines) + '\n'


def find_interface_index_for_ip(local_ip: str) -> int | None:
    """Return the Windows/OS IPv4 interface index for an active local adapter IP."""
    if not local_ip:
        return None
    try:
        for name, addrs in psutil.net_if_addrs().items():
            if any(a.family == socket.AF_INET and a.address == local_ip for a in addrs):
                if hasattr(socket, 'if_nametoindex'):
                    try:
                        idx = int(socket.if_nametoindex(name))
                        if idx > 0:
                            return idx
                    except OSError:
                        pass
                break
    except OSError:
        pass
    _gw, if_idx = _find_windows_route_gateway(local_ip)
    if if_idx and str(if_idx).isdigit():
        return int(if_idx)
    return None


def find_physical_default_gateway(exclude_local_ip: str | None = None) -> tuple[str | None, str | None]:
    """Find the physical (non-VPN) IPv4 default gateway and interface IP on Windows."""
    if not WINDOWS:
        return None, None
    try:
        out = subprocess.run(
            [ROUTE, 'print', '-4'],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=3,
            creationflags=FLAGS,
        ).stdout.decode('utf-8', errors='replace')
    except (OSError, subprocess.SubprocessError):
        return None, None

    candidates: list[tuple[int, str, str]] = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0] == '0.0.0.0' and parts[1] == '0.0.0.0':
            gw, iface_ip, metric_tok = parts[2], parts[3], parts[4]
            if exclude_local_ip and iface_ip == exclude_local_ip:
                continue
            try:
                ipaddress.IPv4Address(gw)
                ipaddress.IPv4Address(iface_ip)
                metric = int(metric_tok) if metric_tok.isdigit() else 9999
                candidates.append((metric, gw, iface_ip))
            except ValueError:
                continue
    if not candidates:
        return None, None
    candidates.sort(key=lambda item: item[0])
    _, best_gw, best_iface = candidates[0]
    return best_gw, best_iface


def add_host_bypass_route(ip: str, gateway: str) -> bool:
    """Temporarily route a single /32 VPN server outer IP directly via physical gateway."""
    if not WINDOWS or not ip or not gateway:
        return False
    try:
        clean_ip = str(ipaddress.IPv4Address(ip))
        clean_gw = str(ipaddress.IPv4Address(gateway))
    except ValueError:
        return False
    try:
        res = subprocess.run(
            [ROUTE, 'add', clean_ip, 'mask', '255.255.255.255', clean_gw],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
            creationflags=FLAGS,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def delete_host_bypass_route(ip: str, gateway: str | None = None) -> None:
    """Remove a temporary /32 physical bypass route."""
    if not WINDOWS or not ip:
        return
    try:
        clean_ip = str(ipaddress.IPv4Address(ip))
    except ValueError:
        return
    cmd = [ROUTE, 'delete', clean_ip]
    if gateway:
        try:
            cmd.extend(['mask', '255.255.255.255', str(ipaddress.IPv4Address(gateway))])
        except ValueError:
            pass
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3, creationflags=FLAGS)
    except (OSError, subprocess.SubprocessError):
        pass


def _find_windows_route_gateway(local_ip: str) -> tuple[str | None, str | None]:
    """Find (vpn_gateway_ip, interface_index) for an active Windows VPN tunnel IP."""
    if not WINDOWS or not local_ip:
        return None, None
    try:
        out = subprocess.run(
            [ROUTE, 'print', '-4'],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=3,
            creationflags=FLAGS,
        ).stdout.decode('utf-8', errors='replace')
    except (OSError, subprocess.SubprocessError):
        return None, None

    # Look for any active /32 route whose Interface column matches local_ip
    gw_ip: str | None = None
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1] == '255.255.255.255' and parts[3] == local_ip:
            gw_ip = parts[2]
            break
    if gw_ip is None:
        # Derive .1 gateway for standard /24 NordVPN tunnel subnet (e.g. 10.100.0.2 -> 10.100.0.1)
        octets = local_ip.split('.')
        if len(octets) == 4:
            gw_ip = '.'.join(octets[:3] + ['1'])

    # Find interface index matching the OpenVPN / Wintun adapter if available
    if_idx: str | None = None
    try:
        for name, addrs in psutil.net_if_addrs().items():
            if any(a.family == socket.AF_INET and a.address == local_ip for a in addrs):
                # Match interface index in `route print` interface list
                for line in out.splitlines():
                    if name.lower() in line.lower() and '...' in line:
                        idx_tok = line.strip().split('.')[0].strip()
                        if idx_tok.isdigit():
                            if_idx = idx_tok
                            break
                break
    except OSError:
        pass
    return gw_ip, if_idx


class DynamicSplitRouter:
    """Manages dynamic /32 host routes for live game traffic during Split-Tunnel VPN sessions."""

    def __init__(self, initial_ips: set[str] | None = None, local_ip: str | None = None):
        self.local_ip = local_ip
        self.static_ips: set[str] = set(initial_ips or ())
        self.dynamic_ips: set[str] = set()
        self._gw: str | None = None
        self._if_idx: str | None = None

    @property
    def all_ips(self) -> set[str]:
        return self.static_ips | self.dynamic_ips

    def add_ip(self, ip: str) -> bool:
        try:
            clean = str(ipaddress.IPv4Address(ip))
        except ValueError:
            return False
        if clean in self.static_ips or clean in self.dynamic_ips:
            return True
        if not WINDOWS or not self.local_ip:
            return False
        if self._gw is None:
            self._gw, self._if_idx = _find_windows_route_gateway(self.local_ip)
        if not self._gw:
            return False
        cmd = [ROUTE, 'add', clean, 'mask', '255.255.255.255', self._gw]
        if self._if_idx:
            cmd.extend(['if', self._if_idx])
        try:
            res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3, creationflags=FLAGS)
            if res.returncode == 0:
                self.dynamic_ips.add(clean)
                return True
        except (OSError, subprocess.SubprocessError):
            pass
        return False

    def clear(self) -> None:
        if WINDOWS:
            for ip in list(self.dynamic_ips):
                try:
                    subprocess.run(
                        [ROUTE, 'delete', ip, 'mask', '255.255.255.255', self._gw],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=3,
                        creationflags=FLAGS,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
        self.dynamic_ips.clear()


def sources(addresses):
    result = {}
    for region, ip in addresses.items():
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((ip, 7770))  # Route lookup only. No datagram sent.
            result[region] = sock.getsockname()[0]
    return result


def checkpoint(cancel):
    if cancel.is_set():
        raise InterruptedError


class Tunnel:
    def __init__(self):
        self.proc = self.channel = self.local = None

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def routed(self, addresses):
        return self.alive() and bool(self.local) and set(sources(addresses).values()) == {self.local}

    def start(self, exe, config, login: Login, cancel: Event):
        if self.proc is not None:
            raise RouteError('이전 연결을 먼저 해제하세요.')
        checkpoint(cancel)
        try:
            self._start(exe, config, login, cancel)
        except BaseException:
            self.stop()
            raise

    def _accept(self, listener, cancel):
        deadline = time.monotonic() + 7
        while self.alive() and time.monotonic() < deadline:
            checkpoint(cancel)
            try:
                channel, peer = listener.accept()
            except TimeoutError:
                continue
            try:
                # The OpenVPN process must own the other end of this exact TCP pair.
                connections = psutil.Process(self.proc.pid).net_connections(kind='tcp4')
                if any(c.laddr == peer and c.raddr == listener.getsockname() for c in connections):
                    channel.settimeout(.25)
                    self.channel = channel
                    return
            except psutil.Error as exc:
                raise RouteError('OpenVPN 제어 채널 소유자를 확인할 수 없습니다.') from exc
            finally:
                if self.channel is None:
                    channel.close()
        raise RouteError('OpenVPN 시작 실패. 버전과 UDP 프로필을 확인하세요.')

    def _start(self, exe, config, login, cancel):
        # Reverse management channel: no OpenVPN TCP management server. The
        # loopback channel carries state and shutdown only. Auth travels by pipe.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            if WINDOWS:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            listener.settimeout(.2)
            command = [exe, '--config', 'stdin', '--management', '127.0.0.1',
                       str(listener.getsockname()[1]), '--management-client', '--management-hold',
                       '--remap-usr1', 'SIGTERM', '--auth-nocache']
            payload = (config + f'<auth-user-pass>\n{login.username}\n{login.password}\n</auth-user-pass>\n').encode('ascii')
            if len(payload) > 4096:
                raise RouteError('지원하지 않는 OpenVPN 프로필 크기입니다.')
            self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, creationflags=FLAGS, cwd=exe.parent)
            try:
                with self.proc.stdin as stream:
                    stream.write(payload)
            except OSError as exc:
                raise RouteError('OpenVPN에 설정을 전달할 수 없습니다.') from exc
            self._accept(listener, cancel)
        self._until_connected(cancel)

    def _until_connected(self, cancel):
        deadline = time.monotonic() + 28
        pending = b''
        banner = released = False
        while time.monotonic() < deadline:
            checkpoint(cancel)
            try:
                chunk = self.channel.recv(4096)
            except TimeoutError:
                continue
            pending += chunk or b'\n'
            while b'\n' in pending:
                line, pending = pending.split(b'\n', 1)
                if any(marker in line.lower() for marker in (b'auth-failure', b'auth_failed', b'verification failed')):
                    raise LoginError(
                        'NordVPN 인증 거부됨. 서비스 계정을 확인하거나, 짧은 시간 내 반복 연결 제한·동시 접속 한도(10대) 초과일 수 있으니 약 30초 후 다시 시도하세요.'
                    )
                if line.startswith(b'>INFO:OpenVPN Management Interface'):
                    banner = True
                if line.startswith(b'>HOLD:') and banner and not released:
                    self.channel.sendall(b'state on\nhold release\n')
                    released = True
                if line.startswith(b'>STATE:') and released:
                    parts = line.strip().split(b',')
                    if len(parts) >= 4 and parts[1:3] == [b'CONNECTED', b'SUCCESS']:
                        try:
                            self.local = str(ipaddress.IPv4Address(parts[3].decode('ascii')))
                        except ValueError as exc:
                            raise RouteError('OpenVPN이 유효한 터널 IPv4 주소를 반환하지 않았습니다.') from exc
                        return
            if not chunk:
                break
        raise RouteError('연결 실패 또는 시간 초과. 계정, 어댑터와 UDP 연결을 확인하세요.')

    def stop(self):
        if self.proc is None:
            return
        try:
            if self.channel:
                try:
                    self.channel.sendall(b'signal SIGTERM\n')
                except OSError:
                    self.channel.close()  # --management-client exits on loss of its peer.
            elif self.alive():
                self.proc.terminate()  # Still in management-hold; no routes were installed.
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                self.proc.wait(timeout=5)
                raise CleanupError('OpenVPN이 정상 종료되지 않았습니다. 기본 경로를 확인하세요.')
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise CleanupError('OpenVPN 종료 실패. 연결 상태를 확인하고 해제를 다시 시도하세요.') from exc
        finally:
            if self.channel:
                self.channel.close()
                self.channel = None
            if not self.alive():
                self.proc = self.local = None
