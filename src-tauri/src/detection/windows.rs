//! Read-only local Windows signals. No debugger access, injection, or persistent trace.

use super::{game_port, public, Flows};
use socket2::{Domain, Socket, Type};
use std::collections::HashMap;
use std::ffi::c_void;
use std::mem::{size_of, zeroed};
use std::net::{Ipv4Addr, SocketAddrV4};
use std::os::windows::io::{AsRawSocket, FromRawHandle, OwnedHandle};
use std::path::PathBuf;
use std::ptr::null_mut;
use std::time::{Duration, Instant};
use windows_sys::Win32::{
    Foundation::{ERROR_INSUFFICIENT_BUFFER, FILETIME, HANDLE, INVALID_HANDLE_VALUE},
    NetworkManagement::IpHelper::*,
    Networking::WinSock::*,
    System::{Diagnostics::ToolHelp::*, Threading::*},
};

#[link(name = "kernel32")]
extern "system" {
    fn ProcessIdToSessionId(pid: u32, session: *mut u32) -> i32;
}

#[link(name = "ntdll")]
extern "system" {
    fn NtQueryInformationProcess(
        process: HANDLE,
        class: u32,
        buffer: *mut c_void,
        length: u32,
        written: *mut u32,
    ) -> i32;
}

fn session(pid: u32) -> Option<u32> {
    let mut id = 0;
    (unsafe { ProcessIdToSessionId(pid, &mut id) } != 0).then_some(id)
}

pub(super) fn processes() -> Vec<(u32, String)> {
    let mut out = Vec::new();
    let Some(ours) = session(std::process::id()) else {
        return out;
    };
    unsafe {
        let raw = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
        if raw == INVALID_HANDLE_VALUE {
            return out;
        }
        let _snapshot = OwnedHandle::from_raw_handle(raw);
        let mut entry: PROCESSENTRY32W = zeroed();
        entry.dwSize = size_of::<PROCESSENTRY32W>() as u32;
        let mut ok = Process32FirstW(raw, &mut entry);
        while ok != 0 {
            let pid = entry.th32ProcessID;
            if pid != 0 && session(pid) == Some(ours) {
                let name = entry
                    .szExeFile
                    .split(|c| *c == 0)
                    .next()
                    .unwrap_or_default();
                out.push((pid, String::from_utf16_lossy(name)));
            }
            ok = Process32NextW(raw, &mut entry);
        }
    }
    out
}

pub(super) struct Image {
    pub path: PathBuf,
    pub started: u64,
    pub league_args: Option<String>,
}

pub(super) fn image(pid: u32, name: &str) -> Option<Image> {
    unsafe {
        let raw = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if raw.is_null() {
            return None;
        }
        let _process = OwnedHandle::from_raw_handle(raw);
        let mut path = [0u16; 1024];
        let mut len = path.len() as u32;
        if QueryFullProcessImageNameW(raw, 0, path.as_mut_ptr(), &mut len) == 0 {
            return None;
        }
        let path = PathBuf::from(String::from_utf16_lossy(&path[..len as usize]));
        if !path.file_name()?.to_str()?.eq_ignore_ascii_case(name) {
            return None;
        }
        let mut creation: FILETIME = zeroed();
        let (mut exit, mut kernel, mut user) = (zeroed(), zeroed(), zeroed());
        if GetProcessTimes(raw, &mut creation, &mut exit, &mut kernel, &mut user) == 0 {
            return None;
        }
        let started =
            (u64::from(creation.dwHighDateTime) << 32) | u64::from(creation.dwLowDateTime);
        let league_args = if name.eq_ignore_ascii_case("League of Legends.exe") {
            league_command_line(raw)
        } else {
            None
        };
        Some(Image {
            path,
            started,
            league_args,
        })
    }
}

// ProcessCommandLineInformation returns a UNICODE_STRING in the caller's buffer.
// Never follow a remote pointer or expose the command line (it can contain tokens).
fn league_command_line(raw: HANDLE) -> Option<String> {
    const PROCESS_COMMAND_LINE_INFORMATION: u32 = 60;
    let mut data = vec![0usize; 1 + 65536 / size_of::<usize>()];
    let size = std::mem::size_of_val(data.as_slice());
    let mut written = 0;
    let status = unsafe {
        NtQueryInformationProcess(
            raw,
            PROCESS_COMMAND_LINE_INFORMATION,
            data.as_mut_ptr().cast(),
            size as u32,
            &mut written,
        )
    };
    if status < 0 || written as usize > size {
        return None;
    }
    let len = data[0] as u16 as usize;
    let offset = data[1].checked_sub(data.as_ptr() as usize)?;
    if offset % 2 != 0 || len % 2 != 0 || offset.checked_add(len)? > written as usize {
        return None;
    }
    let text =
        unsafe { std::slice::from_raw_parts(data.as_ptr().cast::<u16>().add(offset / 2), len / 2) };
    Some(String::from_utf16_lossy(text))
}

