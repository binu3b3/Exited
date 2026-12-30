//! Native UDP GameLift (port 7770), Win32 ICMP (IcmpSendEcho/2Ex), and TCP latency probes.

use crate::catalog::is_public_ipv4;
use rand::Rng;
use serde::Serialize;
use socket2::{Domain, Socket, Type};
use std::collections::HashMap;
use std::net::{IpAddr, Ipv4Addr, SocketAddr, ToSocketAddrs, UdpSocket};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

pub const GAMELIFT_PORT: u16 = 7770;
pub const PROBE_TIMEOUT: Duration = Duration::from_millis(1000);
pub const PROBE_INTERVAL: Duration = Duration::from_millis(350);

pub const TARGETS: &[(&str, &str)] = &[
    ("Tokyo", "gamelift-ping.ap-northeast-1.api.aws"),
    ("Seoul", "gamelift-ping.ap-northeast-2.api.aws"),
    ("Singapore", "gamelift-ping.ap-southeast-1.api.aws"),
    ("Oregon", "gamelift-ping.us-west-2.api.aws"),
    ("N. California", "gamelift-ping.us-west-1.api.aws"),
    ("Chicago", "gamelift-ping-chi.us-east-1.api.aws"),
    ("Osaka", "gamelift-ping.ap-northeast-3.api.aws"),
    ("Hong Kong", "gamelift-ping.ap-east-1.api.aws"),
    ("Los Angeles", "gamelift-ping-lax.us-west-2.api.aws"),
    ("Sydney", "gamelift-ping.ap-southeast-2.api.aws"),
    ("Frankfurt", "gamelift-ping.eu-central-1.api.aws"),
    ("London", "gamelift-ping.eu-west-2.api.aws"),
];

pub fn target_host(region: &str) -> Option<&'static str> {
    TARGETS.iter().find(|(k, _)| *k == region).map(|(_, v)| *v)
}

#[derive(Debug, Clone, Serialize)]
pub struct Stats {
    pub sent: usize,
    pub samples: Vec<f64>,
}

impl Stats {
    pub fn median(&self) -> Option<f64> {
        if self.samples.is_empty() {
            return None;
        }
        let mut s = self.samples.clone();
        s.sort_by(|a, b| a.total_cmp(b));
        let mid = s.len() / 2;
        if s.len() % 2 == 1 {
            Some(s[mid])
        } else {
            Some((s[mid - 1] + s[mid]) * 0.5)
        }
    }

    pub fn p95(&self) -> Option<f64> {
        if self.samples.is_empty() {
            return None;
        }
        let mut s = self.samples.clone();
        s.sort_by(|a, b| a.total_cmp(b));
        let idx = ((0.95 * s.len() as f64).ceil() as usize)
            .saturating_sub(1)
            .min(s.len() - 1);
        Some(s[idx])
    }

    pub fn jitter(&self) -> Option<f64> {
        if self.samples.len() < 2 {
            return None;
        }
        let sum: f64 = self.samples.windows(2).map(|w| (w[1] - w[0]).abs()).sum();
        Some(sum / (self.samples.len() - 1) as f64)
    }

    pub fn loss(&self) -> f64 {
        if self.sent == 0 {
            return 100.0;
        }
        let lost = self.sent.saturating_sub(self.samples.len());
        (lost as f64 * 100.0) / self.sent as f64
    }
}

pub fn round1(v: f64) -> f64 {
    (v * 10.0).round() / 10.0
}

pub fn resolve_ipv4(host: &str, port: u16) -> Option<String> {
    if is_public_ipv4(host) {
        return Some(host.to_string());
    }
    let addrs = (host, port).to_socket_addrs().ok()?;
    for sa in addrs {
        if let IpAddr::V4(v4) = sa.ip() {
            let s = v4.to_string();
            if is_public_ipv4(&s) {
                return Some(s);
            }
        }
    }
    None
}

#[cfg(windows)]
fn set_unicast_if(sock: &UdpSocket, if_index: u32) -> std::io::Result<()> {
    use std::os::windows::io::AsRawSocket;
    use windows_sys::Win32::Networking::WinSock::{setsockopt, IPPROTO_IP, IP_UNICAST_IF};
    let val = if_index.to_be();
    let result = unsafe {
        setsockopt(
            sock.as_raw_socket() as _,
            IPPROTO_IP,
            IP_UNICAST_IF,
            &val as *const u32 as *const u8,
            std::mem::size_of::<u32>() as i32,
        )
    };
    if result == 0 {
        Ok(())
    } else {
        Err(std::io::Error::last_os_error())
    }
}

