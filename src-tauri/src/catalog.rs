//! NordVPN standard OpenVPN UDP server catalog (v2 API).

use flate2::read::GzDecoder;
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};
use std::io::Read;
use std::net::Ipv4Addr;
use std::time::Duration;

pub const API_URL: &str = "https://api.nordvpn.com/v2/servers?limit=30000";
const MAX_COMPRESSED_BYTES: usize = 16 * 1024 * 1024;
const MAX_DECOMPRESSED_BYTES: usize = 64 * 1024 * 1024;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Server {
    pub host: String,
    pub ip: String,
    pub city: String,
    pub load: u32,
}

impl Server {
    pub fn label(&self) -> String {
        server_label(&self.host)
    }
}

pub fn server_label(host: &str) -> String {
    if host == "direct" {
        "Direct".to_string()
    } else {
        host.split('.').next().unwrap_or(host).to_ascii_uppercase()
    }
}

pub fn is_public_ipv4(ip: &str) -> bool {
    let Ok(addr) = ip.parse::<Ipv4Addr>() else {
        return false;
    };
    if addr.to_string() != ip {
        return false;
    }
    let o = addr.octets();
    // Exclude RFC1918, loopback, link-local, CGNAT (100.64.0.0/10), multicast, broadcast, unspecified, reserved
    !(addr.is_private()
        || addr.is_loopback()
        || addr.is_link_local()
        || addr.is_multicast()
        || addr.is_broadcast()
        || addr.is_unspecified()
        || (o[0] == 100 && (o[1] & 0xC0) == 64)
        || o[0] == 0
        || o[0] >= 240
        || (o[0] == 192 && o[1] == 0 && o[2] == 0)
        || (o[0] == 192 && o[1] == 0 && o[2] == 2)
        || (o[0] == 198 && (o[1] == 18 || o[1] == 19))
        || (o[0] == 198 && o[1] == 51 && o[2] == 100)
        || (o[0] == 203 && o[1] == 0 && o[2] == 113))
}

fn validate_hostname(raw: &str) -> Option<String> {
    if !raw.is_ascii() || raw.len() > 253 {
        return None;
    }
    let host = raw.to_ascii_lowercase();
    let prefix = host.strip_suffix(".nordvpn.com")?;
    if prefix.is_empty() || prefix.len() > 63 {
        return None;
    }
    let bytes = prefix.as_bytes();
    if !bytes[0].is_ascii_alphanumeric() || !bytes[bytes.len() - 1].is_ascii_alphanumeric() {
        return None;
    }
    if !bytes
        .iter()
        .all(|b| b.is_ascii_alphanumeric() || *b == b'-')
    {
        return None;
    }
    Some(host)
}

fn validate_city(raw: &str) -> Option<String> {
    let city = raw.trim();
    if city.is_empty() || city.bytes().any(|b| b < 32 || b == 127) {
        return None;
    }
    Some(city.to_string())
}

#[derive(Deserialize)]
struct RawPayload {
    servers: Vec<RawServer>,
    groups: Vec<RawIdItem>,
    locations: Vec<RawLocation>,
    technologies: Vec<RawIdItem>,
}

#[derive(Deserialize)]
struct RawIdItem {
    id: i64,
    identifier: Option<String>,
}

#[derive(Deserialize)]
struct RawLocation {
    id: i64,
    country: Option<RawCountry>,
}

#[derive(Deserialize)]
struct RawCountry {
    city: Option<RawCity>,
}

#[derive(Deserialize)]
struct RawCity {
    name: Option<String>,
}

#[derive(Deserialize)]
struct RawServer {
    hostname: Option<String>,
    station: Option<String>,
    status: Option<String>,
    load: Option<i64>,
    group_ids: Option<Vec<i64>>,
    location_ids: Option<Vec<i64>>,
    technologies: Option<Vec<RawServerTech>>,
    ips: Option<Vec<RawIpEntry>>,
}

#[derive(Deserialize)]
struct RawServerTech {
    id: i64,
    status: Option<String>,
}

#[derive(Deserialize)]
struct RawIpEntry {
    #[serde(rename = "type")]
    entry_type: Option<String>,
    ip: Option<RawIpVal>,
}

#[derive(Deserialize)]
struct RawIpVal {
    version: Option<i64>,
    ip: Option<String>,
}