// All three IPv4 tables have a DWORD count followed by DWORD-aligned integer rows.
// Heap storage is aligned for the OS and retries handle table growth between calls.
// Safety: R must be the matching DWORD-aligned plain integer MIB row. The
// query must not write more than the byte count provided in its second argument.
unsafe fn table<R: Copy>(query: impl Fn(*mut c_void, *mut u32) -> u32) -> Vec<R> {
    let mut bytes = 16384u32;
    for _ in 0..3 {
        if !(4..=16_777_216).contains(&bytes) {
            break;
        }
        let mut buf = vec![0u32; (bytes as usize).div_ceil(4)];
        match query(buf.as_mut_ptr().cast(), &mut bytes) {
            ERROR_INSUFFICIENT_BUFFER => continue,
            0 => {
                let count = buf[0] as usize;
                if count > (buf.len() - 1) * 4 / size_of::<R>() {
                    break;
                }
                // The private call sites select the matching repr(C) MIB row (all bit patterns valid).
                return unsafe {
                    std::slice::from_raw_parts(buf[1..].as_ptr().cast::<R>(), count).to_vec()
                };
            }
            _ => break,
        }
    }
    Vec::new()
}

pub(super) fn tcp() -> HashMap<u32, Vec<SocketAddrV4>> {
    let rows = unsafe {
        table::<MIB_TCPROW_OWNER_PID>(|p, n| {
            GetExtendedTcpTable(p, n, 0, AF_INET as u32, TCP_TABLE_OWNER_PID_ALL, 0)
        })
    };
    let mut out: HashMap<u32, Vec<SocketAddrV4>> = HashMap::new();
    for row in rows {
        let ip = Ipv4Addr::from(row.dwRemoteAddr.to_ne_bytes());
        let port = u16::from_be(row.dwRemotePort as u16);
        if row.dwState == MIB_TCP_STATE_ESTAB as u32 && port != 0 && public(ip) {
            out.entry(row.dwOwningPid)
                .or_default()
                .push(SocketAddrV4::new(ip, port));
        }
    }
    out
}

pub(super) type Ports = HashMap<u16, (u32, Ipv4Addr)>;

pub(super) fn udp_ports() -> Ports {
    let rows = unsafe {
        table::<MIB_UDPROW_OWNER_PID>(|p, n| {
            GetExtendedUdpTable(p, n, 0, AF_INET as u32, UDP_TABLE_OWNER_PID, 0)
        })
    };
    let mut out = Ports::new();
    for row in rows {
        let port = u16::from_be(row.dwLocalPort as u16);
        let ip = Ipv4Addr::from(row.dwLocalAddr.to_ne_bytes());
        // Never attribute a shared UDP port to an arbitrary process.
        out.entry(port)
            .and_modify(|owner| owner.0 = 0)
            .or_insert((row.dwOwningPid, ip));
    }
    out.retain(|port, (pid, ip)| *pid != 0 && *port != 0 && !ip.is_loopback());
    out
}

fn local_socket(ip: Ipv4Addr) -> Option<Socket> {
    let s = Socket::new(Domain::IPV4, Type::from(SOCK_RAW), None).ok()?;
    s.bind(&SocketAddrV4::new(ip, 0).into()).ok()?;
    let mut returned = 0;
    // IP-level only, never put the NIC in promiscuous mode.
    let mode = RCVALL_IPLEVEL;
    let rc = unsafe {
        WSAIoctl(
            s.as_raw_socket() as SOCKET,
            SIO_RCVALL,
            (&mode as *const i32).cast(),
            4,
            null_mut(),
            0,
            &mut returned,
            null_mut(),
            None,
        )
    };
    if rc != 0 {
        return None;
    }
    s.set_nonblocking(true).ok()?;
    Some(s)
}

