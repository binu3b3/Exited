//! Windows ownership checks and adapter-scoped, nonpersistent IPv4 routes.
use socket2::{Domain, Socket, Type};
use std::collections::HashMap;
use std::io;
use std::mem::{size_of, zeroed};
use std::net::{Ipv4Addr, SocketAddrV4, TcpListener};
use std::os::windows::io::{AsRawHandle, AsRawSocket, FromRawHandle, OwnedHandle};
use std::process::Child;
use std::ptr::{null, null_mut};
use windows_sys::Win32::{
    Foundation::{
        GetLastError, ERROR_INSUFFICIENT_BUFFER, ERROR_NO_MORE_FILES, INVALID_HANDLE_VALUE,
        WAIT_OBJECT_0,
    },
    NetworkManagement::{IpHelper::*, Ndis::NET_LUID_LH},
    Networking::WinSock::{
        setsockopt, AF_INET, MIB_IPPROTO_NETMGMT, SOCKADDR_INET, SOL_SOCKET, SO_EXCLUSIVEADDRUSE,
    },
    System::{Diagnostics::ToolHelp::*, JobObjects::*, Threading::WaitForSingleObject},
};

pub(super) fn check_processes(allowed: Option<u32>) -> Result<(), String> {
    const ERROR: &str = "Could not check for existing OpenVPN processes.";
    unsafe {
        let snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
        if snapshot == INVALID_HANDLE_VALUE {
            return Err(ERROR.into());
        }
        let snapshot = OwnedHandle::from_raw_handle(snapshot);
        let mut entry: PROCESSENTRY32W = zeroed();
        entry.dwSize = size_of::<PROCESSENTRY32W>() as u32;
        if Process32FirstW(snapshot.as_raw_handle(), &mut entry) == 0 {
            return Err(ERROR.into());
        }
        let mut found = false;
        loop {
            let len = entry
                .szExeFile
                .iter()
                .position(|&c| c == 0)
                .unwrap_or(entry.szExeFile.len());
            let name = String::from_utf16_lossy(&entry.szExeFile[..len]);
            if name.eq_ignore_ascii_case("openvpn.exe") || name.eq_ignore_ascii_case("openvpn") {
                if Some(entry.th32ProcessID) != allowed {
                    return Err("Another OpenVPN process is running. Disconnect it first.".into());
                }
                found = true;
            }
            if Process32NextW(snapshot.as_raw_handle(), &mut entry) == 0 {
                if GetLastError() != ERROR_NO_MORE_FILES {
                    return Err(ERROR.into());
                }
                break;
            }
        }
        if allowed.is_some() && !found {
            return Err("The foreground VPN has exited.".into());
        }
    }
    Ok(())
}

// The child cannot leave --management-hold or even read a profile until assigned.
pub(super) fn kill_on_close(child: &Child) -> io::Result<OwnedHandle> {
    unsafe {
        let job = CreateJobObjectW(null(), null());
        if job.is_null() {
            return Err(io::Error::last_os_error());
        }
        let job = OwnedHandle::from_raw_handle(job);
        let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = zeroed();
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if SetInformationJobObject(
            job.as_raw_handle(),
            JobObjectExtendedLimitInformation,
            (&info as *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION).cast(),
            size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        ) == 0
            || AssignProcessToJobObject(job.as_raw_handle(), child.as_raw_handle()) == 0
        {
            return Err(io::Error::last_os_error());
        }
        Ok(job)
    }
}

pub(super) fn exited(child: &Child, millis: u32) -> bool {
    unsafe { WaitForSingleObject(child.as_raw_handle(), millis) == WAIT_OBJECT_0 }
}

pub(super) fn listener() -> io::Result<TcpListener> {
    let socket = Socket::new(Domain::IPV4, Type::STREAM, None)?;
    let enabled = 1i32;
    if unsafe {
        setsockopt(
            socket.as_raw_socket() as _,
            SOL_SOCKET,
            SO_EXCLUSIVEADDRUSE,
            (&enabled as *const i32).cast(),
            size_of::<i32>() as i32,
        )
    } != 0
    {
        return Err(io::Error::last_os_error());
    }
    socket.bind(&SocketAddrV4::new(Ipv4Addr::LOCALHOST, 0).into())?;
    socket.listen(1)?;
    socket.set_nonblocking(true)?;
    Ok(socket.into())
}

fn matches_pair(row: &MIB_TCPROW_OWNER_PID, pid: u32, peer: u16, listener: u16) -> bool {
    let loopback = u32::from_ne_bytes(Ipv4Addr::LOCALHOST.octets());
    row.dwOwningPid == pid
        && row.dwState == MIB_TCP_STATE_ESTAB as u32
        && row.dwLocalAddr == loopback
        && row.dwRemoteAddr == loopback
        && row.dwLocalPort as u16 == peer.to_be()
        && row.dwRemotePort as u16 == listener.to_be()
}

pub(super) fn owns_peer(pid: u32, peer: u16, listener: u16) -> Result<bool, String> {
    // DWORD count followed by DWORD-aligned MIB_TCPROW_OWNER_PID entries.
    // The table may have grown since the sizing call; retry with its new size.
    let mut words: Vec<u32> = Vec::new();
    let mut bytes = 0;
    for _ in 0..4 {
        let ptr = if words.is_empty() {
            null_mut()
        } else {
            words.as_mut_ptr().cast()
        };
        match unsafe {
            GetExtendedTcpTable(
                ptr,
                &mut bytes,
                0,
                AF_INET as u32,
                TCP_TABLE_OWNER_PID_CONNECTIONS,
                0,
            )
        } {
            ERROR_INSUFFICIENT_BUFFER => words.resize((bytes as usize).div_ceil(4), 0),
            0 if !words.is_empty() => {
                let count = words[0] as usize;
                if count > (words.len() - 1) * 4 / size_of::<MIB_TCPROW_OWNER_PID>() {
                    break;
                }
                let rows = unsafe { std::slice::from_raw_parts(words[1..].as_ptr().cast(), count) };
                return Ok(rows
                    .iter()
                    .any(|row| matches_pair(row, pid, peer, listener)));
            }
            _ => break,
        }
    }
    Err("Cannot verify OpenVPN management socket ownership.".into())
}