fn bind_udp(source_ip: Option<&str>, if_index: Option<u32>) -> std::io::Result<UdpSocket> {
    let bind_addr = match source_ip {
        Some(ip) => format!("{ip}:0"),
        None => "0.0.0.0:0".to_string(),
    };
    let sock = UdpSocket::bind(&bind_addr)?;
    #[cfg(windows)]
    if let Some(idx) = if_index {
        set_unicast_if(&sock, idx)?;
    }
    #[cfg(not(windows))]
    let _ = if_index;
    Ok(sock)
}

/// Send a single AWS GameLift UDP 7770 echo probe and return RTT in ms.
pub fn probe_gamelift_once(
    ip: &str,
    timeout: Duration,
    source_ip: Option<&str>,
    if_index: Option<u32>,
) -> Option<f64> {
    let target: Ipv4Addr = ip.parse().ok()?;
    let sock = bind_udp(source_ip, if_index).ok()?;
    sock.connect(SocketAddr::from((target, GAMELIFT_PORT)))
        .ok()?;
    let token: u32 = rand::thread_rng().gen();
    let payload = format!("ping:{token:08x}:0");
    let start = Instant::now();
    sock.send(payload.as_bytes()).ok()?;
    let mut buf = [0u8; 512];
    while start.elapsed() < timeout {
        let rem = timeout.saturating_sub(start.elapsed());
        sock.set_read_timeout(Some(rem)).ok()?;
        match sock.recv(&mut buf) {
            Ok(n) if &buf[..n] == payload.as_bytes() => {
                return Some(start.elapsed().as_secs_f64() * 1000.0);
            }
            Ok(_) => continue,
            Err(_) => return None,
        }
    }
    None
}

/// Native Windows ICMP echo via `IcmpSendEcho` / `IcmpSendEcho2Ex` (zero ping.exe subprocesses!).
#[cfg(windows)]
pub fn win32_icmp_ping(ip: &str, timeout_ms: u32, source_ip: Option<&str>) -> Option<f64> {
    use windows_sys::Win32::Foundation::INVALID_HANDLE_VALUE;
    use windows_sys::Win32::NetworkManagement::IpHelper::{
        IcmpCloseHandle, IcmpCreateFile, IcmpSendEcho, IcmpSendEcho2Ex, ICMP_ECHO_REPLY,
    };

    let dst: Ipv4Addr = ip.parse().ok()?;
    let dst_u32 = u32::from_ne_bytes(dst.octets());
    let handle = unsafe { IcmpCreateFile() };
    if handle.is_null() || handle == INVALID_HANDLE_VALUE {
        return None;
    }

    let payload = b"exited3p";
    let reply_size = std::mem::size_of::<ICMP_ECHO_REPLY>() + payload.len() + 32;
    let mut reply_buf = vec![0u8; reply_size];

    let count = unsafe {
        if let Some(src_s) = source_ip {
            if let Ok(src) = src_s.parse::<Ipv4Addr>() {
                let src_u32 = u32::from_ne_bytes(src.octets());
                IcmpSendEcho2Ex(
                    handle,
                    std::ptr::null_mut(),
                    None,
                    std::ptr::null(),
                    src_u32,
                    dst_u32,
                    payload.as_ptr() as _,
                    payload.len() as u16,
                    std::ptr::null(),
                    reply_buf.as_mut_ptr() as _,
                    reply_size as u32,
                    timeout_ms,
                )
            } else {
                0
            }
        } else {
            IcmpSendEcho(
                handle,
                dst_u32,
                payload.as_ptr() as _,
                payload.len() as u16,
                std::ptr::null(),
                reply_buf.as_mut_ptr() as _,
                reply_size as u32,
                timeout_ms,
            )
        }
    };
    unsafe {
        IcmpCloseHandle(handle);
    }

    if count == 0 {
        return None;
    }
    let reply = unsafe { std::ptr::read_unaligned(reply_buf.as_ptr() as *const ICMP_ECHO_REPLY) };
    if reply.Status == 0 {
        Some(reply.RoundTripTime as f64)
    } else {
        None
    }
}