/// Windows doesn't expose UDP peers through IP Helper. Sample briefly on the
/// polling thread only while a candidate owns an unambiguous UDP port. Avoid
/// background capture and stale receive queues between polls. Requires elevation.
pub(super) fn sample(ports: &Ports) -> Flows {
    let mut flows = Flows::default();
    if ports.is_empty() {
        return flows;
    }
    let rows = unsafe { table::<MIB_IPADDRROW_XP>(|p, n| GetIpAddrTable(p.cast(), n, 0)) };
    let sockets: Vec<_> = rows
        .into_iter()
        .map(|r| Ipv4Addr::from(r.dwAddr.to_ne_bytes()))
        .filter(|ip| !ip.is_unspecified() && !ip.is_loopback() && !ip.is_link_local())
        .filter_map(|ip| Some((ip, local_socket(ip)?)))
        .collect();
    let mut fds: Vec<_> = sockets
        .iter()
        .map(|(_, s)| WSAPOLLFD {
            fd: s.as_raw_socket() as SOCKET,
            events: POLLRDNORM,
            revents: 0,
        })
        .collect();
    let start = Instant::now();
    let mut packet = [0u8; 2048];
    // Hard read budget even under heavy unrelated downloads. No payload is
    // parsed, passed out of this function, or retained between samples.
    let mut budget = 4096;
    while !fds.is_empty() && budget > 0 && start.elapsed() < Duration::from_millis(400) {
        if unsafe { WSAPoll(fds.as_mut_ptr(), fds.len() as u32, 40) } < 0 {
            break;
        }
        for (fd, (ip, _)) in fds.iter().zip(&sockets) {
            if fd.revents & (POLLERR | POLLNVAL | POLLHUP) != 0 {
                return flows;
            }
            if fd.revents & POLLRDNORM == 0 {
                continue;
            }
            for _ in 0..64 {
                if budget == 0 {
                    break;
                }
                budget -= 1;
                let n = unsafe { recv(fd.fd, packet.as_mut_ptr(), packet.len() as i32, 0) };
                if n <= 0 {
                    break;
                }
                if let Some((pid, peer, bytes, incoming)) =
                    udp_header(&packet[..n as usize], *ip, ports)
                {
                    flows.record(pid, peer, bytes, incoming, start.elapsed());
                }
            }
        }
    }
    flows
}

fn udp_header(
    pkt: &[u8],
    local: Ipv4Addr,
    ports: &Ports,
) -> Option<(u32, SocketAddrV4, u16, bool)> {
    if pkt.len() < 28 || pkt[0] >> 4 != 4 || pkt[9] != 17 {
        return None;
    }
    let word = |i| u16::from_be_bytes([pkt[i], pkt[i + 1]]);
    let h = (pkt[0] as usize & 15) * 4;
    if h < 20 || pkt.len() < h + 8 || word(6) & 0x3fff != 0 {
        return None;
    }
    let bytes = word(h + 4);
    if bytes < 8 || h + bytes as usize != word(2) as usize || word(2) as usize > pkt.len() {
        return None;
    }
    let src = Ipv4Addr::new(pkt[12], pkt[13], pkt[14], pkt[15]);
    let dst = Ipv4Addr::new(pkt[16], pkt[17], pkt[18], pkt[19]);
    let (port, ip, remote) = if src == local {
        (word(h), dst, word(h + 2))
    } else if dst == local {
        (word(h + 2), src, word(h))
    } else {
        return None;
    };
    let &(pid, bound) = ports.get(&port)?;
    if (!bound.is_unspecified() && bound != local)
        || ip == local
        || !game_port(remote)
        || !public(ip)
    {
        return None;
    }
    Some((pid, SocketAddrV4::new(ip, remote), bytes, dst == local))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_local_unfragmented_udp_for_owned_ports() {
        let mut p = [
            0x45, 0, 0, 28, 0, 0, 0, 0, 64, 17, 0, 0, 192, 168, 0, 5, 146, 66, 152, 36, 0xcb, 0x20,
            0x69, 0x9b, 0, 8, 0, 0,
        ];
        let local = Ipv4Addr::new(192, 168, 0, 5);
        let ports = Ports::from([(52000, (7, Ipv4Addr::UNSPECIFIED))]);
        assert_eq!(
            udp_header(&p, local, &ports),
            Some((7, "146.66.152.36:27035".parse().unwrap(), 8, false))
        );
        assert_eq!(udp_header(&p, local, &Ports::new()), None);
        for n in 0..p.len() {
            assert_eq!(udp_header(&p[..n], local, &ports), None);
        }
        p[6] = 0x20;
        assert_eq!(udp_header(&p, local, &ports), None);
        p[6] = 0;
        p[22..24].copy_from_slice(&443u16.to_be_bytes());
        assert_eq!(udp_header(&p, local, &ports), None);
    }
}
