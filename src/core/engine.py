"""Serialize route changes and take comparable samples from the same endpoints."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import time

import autodetect
from catalog import Server
import probes
import riot_ping
import tunnel
from tunnel import CleanupError, RouteError, LoginError, checkpoint, sources

DIRECT = 'direct'
RIOT = 'LoL NA'


def measure(addresses, cancel):
    aws = {k: v for k, v in addresses.items() if k != RIOT}
    with ThreadPoolExecutor(1) as pool:
        game = pool.submit(riot_ping.measure, addresses[RIOT], cancel, 10) if RIOT in addresses else None
        results = probes.measure(aws, cancel, 10)
        if game:
            results[RIOT] = game.result()
    return results


def wait_for_route(predicate, cancel=None, timeout=5):
    end = time.monotonic() + timeout
    while True:
        if cancel is not None:
            checkpoint(cancel)
        try:
            if predicate():
                return True
        except OSError:
            pass  # Interface still coming up or being removed.
        if time.monotonic() >= end:
            return False
        time.sleep(.15)


class Engine:
    def __init__(self, notify):
        self.notify = notify
        self.vpn = tunnel.Tunnel()
        self.active = None
        self.active_server = None
        self.driver = 'DCO'
        self.addresses = {}
        self.baseline = {}
        self.attempted = None
        self.prefer_tap = False
        self.prefer_wintun = False
        self.split_mode = False
        self.split_targets: dict[str, str] | None = None
        self.split_router: tunnel.DynamicSplitRouter | None = None
        self._auth_verified = False
        self._last_vpn_disconnect = 0.0
        self.auth_cooldown_sec = 2.5

    def _pace_auth(self, cancel: Event) -> None:
        """Brief pacing between consecutive real OpenVPN handshakes to avoid NordVPN RADIUS rate-limiting."""
        if not isinstance(self.vpn, tunnel.Tunnel) or self._last_vpn_disconnect <= 0:
            return
        remaining = self.auth_cooldown_sec - (time.monotonic() - self._last_vpn_disconnect)
        if remaining > 0.05:
            self.notify('connect_stage', 'tunnel', 'Waiting for NordVPN session slot…')
            if cancel.wait(remaining):
                raise InterruptedError

    def active_route_targets(self) -> dict[str, str]:
        if self.split_mode and self.split_targets:
            return dict(self.split_targets)
        return dict(self.addresses)

    def ensure_split_route(self, ip: str) -> bool:
        """Dynamically add a /32 game server IP to the active split-tunnel VPN."""
        if not self.split_mode or self.split_router is None or not self.vpn.alive():
            return False
        added = self.split_router.add_ip(ip)
        if added and self.split_targets is not None:
            self.split_targets[ip] = ip
        return added

    @property
    def routed_split_ips(self) -> set[str]:
        if not self.split_mode or self.split_router is None:
            return set()
        return self.split_router.all_ips

    def _driver_plan(self, exe) -> list[tuple[str, str]]:
        if not tunnel.WINDOWS:
            return [('TUN', '')]
        if self.prefer_tap:
            return [('TAP', 'disable-dco\nwindows-driver tap-windows6\n')]
        wintun_ok = tunnel.has_wintun(exe)
        tap_ok = tunnel.has_tap(exe)
        if self.prefer_wintun and wintun_ok:
            plan = [('WINTUN', 'disable-dco\nwindows-driver wintun\n')]
            if tap_ok:
                plan.append(('TAP', 'disable-dco\nwindows-driver tap-windows6\n'))
            return plan
        # Prefer Wintun when provided by the system install without DCO.
        if wintun_ok and not tunnel.has_dco(exe):
            plan = [('WINTUN', 'disable-dco\nwindows-driver wintun\n')]
            if tap_ok:
                plan.append(('TAP', 'disable-dco\nwindows-driver tap-windows6\n'))
            return plan
        plan = [('DCO', '')]
        if wintun_ok:
            plan.append(('WINTUN', 'disable-dco\nwindows-driver wintun\n'))
        if tap_ok:
            plan.append(('TAP', 'disable-dco\nwindows-driver tap-windows6\n'))
        return plan

    def _open(
        self,
        server,
        login,
        cancel,
        exe,
        *,
        probe_addrs: dict[str, str] | None = None,
        probe_type: str = 'udp_gamelift',
        probe_port: int | None = None,
    ):
        checkpoint(cancel)
        config = tunnel.profile(server)
        route_targets = probe_addrs if probe_addrs is not None else self.addresses
        split_opts = tunnel.split_tunnel_options(route_targets.values()) if probe_addrs is not None else ''
        plan = self._driver_plan(exe)
        for idx, (drv_name, options) in enumerate(plan):
            checkpoint(cancel)
            self._pace_auth(cancel)
            self.attempted = server.host
            self.notify('connect_stage', 'tunnel', 'UDP 53 · TLS-Crypt')
            try:
                self.vpn.start(exe, config + split_opts + options, login, cancel)
                self._auth_verified = True
            except (LoginError, InterruptedError, CleanupError):
                raise
            except RouteError:
                if idx + 1 < len(plan):
                    self.notify('retry', server.host, plan[idx + 1][0])
                    self.disconnect()
                    continue
                raise
            self.notify('connect_stage', 'adapter', drv_name)
            if self.vpn.local in self.baseline.values():
                raise RouteError('기본 회선과 VPN 주소가 같습니다. 다른 VPN을 먼저 해제하세요.')
            self.notify(
                'connect_stage',
                'routing',
                'Split-tunnel (/32 probe only)' if probe_addrs is not None else '0.0.0.0/1 · 128.0.0.0/1',
            )
            if not wait_for_route(lambda: self.vpn.routed(route_targets), cancel):
                raise RouteError('일부 목적지가 터널을 통과하지 않아 제외했습니다.')
            self.notify('checking', server.host)
            self.notify('connect_stage', 'verify', server.city)
            # CONNECTED,SUCCESS only confirms the control plane. Require an
            # echoed packet before exposing the tunnel to the game or scoring it.
            if probe_addrs is not None and probe_type in ('icmp', 'tcp'):
                target_name, target_ip = next(iter(route_targets.items()))
                warmup_custom = autodetect.measure_custom_target(
                    target_ip, probe_type, cancel, port=probe_port, count=2, name=target_name
                )
                got_reply = bool(warmup_custom.samples)
            else:
                beacons = {k: v for k, v in route_targets.items() if k != RIOT and k in probes.TARGETS}
                if not beacons:
                    beacons = {k: v for k, v in route_targets.items() if k != RIOT}
                if beacons:
                    warmup = probes.measure(beacons, cancel, 2)
                    got_reply = any(stats.samples for stats in warmup.values())
                elif RIOT in route_targets:
                    warmup_riot = riot_ping.measure(route_targets[RIOT], cancel, 2)
                    got_reply = bool(warmup_riot.samples)
                else:
                    got_reply = False
            if not self.vpn.routed(route_targets):
                raise RouteError('수신 확인 중 VPN 연결이 끊어졌습니다.')
            if got_reply:
                self.driver = drv_name
                self.prefer_tap = drv_name == 'TAP'
                self.prefer_wintun = drv_name == 'WINTUN'
                return
            checkpoint(cancel)
            if probe_addrs is None and tunnel.tcp_reachable(self.vpn.local):
                raise RouteError('인터넷은 연결됐지만 GameLift UDP 7770 응답이 없습니다.')
            if idx + 1 >= len(plan):
                raise RouteError('터널 수신 실패: UDP와 TCP 응답이 모두 없습니다.')
            self.notify('retry', server.host, plan[idx + 1][0])
            self.disconnect()

    def disconnect(self):
        if self.split_router is not None:
            try:
                self.split_router.clear()
            except Exception:
                pass
            self.split_router = None
        self.split_mode = False
        self.split_targets = None
        if self.attempted is None:
            return
        try:
            self.vpn.stop()
        finally:
            if self.vpn.proc is None:
                self.active = self.attempted = None
                self.active_server = None
                self._last_vpn_disconnect = time.monotonic()
        if self.baseline and not wait_for_route(lambda: sources(self.addresses) == self.baseline):
            raise CleanupError('기본 경로 복귀를 확인할 수 없습니다. 네트워크를 확인하세요.')

    def routes(self):
        try:
            return sources(self.addresses)
        except OSError as exc:
            raise RouteError('목적지까지의 경로를 확인할 수 없습니다. 인터넷 연결을 확인하세요.') from exc

    def initialize(self, riot='', custom_targets: dict[str, str] | None = None):
        try:
            addresses = probes.resolve()
        except RuntimeError as exc:
            if not riot and not custom_targets:
                raise RouteError('Failed to resolve probe servers. Check your internet connection.') from exc
            addresses = {}
        if riot:
            addresses[RIOT] = riot_ping.validate(riot)
        if custom_targets:
            for k, ip in custom_targets.items():
                if ip:
                    addresses[k] = ip
        if not addresses:
            raise RouteError('No valid probe target addresses available.')
        self.addresses = addresses
        self.baseline = self.routes()

    def connect(
        self,
        server: Server,
        login,
        cancel: Event,
        riot: str = '',
        custom_targets: dict[str, str] | None = None,
        split_targets: dict[str, str] | None = None,
        probe_type: str = 'udp_gamelift',
        probe_port: int | None = None,
    ):
        if self.active or self.vpn.proc is not None:
            raise RouteError('Disconnect the current tunnel first.')
        checkpoint(cancel)
        if login is None:
            raise LoginError('Save your service credentials first.')
        exe = tunnel.ready()
        self.initialize(riot, custom_targets=custom_targets)
        try:
            try:
                self._open(
                    server,
                    login,
                    cancel,
                    exe,
                    probe_addrs=split_targets,
                    probe_type=probe_type,
                    probe_port=probe_port,
                )
            except LoginError:
                # If credentials already succeeded earlier in this session (e.g. during Verify scan),
                # NordVPN's RADIUS server may momentarily throttle immediate reconnects. Back off once.
                if not self._auth_verified:
                    raise
                self.disconnect()
                self.notify('connect_stage', 'tunnel', 'NordVPN auth cooldown · retrying…')
                backoff = 3.5 if isinstance(self.vpn, tunnel.Tunnel) else 0.05
                if cancel.wait(backoff):
                    raise InterruptedError
                self._open(
                    server,
                    login,
                    cancel,
                    exe,
                    probe_addrs=split_targets,
                    probe_type=probe_type,
                    probe_port=probe_port,
                )
            checkpoint(cancel)
            self.active = server.host
            self.active_server = server
            if split_targets:
                self.split_mode = True
                self.split_targets = dict(split_targets)
                self.split_router = tunnel.DynamicSplitRouter(
                    initial_ips=set(split_targets.values()),
                    local_ip=self.vpn.local,
                )
            else:
                self.split_mode = False
                self.split_targets = None
                self.split_router = None
        except BaseException:
            self.disconnect()
            raise

    def scan_target(
        self,
        target: str,
        servers: list[Server],
        login,
        cancel: Event,
        riot: str = '',
        samples: int = 6,
        target_ip: str | None = None,
        probe_type: str = 'udp_gamelift',
        probe_port: int | None = None,
    ):
        """Measure Direct + tailored candidate VPN servers for a single chosen destination."""
        if self.active or self.vpn.proc is not None:
            raise RouteError('Disconnect the current tunnel before scanning.')
        checkpoint(cancel)
        exe = tunnel.ready() if servers else None
        if servers and login is None:
            raise LoginError('Save your service credentials first.')
        custom_targets = {target: target_ip} if target_ip else None
        self.initialize(riot, custom_targets=custom_targets)
        if target not in self.addresses:
            raise RouteError(f'Could not resolve target address ({target}).')
        resolved_ip = self.addresses[target]
        probe_addrs = {target: resolved_ip}
        checkpoint(cancel)

        def measure_one(route_id: str):
            def _on_sample(_name, seq, rtt):
                self.notify('scan_probe', route_id, seq, round(rtt, 1) if rtt is not None else None)

            if target == RIOT and probe_type == 'udp_gamelift':
                st = riot_ping.measure(resolved_ip, cancel, samples)
                for idx, val in enumerate(st.samples):
                    self.notify('scan_probe', route_id, idx, round(val, 1))
                return st

            if probe_type in ('icmp', 'tcp'):
                return autodetect.measure_custom_target(
                    resolved_ip,
                    probe_type,
                    cancel,
                    port=probe_port,
                    count=samples,
                    on_sample=_on_sample,
                    name=target,
                )

            try:
                return probes.measure(probe_addrs, cancel, samples, on_sample=_on_sample)[target]
            except TypeError:
                # Compatible with test mocks overriding probes.measure without on_sample kwarg
                return probes.measure(probe_addrs, cancel, samples)[target]

        self.notify('scan_begin', target, resolved_ip, len(servers))
        self.notify('scan_step', DIRECT, 0, len(servers))
        direct_stats = measure_one(DIRECT)
        if self.routes() != self.baseline:
            raise RouteError('측정 중 기본 경로가 바뀌었습니다. 다시 시도하세요.')
        results: dict[str, probes.Stats] = {DIRECT: direct_stats}
        failures: dict[str, str] = {}
        self.notify('scan_result', DIRECT, direct_stats)

        for index, server in enumerate(servers, 1):
            checkpoint(cancel)
            if self.routes() != self.baseline:
                raise RouteError('네트워크가 변경되어 비교를 중단했습니다.')
            self.notify('scan_step', server.host, index, len(servers))
            try:
                # Split-tunnel probe: route ONLY probe_addrs (/32) through VPN during ping test
                # so the PC's other connections (apps, voice, browser, downloads) stay untouched!
                self._open(
                    server,
                    login,
                    cancel,
                    exe,
                    probe_addrs=probe_addrs,
                    probe_type=probe_type,
                    probe_port=probe_port,
                )
                self.notify('scan_testing', server.host)
                if cancel.wait(probes.INTERVAL):
                    raise InterruptedError
                stats = measure_one(server.host)
                if not self.vpn.routed(probe_addrs):
                    raise RouteError('측정 중 VPN이 끊어져 결과를 제외했습니다.')
                if not stats.samples:
                    raise RouteError('연결 후 목적지가 무응답입니다. 결과를 제외했습니다.')
                results[server.host] = stats
                self.notify('scan_result', server.host, stats)
            except LoginError as exc:
                # If an earlier candidate already authenticated cleanly, this is NordVPN's
                # rapid-auth rate limit rather than wrong credentials — preserve valid results!
                if self._auth_verified and any(k != DIRECT for k in results):
                    msg = 'NordVPN 연속 인증 제한으로 건너뜀'
                    failures[server.host] = msg
                    self.notify('scan_failed', server.host, msg)
                    break
                raise
            except (InterruptedError, CleanupError):
                raise
            except (RouteError, OSError) as exc:
                message = str(exc) if isinstance(exc, RouteError) else 'OpenVPN 통신 오류'
                failures[server.host] = message
                self.notify('scan_failed', server.host, message)
            finally:
                self.disconnect()

        checkpoint(cancel)
        wrapped = {route: {target: st} for route, st in results.items()}
        winner = probes.best(wrapped, target)
        direct_ms = direct_stats.median
        best_ms = results[winner].median if winner and winner in results else None
        saved_ms = None
        saved_pct = None
        if direct_ms is not None and best_ms is not None and direct_ms > 0:
            saved_ms = max(0.0, direct_ms - best_ms)
            saved_pct = (saved_ms / direct_ms) * 100.0
        return {
            'target': target,
            'ip': resolved_ip,
            'winner': winner,
            'direct_ms': direct_ms,
            'best_ms': best_ms,
            'saved_ms': saved_ms,
            'saved_pct': saved_pct,
            'results': results,
            'failures': failures,
        }

    def shadow_probe_server(
        self,
        server: Server,
        login,
        cancel: Event,
        target: str,
        target_ip: str,
        *,
        probe_type: str = 'udp_gamelift',
        probe_port: int | None = None,
        samples: int = 5,
    ) -> probes.Stats | None:
        """Probe a backup VPN server over a temporary zero-route 2nd Wintun tunnel.

        Never modifies Tunnel #1 or OS default routes. In Full VPN mode, installs a
        temporary /32 physical-gateway bypass for `server.ip` so Tunnel #2 does not
        nest inside Tunnel #1, and always cleans it up in `finally:`.
        Aborts cleanly if Tunnel #2 receives the same internal 10.x IP as Tunnel #1.
        """
        if cancel.is_set() or not self.vpn.alive() or not self.vpn.local:
            return None
        if login is None:
            return None
        owned: set[int] = set()
        if self.vpn.proc is not None and getattr(self.vpn.proc, 'pid', None):
            owned.add(int(self.vpn.proc.pid))
        try:
            exe = tunnel.ready(owned_pids=owned)
        except TypeError:
            # Compatible with test mocks overriding tunnel.ready() without kwargs
            exe = tunnel.ready()
        if tunnel.WINDOWS and not tunnel.has_wintun(exe) and isinstance(self.vpn, tunnel.Tunnel):
            return None

        config = tunnel.profile(server) + tunnel.shadow_tunnel_options()
        phys_gw: str | None = None
        added_bypass = False
        shadow = self._new_shadow_tunnel()
        try:
            checkpoint(cancel)
            if not self.split_mode:
                phys_gw, _phys_iface = tunnel.find_physical_default_gateway(exclude_local_ip=self.vpn.local)
                if not phys_gw:
                    return None
                added_bypass = tunnel.add_host_bypass_route(server.ip, phys_gw)
                if not added_bypass:
                    return None

            shadow.start(exe, config, login, cancel)
            if not shadow.local:
                return None
            # Guard against internal 10.x.y.z IP collision with active Tunnel #1 or baseline ISP
            if shadow.local == self.vpn.local or shadow.local in self.baseline.values():
                return None
            if not self.vpn.alive():
                return None

            if_index = tunnel.find_interface_index_for_ip(shadow.local)
            if cancel.wait(probes.INTERVAL):
                raise InterruptedError

            if probe_type in ('icmp', 'tcp'):
                try:
                    stats = autodetect.measure_custom_target(
                        target_ip,
                        probe_type,
                        cancel,
                        port=probe_port,
                        count=samples,
                        name=target,
                        source_ip=shadow.local,
                        if_index=if_index,
                    )
                except TypeError:
                    stats = autodetect.measure_custom_target(
                        target_ip,
                        probe_type,
                        cancel,
                        port=probe_port,
                        count=samples,
                        name=target,
                    )
            else:
                try:
                    stats = probes.measure(
                        {target: target_ip},
                        cancel,
                        samples,
                        source_ip=shadow.local,
                        if_index=if_index,
                    )[target]
                except TypeError:
                    stats = probes.measure({target: target_ip}, cancel, samples)[target]

            return stats if stats.samples else None
        except InterruptedError:
            raise
        except (LoginError, RouteError, CleanupError, OSError):
            return None
        finally:
            try:
                shadow.stop()
            except Exception:
                pass
            if added_bypass:
                try:
                    tunnel.delete_host_bypass_route(server.ip, phys_gw)
                except Exception:
                    pass
            self._last_vpn_disconnect = time.monotonic()

    def _new_shadow_tunnel(self):
        return tunnel.Tunnel()

    def compare(self, servers: list[Server], login, cancel: Event, riot=''):
        if self.active or self.vpn.proc is not None:
            raise RouteError('비교하기 전에 현재 연결을 해제하세요.')
        checkpoint(cancel)
        exe = tunnel.ready() if servers else None
        if servers and login is None:
            raise LoginError('먼저 서비스 계정을 저장하세요.')
        self.initialize(riot)
        checkpoint(cancel)
        self.notify('begin', dict(self.addresses))
        self.notify('step', DIRECT, 0)
        result = measure(self.addresses, cancel)
        if self.routes() != self.baseline:
            raise RouteError('측정 중 기본 경로가 바뀌었습니다. 다시 시도하세요.')
        self.notify('result', DIRECT, result)
        failures = 0
        for index, server in enumerate(servers, 1):
            checkpoint(cancel)
            if self.routes() != self.baseline:
                raise RouteError('네트워크가 변경되어 비교를 중단했습니다.')
            self.notify('step', server.host, index)
            try:
                self._open(server, login, cancel, exe)
                self.notify('testing', server.host)
                if cancel.wait(probes.INTERVAL):
                    raise InterruptedError
                result = measure(self.addresses, cancel)
                if not self.vpn.routed(self.addresses):
                    raise RouteError('측정 중 VPN이 끊어져 결과를 제외했습니다.')
                if not any(v.samples for v in result.values()):
                    raise RouteError('연결 후 모든 목적지가 무응답입니다. 결과를 제외했습니다.')
                self.notify('result', server.host, result)
            except (LoginError, InterruptedError, CleanupError):
                raise
            except (RouteError, OSError) as exc:
                failures += 1
                message = str(exc) if isinstance(exc, RouteError) else 'OpenVPN 통신 오류'
                self.notify('failed', server.host, message)
            finally:
                self.disconnect()
        checkpoint(cancel)
        return failures