pub fn parse_servers(json_bytes: &[u8]) -> Result<Vec<Server>, String> {
    let payload: RawPayload = serde_json::from_slice(json_bytes)
        .map_err(|e| format!("Invalid NordVPN catalog JSON: {e}"))?;

    let mut group_ids: HashMap<String, i64> = HashMap::new();
    for g in payload.groups {
        if let Some(id) = g.identifier {
            group_ids.insert(id, g.id);
        }
    }
    let mut tech_ids: HashMap<String, i64> = HashMap::new();
    for t in payload.technologies {
        if let Some(id) = t.identifier {
            tech_ids.insert(id, t.id);
        }
    }

    let Some(&standard_gid) = group_ids.get("legacy_standard") else {
        return Ok(Vec::new());
    };
    let Some(&ovpn_udp_tid) = tech_ids.get("openvpn_udp") else {
        return Ok(Vec::new());
    };

    let excluded_names = [
        "legacy_dedicated_ip",
        "legacy_double_vpn",
        "legacy_onion_over_vpn",
        "legacy_obfuscated_servers",
    ];
    let excluded_gids: HashSet<i64> = excluded_names
        .iter()
        .filter_map(|n| group_ids.get(*n).copied())
        .collect();

    let mut city_by_loc: HashMap<i64, String> = HashMap::new();
    for loc in payload.locations {
        if let Some(name) = loc
            .country
            .and_then(|c| c.city)
            .and_then(|ci| ci.name)
            .and_then(|n| validate_city(&n))
        {
            city_by_loc.insert(loc.id, name);
        }
    }

    let mut by_host: HashMap<String, Server> = HashMap::with_capacity(6000);
    for item in payload.servers {
        if item.status.as_deref() != Some("online") {
            continue;
        }
        let Some(gids) = item.group_ids else { continue };
        if !gids.contains(&standard_gid) || gids.iter().any(|g| excluded_gids.contains(g)) {
            continue;
        }
        let Some(techs) = item.technologies else {
            continue;
        };
        let has_ovpn = techs
            .iter()
            .any(|t| t.id == ovpn_udp_tid && t.status.as_deref() == Some("online"));
        if !has_ovpn {
            continue;
        }
        let Some(host) = item.hostname.as_deref().and_then(validate_hostname) else {
            continue;
        };
        let ip = item
            .station
            .as_deref()
            .filter(|s| is_public_ipv4(s))
            .map(str::to_string)
            .or_else(|| {
                item.ips.as_ref().and_then(|list| {
                    list.iter().find_map(|e| {
                        if e.entry_type.as_deref() != Some("entry") {
                            return None;
                        }
                        let v = e.ip.as_ref()?;
                        if v.version != Some(4) {
                            return None;
                        }
                        let s = v.ip.as_deref()?;
                        is_public_ipv4(s).then(|| s.to_string())
                    })
                })
            });
        let Some(ip) = ip else { continue };
        let Some(load_i) = item.load.filter(|&l| l >= 0) else {
            continue;
        };
        let Ok(load) = u32::try_from(load_i) else {
            continue;
        };
        let city = item
            .location_ids
            .as_ref()
            .and_then(|lids| lids.iter().find_map(|lid| city_by_loc.get(lid).cloned()));
        let Some(city) = city else { continue };

        let srv = Server {
            host: host.clone(),
            ip,
            city,
            load,
        };
        match by_host.get(&host) {
            Some(prev) if (prev.load, &prev.ip, &prev.city) <= (srv.load, &srv.ip, &srv.city) => {}
            _ => {
                by_host.insert(host, srv);
            }
        }
    }

    let mut list: Vec<Server> = by_host.into_values().collect();
    list.sort_by(|a, b| a.host.cmp(&b.host));
    Ok(list)
}

pub fn fetch_servers() -> Result<Vec<Server>, String> {
    let client = reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(15))
        .no_gzip()
        .user_agent("Exited/0.3")
        .build()
        .map_err(|e| e.to_string())?;
    let resp = client
        .get(API_URL)
        .header("Accept", "application/json")
        .header("Accept-Encoding", "gzip")
        .send()
        .map_err(|e| e.to_string())?;
    if !resp.status().is_success() {
        return Err(format!("HTTP {}", resp.status()));
    }
    let is_gzip = resp
        .headers()
        .get(reqwest::header::CONTENT_ENCODING)
        .and_then(|v| v.to_str().ok())
        .map(|s| s.to_ascii_lowercase().contains("gzip"))
        .unwrap_or(false);

    let mut raw = Vec::new();
    let mut limited = resp.take((MAX_COMPRESSED_BYTES + 1) as u64);
    limited.read_to_end(&mut raw).map_err(|e| e.to_string())?;
    if raw.len() > MAX_COMPRESSED_BYTES {
        return Err("NordVPN catalog exceeded compressed size limit".to_string());
    }

    let json_bytes = if is_gzip {
        let mut dec = GzDecoder::new(&raw[..]).take((MAX_DECOMPRESSED_BYTES + 1) as u64);
        let mut out = Vec::new();
        dec.read_to_end(&mut out).map_err(|e| e.to_string())?;
        if out.len() > MAX_DECOMPRESSED_BYTES {
            return Err("NordVPN catalog exceeded decompressed size limit".to_string());
        }
        out
    } else {
        raw
    };

    parse_servers(&json_bytes)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validates_public_ip_and_hostname() {
        assert!(is_public_ipv4("187.15.136.35"));
        assert!(!is_public_ipv4("192.168.1.1"));
        assert!(!is_public_ipv4("100.64.0.1"));
        assert!(!is_public_ipv4("10.0.0.1"));
        assert_eq!(
            validate_hostname("JP1285.NordVPN.com").as_deref(),
            Some("jp1285.nordvpn.com")
        );
        assert_eq!(validate_hostname("bad..nordvpn.com"), None);
    }
}
