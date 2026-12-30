//! Read the Windows routing decision, not just OpenVPN's control-channel status.
use std::net::{Ipv4Addr, UdpSocket};
use windows_sys::Win32::{
    NetworkManagement::IpHelper::*,
    Networking::WinSock::{AF_INET, MIB_IPPROTO_NETMGMT, SOCKADDR_INET},
};

fn addr(ip: Ipv4Addr) -> u32 {
    u32::from_ne_bytes(ip.octets())
}

pub fn interface(ip: Ipv4Addr) -> Option<u32> {
    // A variable-length array of 32-bit-aligned MIB_IPADDRROW_XP records follows the count.
    let mut bytes = 0;
    unsafe {
        GetIpAddrTable(std::ptr::null_mut(), &mut bytes, 0);
    }
    let mut table = vec![0u32; (bytes as usize).div_ceil(4)];
    if table.is_empty() || unsafe { GetIpAddrTable(table.as_mut_ptr().cast(), &mut bytes, 0) } != 0
    {
        return None;
    }
    let count = table[0] as usize;
    if count > (table.len() - 1) * 4 / size_of::<MIB_IPADDRROW_XP>() {
        return None;
    }
    let rows = unsafe {
        std::slice::from_raw_parts(table[1..].as_ptr().cast::<MIB_IPADDRROW_XP>(), count)
    };
    rows.iter()
        .find(|r| r.dwAddr == addr(ip))
        .map(|r| r.dwIndex)
}

pub fn local(ip: Ipv4Addr) -> Option<Ipv4Addr> {
    let socket = UdpSocket::bind((Ipv4Addr::UNSPECIFIED, 0)).ok()?;
    socket.connect((ip, 443)).ok()?; // UDP connect selects a route without sending a packet.
    match socket.local_addr().ok()?.ip() {
        std::net::IpAddr::V4(v) => Some(v),
        _ => None,
    }
}

pub fn counters(index: u32) -> Option<(u64, u64)> {
    let mut row: MIB_IF_ROW2 = unsafe { std::mem::zeroed() };
    row.InterfaceIndex = index;
    (unsafe { GetIfEntry2(&mut row) } == 0).then_some((row.InOctets, row.OutOctets))
}

/// Remember the original path to a *backup VPN server* before a full connection redirects IPv4.
#[derive(Clone, Copy)]
pub struct Path(MIB_IPFORWARDROW);
impl Path {
    pub fn capture(ip: Ipv4Addr) -> Option<Self> {
        let mut row = unsafe { std::mem::zeroed() };
        if unsafe { GetBestRoute(addr(ip), 0, &mut row) } != 0 || row.dwForwardNextHop == 0 {
            return None;
        }
        row.dwForwardDest = addr(ip);
        Some(Self(row))
    }

    pub fn bypass(self) -> Option<Bypass> {
        // Do not borrow or delete someone else's route, even on a failed probe.
        let address = |ip| {
            let mut a: SOCKADDR_INET = unsafe { std::mem::zeroed() };
            a.Ipv4.sin_family = AF_INET;
            a.Ipv4.sin_addr.S_un.S_addr = ip;
            a
        };
        let mut row = unsafe { std::mem::zeroed() };
        unsafe { InitializeIpForwardEntry(&mut row) };
        row.InterfaceIndex = self.0.dwForwardIfIndex;
        row.NextHop = address(self.0.dwForwardNextHop);
        row.DestinationPrefix.Prefix = address(self.0.dwForwardDest);
        row.DestinationPrefix.PrefixLength = 32;
        row.Metric = 1;
        // This route uses the physical interface, which survives an app crash.
        // Give Windows a cleanup deadline as a backstop to the guard below.
        row.ValidLifetime = 120;
        row.PreferredLifetime = 120;
        row.Protocol = MIB_IPPROTO_NETMGMT;
        if unsafe { CreateIpForwardEntry2(&row) } != 0 {
            return None;
        }
        let guard = Bypass(row);
        let ip = Ipv4Addr::from(self.0.dwForwardDest.to_ne_bytes());
        (Self::capture(ip)?.0.dwForwardIfIndex == self.0.dwForwardIfIndex).then_some(guard)
    }
}

pub struct Bypass(MIB_IPFORWARD_ROW2);
impl Drop for Bypass {
    fn drop(&mut self) {
        unsafe {
            DeleteIpForwardEntry2(&self.0);
        }
    }
}

#[test]
fn reads_loopback_adapter() {
    let ip = Ipv4Addr::LOCALHOST;
    assert_eq!(local(ip), Some(ip));
    assert!(counters(interface(ip).unwrap()).is_some());
}