#[cfg(not(windows))]
pub fn win32_icmp_ping(_ip: &str, _timeout_ms: u32, _source_ip: Option<&str>) -> Option<f64> {
    None
}

/// Fast TCP connect RTT probe (fallback or explicit TCP custom server).
pub fn probe_tcp_once(
    ip: &str,
    port: u16,
    timeout: Duration,
    source_ip: Option<&str>,
) -> Option<f64> {
    let dst: Ipv4Addr = ip.parse().ok()?;
    let addr = SocketAddr::from((dst, port));
    let sock = Socket::new(Domain::IPV4, Type::STREAM, None).ok()?;
    if let Some(src) = source_ip {
        let local = SocketAddr::from((src.parse::<Ipv4Addr>().ok()?, 0));
        sock.bind(&local.into()).ok()?;
    }
    let start = Instant::now();
    sock.connect_timeout(&addr.into(), timeout).ok()?;
    Some((start.elapsed().as_secs_f64() * 1000.0).max(0.1))
}

#[derive(Clone, Copy, Debug)]
pub enum Protocol {
    Icmp,
    Tcp(u16),
    GameLift,
}

#[derive(Clone, Copy, Debug)]
pub struct Target {
    pub ip: Ipv4Addr,
    pub protocol: Protocol,
}

impl Target {
    pub fn sample(self, source: Option<Ipv4Addr>) -> Option<f64> {
        let ip = self.ip.to_string();
        let local = source.map(|s| s.to_string());
        let src = local.as_deref();
        match self.protocol {
            Protocol::Icmp => win32_icmp_ping(&ip, 900, src),
            Protocol::Tcp(port) => probe_tcp_once(&ip, port, Duration::from_millis(900), src),
            Protocol::GameLift => {
                let interface = match source {
                    Some(addr) => Some(crate::network::interface(addr)?),
                    None => None,
                };
                probe_gamelift_once(&ip, PROBE_TIMEOUT, src, interface)
            }
        }
    }

    pub fn measure(
        self,
        count: usize,
        cancel: &AtomicBool,
        source: Option<Ipv4Addr>,
        mut on_sample: impl FnMut(usize, Option<f64>),
    ) -> Result<Stats, String> {
        let mut sent = 0;
        let mut samples = Vec::with_capacity(count);
        for seq in 0..count {
            if cancel.load(Ordering::Relaxed) {
                return Err("cancelled".into());
            }
            let start = Instant::now();
            sent += 1;
            let rtt = self.sample(source);
            if let Some(ms) = rtt {
                samples.push(ms);
            }
            on_sample(seq, rtt.map(round1));
            if seq + 1 < count {
                let wait = PROBE_INTERVAL.saturating_sub(start.elapsed());
                std::thread::sleep(wait);
            }
        }
        Ok(Stats { sent, samples })
    }
}

/// Pick the best route with <10% loss and lowest median RTT (tie-breaking on p95, jitter, loss).
pub fn pick_best_route(results: &HashMap<String, Stats>) -> Option<String> {
    let mut valid: Vec<(&String, &Stats, f64)> = results
        .iter()
        .filter_map(|(k, st)| {
            let med = st.median()?;
            if st.loss() <= 10.0 {
                Some((k, st, med))
            } else {
                None
            }
        })
        .collect();
    valid.sort_by(|a, b| {
        a.2.total_cmp(&b.2)
            .then_with(|| {
                a.1.p95()
                    .unwrap_or(f64::INFINITY)
                    .total_cmp(&b.1.p95().unwrap_or(f64::INFINITY))
            })
            .then_with(|| {
                a.1.jitter()
                    .unwrap_or(f64::INFINITY)
                    .total_cmp(&b.1.jitter().unwrap_or(f64::INFINITY))
            })
            .then_with(|| a.1.loss().total_cmp(&b.1.loss()))
            .then_with(|| (a.0 != "direct").cmp(&(b.0 != "direct")))
            .then_with(|| a.0.cmp(b.0))
    });
    valid.first().map(|(k, _, _)| (*k).clone())
}
