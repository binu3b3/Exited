//! Destination hints only. A game pod or Valve directory match always overrides GeoIP.
use serde::Deserialize;
use std::{
    io::Read,
    net::{Ipv4Addr, SocketAddrV4},
    sync::mpsc,
    time::Duration,
};

fn known(ip: Ipv4Addr) -> Option<&'static str> {
    match ip.octets() {
        [104, 160, 131 | 132, _] | [192, 64, 170, _] => Some("Chicago"),
        [104, 160, 141, _] => Some("Amsterdam"),
        [104, 160, 142, _] => Some("Frankfurt"),
        [104, 160, 154, _] => Some("Tokyo"),
        [104, 160, 156, _] => Some("Sydney"),
        [110, 45, 191, _] | [103, 240, 227, _] => Some("Seoul"),
        _ => None,
    }
}
fn hostname_hint(host: &str) -> Option<&'static str> {
    for label in host.split('.') {
        let aws = match label {
            "us-west-1" => Some("N. California"),
            "us-west-2" => Some("Oregon"),
            "us-east-1" => Some("Ashburn"),
            "ap-northeast-1" => Some("Tokyo"),
            "ap-northeast-2" => Some("Seoul"),
            "ap-northeast-3" => Some("Osaka"),
            "ap-southeast-1" => Some("Singapore"),
            "ap-southeast-2" => Some("Sydney"),
            "ap-east-1" => Some("Hong Kong"),
            "eu-central-1" => Some("Frankfurt"),
            "eu-west-2" => Some("London"),
            _ => None,
        };
        if aws.is_some() {
            return aws;
        }
        for part in label.split('-') {
            let city = match part.trim_end_matches(|c: char| c.is_ascii_digit()) {
                "sjc" | "sfo" | "norcal" => "N. California",
                "pdx" => "Oregon",
                "sea" => "Seattle",
                "lax" => "Los Angeles",
                "ord" | "chi" => "Chicago",
                "dfw" => "Dallas",
                "atl" => "Atlanta",
                "iad" => "Ashburn",
                "ewr" | "jfk" => "New York",
                "tyo" | "nrt" => "Tokyo",
                "kix" | "osa" => "Osaka",
                "icn" => "Seoul",
                "hkg" => "Hong Kong",
                "sin" => "Singapore",
                "syd" => "Sydney",
                "fra" => "Frankfurt",
                "lhr" => "London",
                "ams" => "Amsterdam",
                _ => continue,
            };
            return Some(city);
        }
    }
    None
}
fn reverse(ip: Ipv4Addr) -> Option<&'static str> {
    use windows_sys::Win32::Networking::WinSock::{getnameinfo, NI_NAMEREQD};
    let (tx, rx) = mpsc::channel();
    std::thread::spawn(move || {
        let addr = socket2::SockAddr::from(SocketAddrV4::new(ip, 0));
        let mut buf = [0u8; 1025];
        let rc = unsafe {
            getnameinfo(
                addr.as_ptr().cast(),
                addr.len(),
                buf.as_mut_ptr(),
                buf.len() as u32,
                std::ptr::null_mut(),
                0,
                NI_NAMEREQD as i32,
            )
        };
        if rc == 0 {
            let name = std::ffi::CStr::from_bytes_until_nul(&buf)
                .ok()
                .and_then(|s| s.to_str().ok());
            let _ = tx.send(name.and_then(|s| hostname_hint(&s.to_ascii_lowercase())));
        }
    });
    rx.recv_timeout(Duration::from_millis(600)).ok().flatten()
}

#[derive(Deserialize)]
struct Position {
    success: bool,
    latitude: f64,
    longitude: f64,
}
const HUBS: &[(&str, f64, f64)] = &[
    ("Tokyo", 35.68, 139.65),
    ("Osaka", 34.69, 135.5),
    ("Seoul", 37.56, 126.98),
    ("Singapore", 1.35, 103.82),
    ("Taipei", 25.03, 121.56),
    ("Hong Kong", 22.32, 114.17),
    ("Sydney", -33.87, 151.2),
    ("Mumbai", 19.08, 72.88),
    ("Seattle", 47.61, -122.33),
    ("Oregon", 45.52, -122.68),
    ("N. California", 37.34, -121.89),
    ("Los Angeles", 34.05, -118.24),
    ("Chicago", 41.88, -87.63),
    ("Dallas", 32.78, -96.8),
    ("Toronto", 43.65, -79.38),
    ("New York", 40.71, -74.01),
    ("Atlanta", 33.75, -84.39),
    ("Miami", 25.76, -80.19),
    ("Ashburn", 39.04, -77.49),
    ("Sao Paulo", -23.55, -46.63),
    ("London", 51.51, -0.13),
    ("Frankfurt", 50.11, 8.68),
    ("Amsterdam", 52.37, 4.9),
    ("Paris", 48.86, 2.35),
    ("Madrid", 40.42, -3.7),
    ("Warsaw", 52.23, 21.01),
    ("Stockholm", 59.33, 18.07),
    ("Istanbul", 41.01, 28.98),
];
fn closest(p: Position) -> Option<&'static str> {
    if !p.success || p.latitude.abs() > 90.0 || p.longitude.abs() > 180.0 {
        return None;
    }
    let distance = |lat: f64, lon: f64| {
        let a = 0.5 * (lat - p.latitude).to_radians();
        let b = 0.5 * (lon - p.longitude).to_radians();
        a.sin().powi(2) + lat.to_radians().cos() * p.latitude.to_radians().cos() * b.sin().powi(2)
    };
    HUBS.iter()
        .min_by(|a, b| distance(a.1, a.2).total_cmp(&distance(b.1, b.2)))
        .map(|h| h.0)
}
pub fn locate(ip: Ipv4Addr) -> Option<&'static str> {
    if !crate::catalog::is_public_ipv4(&ip.to_string()) {
        return None;
    }
    if let Some(hint) = known(ip).or_else(|| reverse(ip)) {
        return Some(hint);
    }
    // Same public-IP fallback as v0.2; no executable, account or session metadata.
    let client = reqwest::blocking::Client::builder()
        .timeout(Duration::from_millis(2500))
        .redirect(reqwest::redirect::Policy::none())
        .build()
        .ok()?;
    let response = client
        .get(format!("https://ipwho.is/{ip}"))
        .send()
        .ok()?
        .error_for_status()
        .ok()?;
    closest(serde_json::from_reader(response.take(32 * 1024)).ok()?)
}

#[test]
fn shared_riot_ranges_are_not_pinned_to_chicago() {
    assert_eq!(known(Ipv4Addr::new(192, 207, 0, 2)), None);
    assert_eq!(hostname_hint("node.sjc1.example"), Some("N. California"));
    assert_eq!(
        hostname_hint("ec2.us-west-2.compute.amazonaws.com"),
        Some("Oregon")
    );
    assert_eq!(
        closest(Position {
            success: true,
            latitude: 37.71,
            longitude: -122.0
        }),
        Some("N. California")
    );
    assert_eq!(locate(Ipv4Addr::LOCALHOST), None);
}
