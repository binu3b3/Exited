//! Region presets and the `regions` section of RoutePilot's routes.json.

use crate::{catalog::is_public_ipv4, probes::target_host};
use base64::{engine::general_purpose::STANDARD, Engine};
use serde::Serialize;
use serde_json::{Map, Value};
use std::collections::HashSet;
use std::fs::{self, File};
use std::io::{self, Write};
use std::path::{Path, PathBuf};

// The picker order differs from the probe catalog order.
const PRESETS: &[(&str, &str, &str, &str, &str)] = &[
    ("Tokyo", "도쿄", "jp", "NRT", "AWS / Valorant / Riot"),
    ("Seoul", "서울", "kr", "ICN", "KR / LoL / AWS"),
    ("Singapore", "싱가포르", "sg", "SIN", "SEA / LoL / AWS"),
    ("Osaka", "오사카", "jp", "KIX", "Japan West"),
    ("Hong Kong", "홍콩", "hk", "HKG", "East Asia"),
    ("Sydney", "시드니", "au", "SYD", "Oceania"),
    ("Oregon", "오리건", "us", "PDX", "US West / Valorant"),
    ("N. California", "북캘리포니아", "us", "SJC", "US West"),
    ("Los Angeles", "로스앤젤레스", "us", "LAX", "US West South"),
    ("Chicago", "시카고", "us", "ORD", "LoL NA / US Central"),
    ("Frankfurt", "프랑크푸르트", "de", "FRA", "EU Central"),
    ("London", "런던", "gb", "LHR", "EU West"),
];

#[derive(Clone, Debug, Serialize)]
pub struct Region {
    pub id: String,
    pub name: String,
    pub name_ko: String,
    pub cc: String,
    pub icon_type: String,
    pub icon_value: String,
    /// The editor and routes.json use a single canonical `host[:port]` string.
    pub address: String,
    #[serde(skip)]
    pub port: Option<u16>,
    pub probe_type: String,
    pub routing_mode: String,
    pub split_apps: Vec<String>,
    pub city_hint: String,
    pub code: String,
    pub subtitle: String,
    pub primary: bool,
    pub is_template: bool,
}

fn default_regions() -> Vec<Region> {
    PRESETS
        .iter()
        .map(|&(name, name_ko, cc, code, subtitle)| Region {
            id: name.into(),
            name: name.into(),
            name_ko: name_ko.into(),
            cc: cc.into(),
            icon_type: "flag".into(),
            icon_value: cc.into(),
            address: target_host(name).expect("missing GameLift preset").into(),
            port: None,
            probe_type: "udp_gamelift".into(),
            routing_mode: "full".into(),
            split_apps: vec![],
            city_hint: name.into(),
            code: code.into(),
            subtitle: subtitle.into(),
            primary: true,
            is_template: true,
        })
        .collect()
}

fn parse_address(address: &str) -> Result<(String, Option<u16>), String> {
    let (host, port) = match address.split_once(':') {
        Some((_, port)) if port.contains(':') => {
            return Err("IPv6 is not supported. Use IPv4 or a hostname.".into())
        }
        Some((host, port)) => {
            if port.is_empty() || !port.bytes().all(|b| b.is_ascii_digit()) {
                return Err("Invalid port number.".into());
            }
            let port = port
                .parse::<u16>()
                .ok()
                .filter(|&p| p != 0)
                .ok_or("Port must be between 1 and 65535.")?;
            (host, Some(port))
        }
        None => (address, None),
    };
    if host.is_empty() {
        return Err("Enter a target IP address or hostname.".into());
    }
    if host.bytes().all(|b| b.is_ascii_digit() || b == b'.') {
        if !is_public_ipv4(host) {
            return Err("Only public IPv4 addresses are allowed.".into());
        }
    } else if host.len() > 253
        || !host.contains('.')
        || host.split('.').any(|label| {
            label.is_empty()
                || label.len() > 63
                || label.starts_with('-')
                || label.ends_with('-')
                || !label
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'-')
        })
    {
        return Err("Enter a valid public IPv4 address or domain name.".into());
    }
    Ok((host.to_ascii_lowercase(), port))
}

fn flag(value: &str) -> String {
    match value.to_ascii_lowercase().as_str() {
        cc @ ("jp" | "kr" | "sg" | "hk" | "au" | "us" | "de" | "gb" | "tw" | "ca" | "nl" | "fr"
        | "br" | "eu") => cc.into(),
        _ => "us".into(),
    }
}