pub(super) fn interfaces() -> Result<Vec<(Ipv4Addr, u64)>, String> {
    unsafe {
        let mut table = null_mut();
        if GetUnicastIpAddressTable(AF_INET, &mut table) != 0 || table.is_null() {
            return Err("Cannot identify the VPN interface.".into());
        }
        // NetIO owns a variable-length table, valid until FreeMibTable.
        let rows =
            std::slice::from_raw_parts((*table).Table.as_ptr(), (*table).NumEntries as usize);
        let addresses = rows
            .iter()
            .map(|r| {
                (
                    Ipv4Addr::from(r.Address.Ipv4.sin_addr.S_un.S_addr.to_ne_bytes()),
                    r.InterfaceLuid.Value,
                )
            })
            .collect();
        FreeMibTable(table.cast());
        Ok(addresses)
    }
}

fn address(ip: Ipv4Addr) -> SOCKADDR_INET {
    let mut sa: SOCKADDR_INET = unsafe { zeroed() };
    sa.Ipv4.sin_family = AF_INET;
    sa.Ipv4.sin_addr.S_un.S_addr = u32::from_ne_bytes(ip.octets());
    sa
}

fn host_route(luid: u64, ip: Ipv4Addr) -> MIB_IPFORWARD_ROW2 {
    let mut row = unsafe { zeroed::<MIB_IPFORWARD_ROW2>() };
    unsafe { InitializeIpForwardEntry(&mut row) };
    row.InterfaceLuid = NET_LUID_LH { Value: luid };
    row.DestinationPrefix.Prefix = address(ip);
    row.DestinationPrefix.PrefixLength = 32;
    // Wintun is layer 3: specify the interface directly; no ARP or guessed .1 gateway.
    row.NextHop = address(Ipv4Addr::UNSPECIFIED);
    row.Metric = 1;
    row.Protocol = MIB_IPPROTO_NETMGMT;
    row
}

pub(super) struct Routes {
    luid: u64,
    preinstalled: std::collections::HashSet<Ipv4Addr>,
    owned: HashMap<Ipv4Addr, MIB_IPFORWARD_ROW2>,
}

impl Routes {
    pub(super) fn new(luid: u64) -> Self {
        Self {
            luid,
            preinstalled: std::collections::HashSet::new(),
            owned: HashMap::new(),
        }
    }

    pub(super) fn mark_preinstalled(&mut self, ips: &[Ipv4Addr]) {
        self.preinstalled.extend(ips.iter().copied());
    }

    pub(super) fn add(&mut self, ip: Ipv4Addr) -> Result<(), String> {
        if self.owned.contains_key(&ip) || self.preinstalled.contains(&ip) {
            return Ok(());
        }
        let row = host_route(self.luid, ip);
        let status = unsafe { CreateIpForwardEntry2(&row) };
        if status != 0 {
            // In particular, never adopt or later delete an existing route.
            return Err(format!(
                "Cannot install VPN host route for {ip} (Windows {status})."
            ));
        }
        let mut best = unsafe { zeroed() };
        let mut source = unsafe { zeroed() };
        let selected = unsafe {
            GetBestRoute2(null(), 0, null(), &address(ip), 0, &mut best, &mut source) == 0
                && best.InterfaceLuid.Value == self.luid
        };
        if !selected {
            unsafe {
                DeleteIpForwardEntry2(&row);
            }
            return Err(format!(
                "Windows did not select the VPN interface for {ip}."
            ));
        }
        self.owned.insert(ip, row);
        Ok(())
    }
}

impl Drop for Routes {
    fn drop(&mut self) {
        for row in self.owned.values() {
            unsafe {
                DeleteIpForwardEntry2(row);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn peer_requires_child_and_exact_reverse_socket_pair() {
        let addr = u32::from_ne_bytes([127, 0, 0, 1]);
        let row = MIB_TCPROW_OWNER_PID {
            dwOwningPid: 42,
            dwLocalAddr: addr,
            dwRemoteAddr: addr,
            dwLocalPort: 1244u16.to_be() as u32,
            dwRemotePort: 5533u16.to_be() as u32,
            dwState: MIB_TCP_STATE_ESTAB as u32,
        };
        assert!(matches_pair(&row, 42, 1244, 5533));
        assert!(!matches_pair(&row, 43, 1244, 5533));
        assert!(!matches_pair(&row, 42, 5533, 1244));
        assert!(!matches_pair(&row, 42, 1244, 5534));
    }
    #[test]
    fn split_route_targets_exactly_one_host_on_requested_interface() {
        let ip = Ipv4Addr::new(1, 2, 3, 4);
        let route = host_route(876, ip);
        assert_eq!(route.DestinationPrefix.PrefixLength, 32);
        unsafe {
            assert_eq!(route.InterfaceLuid.Value, 876);
            assert_eq!(
                route
                    .DestinationPrefix
                    .Prefix
                    .Ipv4
                    .sin_addr
                    .S_un
                    .S_addr
                    .to_ne_bytes(),
                ip.octets()
            );
            assert_eq!(route.NextHop.Ipv4.sin_addr.S_un.S_addr, 0);
        }
    }
}