fn valid_image(value: &str) -> bool {
    // The editor emits a canvas data URL and interpolates it into a CSS url().
    if value.len() > 96_000 {
        return false;
    }
    let Some((mime, data)) = value.split_once(";base64,") else {
        return false;
    };
    matches!(
        mime,
        "data:image/png"
            | "data:image/jpeg"
            | "data:image/webp"
            | "data:image/gif"
            | "data:image/x-icon"
            | "data:image/svg+xml"
    ) && !data.is_empty()
        && STANDARD.decode(data).is_ok()
}

pub fn process_name(item: &str) -> Option<String> {
    let name = item
        .trim()
        .trim_matches(['"', '\''])
        .rsplit(['/', '\\'])
        .next()?
        .trim();
    if name.is_empty()
        || name.chars().count() > 120
        || name.contains(['<', '>', ':', '|', '?', '*', '"'])
        || name.chars().any(char::is_control)
    {
        return None;
    }
    Some(name.to_owned())
}

fn split_apps(raw: &Value) -> Vec<String> {
    let Some(items) = raw.as_array() else {
        return vec![];
    };
    let mut seen = HashSet::new();
    items
        .iter()
        .filter_map(Value::as_str)
        .filter_map(process_name)
        .filter(|name| seen.insert(name.to_lowercase()))
        .take(8)
        .collect()
}

impl Region {
    pub fn host(&self) -> &str {
        self.address
            .split_once(':')
            .map_or(&self.address, |(host, _)| host)
    }

    fn parse(raw: &Value) -> Result<Self, String> {
        if !raw.is_object() {
            return Err("Invalid server data.".into());
        }
        let text = |key: &str| raw[key].as_str().unwrap_or_default().trim();
        let name = text("name");
        if name.is_empty() {
            return Err("Enter a server name.".into());
        }
        if name.chars().count() > 40 {
            return Err("Server name must be 40 characters or fewer.".into());
        }
        let (host, mut port) = parse_address(text("address"))?;
        let probe = text("probe_type").to_ascii_lowercase();
        let probe_type = match probe.as_str() {
            p @ ("udp_gamelift" | "icmp" | "tcp") => p,
            _ if port.is_some() => "tcp",
            _ if host.contains("gamelift-ping") && host.ends_with(".api.aws") => "udp_gamelift",
            _ => "icmp",
        };
        if probe_type == "tcp" && port.is_none() {
            port = Some(443);
        }
        let address = match port {
            Some(port) => format!("{host}:{port}"),
            None => host,
        };
        let icon = text("icon_value");
        let mut cc = flag(text("cc"));
        let (icon_type, icon_value) = match text("icon_type").to_ascii_lowercase().as_str() {
            "emoji" => (
                "emoji",
                if icon.is_empty() {
                    "🌐".into()
                } else {
                    icon.chars().take(8).collect()
                },
            ),
            "image" if valid_image(icon) => ("image", icon.into()),
            "image" => return Err("Invalid or oversized icon image (max ~64 KB).".into()),
            _ => {
                if !icon.is_empty() {
                    cc = flag(icon);
                }
                ("flag", cc.clone())
            }
        };
        let id = match text("id") {
            "" => format!("custom-{:08x}", rand::random::<u32>()),
            id => id.to_owned(),
        };
        let preset = PRESETS.iter().find(|p| p.0 == id);
        let name_ko = match text("name_ko") {
            "" => preset.filter(|p| p.0 == name).map_or(name, |p| p.1),
            ko => ko,
        };
        let code = match text("code") {
            "" => preset.map_or("IP", |p| p.3),
            code => code,
        };
        Ok(Self {
            id,
            name: name.into(),
            name_ko: name_ko.into(),
            cc,
            icon_type: icon_type.into(),
            icon_value,
            subtitle: match text("subtitle") {
                "" => address.clone(),
                s => s.chars().take(48).collect(),
            },
            address,
            port,
            probe_type: probe_type.into(),
            routing_mode: if text("routing_mode").eq_ignore_ascii_case("split") {
                "split"
            } else {
                "full"
            }
            .into(),
            split_apps: split_apps(&raw["split_apps"]),
            city_hint: text("city_hint").into(),
            code: code.chars().take(6).collect(),
            primary: true,
            is_template: preset.is_some() && raw["is_template"].as_bool().unwrap_or(true),
        })
    }
}

pub struct Settings {
    path: Option<PathBuf>,
    pub prefer_english: bool,
    regions: Vec<Region>,
    // Retain the original section to detect conflicting edits without owning other settings.
    saved_regions: Option<Value>,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            path: None,
            prefer_english: false,
            regions: default_regions(),
            saved_regions: None,
        }
    }
}

impl Settings {
    pub fn load(path: PathBuf) -> Result<Self, String> {
        let mut doc = read_document(&path)?;
        let prefer_english = doc.get("locale").and_then(Value::as_str) == Some("en");
        let saved_regions = doc.remove("regions");
        let regions = match &saved_regions {
            None | Some(Value::Null) => default_regions(),
            Some(Value::Array(items)) => {
                let mut seen = HashSet::new();
                items
                    .iter()
                    .filter_map(|item| Region::parse(item).ok())
                    .filter(|r| seen.insert(r.id.clone()))
                    .collect()
            }
            _ => return Err("Invalid regions in routes.json: expected an array.".into()),
        };
        Ok(Self {
            path: Some(path),
            prefer_english,
            regions,
            saved_regions,
        })
    }

    pub fn regions(&self) -> &[Region] {
        &self.regions
    }

    pub fn save_region(&mut self, data: Value) -> Result<(), String> {
        let region = Region::parse(&data)?;
        let mut next = self.regions.clone();
        match next.iter_mut().find(|r| r.id == region.id) {
            Some(existing) => *existing = region,
            None => next.push(region),
        }
        self.commit(next)
    }

    pub fn delete_region(&mut self, id: &str) -> Result<(), String> {
        let mut next = self.regions.clone();
        let index = next
            .iter()
            .position(|r| r.id == id)
            .ok_or("Server not found.")?;
        next.remove(index);
        self.commit(next)
    }

    pub fn reset_regions(&mut self) -> Result<(), String> {
        self.commit(default_regions())
    }

    fn commit(&mut self, next: Vec<Region>) -> Result<(), String> {
        if let Some(path) = &self.path {
            let mut doc = read_document(path)?;
            if doc.get("regions") != self.saved_regions.as_ref() {
                return Err("Server settings changed on disk. Reload before editing.".into());
            }
            doc.insert(
                "regions".into(),
                serde_json::to_value(&next).map_err(|e| e.to_string())?,
            );
            let bytes = serde_json::to_vec_pretty(&doc).map_err(|e| e.to_string())?;
            atomic_write(path, &bytes)
                .map_err(|e| format!("Failed to save server configuration: {e}"))?;
            self.saved_regions = doc.remove("regions");
        } else {
            return Err("Cannot save changes. Check routes.json and restart Exited.".into());
        }
        self.regions = next;
        Ok(())
    }
}

fn read_document(path: &Path) -> Result<Map<String, Value>, String> {
    match fs::read(path) {
        Ok(bytes) => {
            serde_json::from_slice(&bytes).map_err(|e| format!("Invalid routes.json: {e}"))
        }
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(Map::new()),
        Err(e) => Err(format!("Failed to read server configuration: {e}")),
    }
}

pub(crate) fn atomic_write(path: &Path, bytes: &[u8]) -> io::Result<()> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let temp = path.with_extension(format!("{:016x}.tmp", rand::random::<u64>()));
    let mut file = File::create_new(&temp)?;
    let result = file.write_all(bytes).and_then(|_| file.sync_all());
    drop(file);
    let result = result.and_then(|_| fs::rename(&temp, path));
    if result.is_err() {
        let _ = fs::remove_file(&temp);
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    struct TempDir(PathBuf);

    impl TempDir {
        fn new() -> Self {
            let dir = std::env::temp_dir()
                .join(format!("exited-settings-{:016x}", rand::random::<u64>()));
            fs::create_dir(&dir).unwrap();
            Self(dir)
        }

        fn path(&self) -> PathBuf {
            self.0.join("routes.json")
        }
    }

    impl Drop for TempDir {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn edits_round_trip_and_reset_preserves_other_settings() {
        let temp = TempDir::new();
        let path = temp.path();
        let mut settings = Settings::load(path.clone()).unwrap();
        assert!(!path.exists());
        assert_eq!(settings.regions().len(), 12);
        let other = json!({"hosts":["vpn.example"], "locale":"ko", "future":{"a":1}});
        fs::write(&path, other.to_string()).unwrap();
        settings.save_region(json!({"name":" Game ","address":"EXAMPLE.com", "probe_type":"TCP", "icon_type":"emoji", "icon_value":"🎮"})).unwrap();
        let id = settings.regions()[12].id.clone();
        assert!(id.starts_with("custom-"));
        settings.save_region(json!({"id":"Tokyo","name":"Tokyo Custom","address":"1.1.1.1:0080","icon_value":"TW"})).unwrap();
        settings.delete_region("London").unwrap();
        let mut loaded = Settings::load(path.clone()).unwrap();
        let regions = loaded.regions();
        assert_eq!(regions.len(), 12);
        assert!(!regions.iter().any(|r| r.id == "London"));
        assert_eq!(regions[0].address, "1.1.1.1:80");
        assert_eq!(regions[0].probe_type, "tcp");
        assert_eq!(regions[0].cc, "tw");
        assert_eq!(regions[0].name_ko, "Tokyo Custom");
        let game = regions.last().unwrap();
        assert_eq!(game.id, id);
        assert_eq!(game.name, "Game");
        assert_eq!(game.icon_value, "🎮");
        assert_eq!(game.address, "example.com:443");
        assert_eq!(game.host(), "example.com");
        assert_eq!(game.port, Some(443));
        loaded.reset_regions().unwrap();
        let reset = Settings::load(path.clone()).unwrap();
        assert_eq!(reset.regions()[0].name_ko, "도쿄");
        assert_eq!(
            reset.regions()[0].address,
            "gamelift-ping.ap-northeast-1.api.aws"
        );
        assert_eq!(reset.regions()[11].id, "London");
        let mut doc: Value = serde_json::from_slice(&fs::read(path).unwrap()).unwrap();
        doc.as_object_mut().unwrap().remove("regions");
        assert_eq!(doc, other);
    }

    #[test]
    fn legacy_entries_are_sanitized_and_empty_lists_stay_empty() {
        let temp = TempDir::new();
        let path = temp.path();
        fs::write(&path, json!({"regions":[
            null, {"name":"bad","address":"127.0.0.1"},
            {"id":"A", "name":"Game", "address":"game.example", "routing_mode":"SPLIT", "split_apps":["C:\\Games\\Foo.exe", "foo.EXE", "bad*", null, "/opt/bar.exe", "3", "4", "5", "6", "7", "8", "9"]},
            {"id":"A", "name":"Duplicate", "address":"1.1.1.1"}
        ]}).to_string()).unwrap();
        let mut settings = Settings::load(path.clone()).unwrap();
        assert_eq!(settings.regions().len(), 1);
        let game = &settings.regions()[0];
        assert_eq!(game.probe_type, "icmp");
        assert_eq!(game.routing_mode, "split");
        assert_eq!(
            game.split_apps,
            ["Foo.exe", "bar.exe", "3", "4", "5", "6", "7", "8"]
        );
        settings.delete_region("A").unwrap();
        assert!(settings.delete_region("A").is_err());
        assert!(Settings::load(path).unwrap().regions().is_empty());
    }

    #[test]
    fn invalid_input_does_not_write_or_change_regions() {
        let temp = TempDir::new();
        let mut settings = Settings::load(temp.path()).unwrap();
        for address in [
            "",
            "192.168.1.1",
            "127.0.0.1",
            "999.1.2.3",
            "localhost",
            "http://a.test",
            "1.1.1.1:0",
            "a.test:65536",
            "a.test:-3",
            "::1",
            "a..test",
            "a-.test",
        ] {
            assert!(
                settings
                    .save_region(json!({"name":"Bad", "address":address}))
                    .is_err(),
                "{address}"
            );
        }
        for data in [
            json!({"name":"  ","address":"1.1.1.1"}),
            json!({"name":"서".repeat(41),"address":"1.1.1.1"}),
            json!({"name":"Bad icon","address":"1.1.1.1","icon_type":"image", "icon_value":"data:image/png;base64,')"}),
        ] {
            assert!(settings.save_region(data).is_err());
        }
        assert_eq!(settings.regions().len(), 12);
        assert!(!temp.path().exists());
    }

    #[test]
    fn corrupt_or_conflicting_files_are_not_overwritten() {
        let temp = TempDir::new();
        let mut settings = Settings::load(temp.path()).unwrap();
        for bad in ["{", "[]", r#"{"regions":false}"#] {
            fs::write(temp.path(), bad).unwrap();
            assert!(Settings::load(temp.path()).is_err());
            assert!(settings.delete_region("Tokyo").is_err());
            assert_eq!(fs::read_to_string(temp.path()).unwrap(), bad);
        }
        fs::write(temp.path(), r#"{"regions":[]}"#).unwrap();
        assert!(settings.reset_regions().is_err());
        assert_eq!(settings.regions()[0].id, "Tokyo");
        assert!(Settings::load(temp.path()).unwrap().regions().is_empty());
    }
}
