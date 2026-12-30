//! Only retain parsed game state. No command lines, account IDs, or log lines
//! survive a poll. A restart, rotation, truncation or skipped section invalidates
//! the previous endpoint; an old match must not survive into a new lobby.

use super::{game_port, public};
use regex::Regex;
use std::{
    fs::File,
    io::{Read, Seek, SeekFrom},
    net::SocketAddrV4,
    os::windows::fs::MetadataExt,
    path::Path,
    sync::LazyLock,
};

fn endpoint(ip: &str, port: &str) -> Option<SocketAddrV4> {
    let peer = SocketAddrV4::new(ip.parse().ok()?, port.parse().ok()?);
    (game_port(peer.port()) && public(*peer.ip())).then_some(peer)
}

pub(super) fn league(args: &str) -> (Option<SocketAddrV4>, Option<&'static str>) {
    static SERVER: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r#"(?:^|[\s"'=])([0-9]{1,3}(?:\.[0-9]{1,3}){3})(?::|[\s"]+)([0-9]{2,5})\b"#)
            .unwrap()
    });
    static PLATFORM: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r#"(?i)-(platformid|region)="?([a-z0-9_]+)"#).unwrap());
    let server = SERVER
        .captures_iter(args)
        .find_map(|m| endpoint(&m[1], &m[2]));
    let region = PLATFORM
        .captures_iter(args)
        .max_by_key(|c| c[1].eq_ignore_ascii_case("platformid"))
        .and_then(|m| {
            Some(match m[2].to_ascii_uppercase().as_str() {
                "NA1" | "NA" | "PBE" | "PBE1" => "Chicago",
                "KR" => "Seoul",
                "JP1" | "JP" => "Tokyo",
                "SG2" | "PH2" | "TH2" | "VN2" | "SEA" => "Singapore",
                "TW2" => "Taipei",
                "OC1" | "OCE" => "Sydney",
                "EUW1" | "EUW" => "Amsterdam",
                "EUN1" | "EUNE" | "TR1" | "RU" => "Frankfurt",
                "BR1" | "LA2" => "Sao Paulo",
                "LA1" => "Miami",
                _ => return None,
            })
        });
    (server, region)
}

#[derive(Default)]
pub(super) struct Log {
    identity: (u64, u64),
    offset: u64,
    pub peer: Option<SocketAddrV4>,
    pub menu: bool,
    pub pop: Option<String>,
    pub ingame: bool,
    pod: Option<&'static str>,
    preferred: Option<&'static str>,
    shard: Option<&'static str>,
}

impl Log {
    pub fn read(
        &mut self,
        path: &Path,
        started: u64,
        parse: fn(&mut Self, &str),
    ) -> std::io::Result<()> {
        const LIMIT: u64 = 2 * 1024 * 1024;
        let mut file = File::open(path)?;
        let meta = file.metadata()?;
        let id = (started, meta.creation_time());
        let size = meta.len();
        if !meta.is_file() || meta.last_write_time().max(meta.creation_time()) < started {
            *self = Self::default();
            return Ok(());
        }
        if id != self.identity || size < self.offset || size - self.offset > LIMIT {
            *self = Self {
                identity: id,
                offset: size.saturating_sub(LIMIT),
                ..Self::default()
            };
        }
        if size == self.offset {
            return Ok(());
        }
        file.seek(SeekFrom::Start(self.offset))?;
        let mut data = vec![0; (size - self.offset) as usize];
        file.read_exact(&mut data)?;
        // Resume at the start of a partial line; don't retain raw text.
        let Some(end) = data.iter().rposition(|c| *c == b'\n') else {
            return Ok(());
        };
        for line in String::from_utf8_lossy(&data[..=end]).lines() {
            parse(self, line);
        }
        self.offset += end as u64 + 1;
        Ok(())
    }

    pub fn riot_region(&self) -> Option<&'static str> {
        self.pod.or(self.preferred).or(self.shard)
    }

    pub fn valorant(&mut self, line: &str) {
        static STATE: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(r"(?i)(?:loopstate changed from \w+ to |LogGameFlowStateManager:.*?(?:Broadcasting state changed to |Transitioning from \w+ to |new state:\s*))(?:TransitionTo)?(MENUS|MainMenu|Pregame|InGame)\b").unwrap()
        });
        static TRAVEL: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(r"(?i)LogTravelManager:\s*Beginning travel to\s+([0-9.]+):([0-9]{2,5})\b")
                .unwrap()
        });
        static POD: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(r#"(?i)\b(?:GamePodID|GamePod|MatchPod)[\s:="']+(aresriot\.[a-z0-9._-]+gp-[a-z0-9-]+)"#).unwrap()
        });
        static PREFERRED: LazyLock<Regex> =
            LazyLock::new(|| Regex::new(r"(?i)\bpreferredgamepods=([a-z0-9.,_-]+)").unwrap());
        static SHARD: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(r"(?i)https://(?:glz-[a-z0-9-]+|pd|shared)\.([a-z]+)\.a\.pvp\.net").unwrap()
        });
        if let Some(m) = STATE.captures(line) {
            self.ingame = m[1].eq_ignore_ascii_case("ingame");
            self.menu = !self.ingame;
            if self.menu {
                self.peer = None;
                self.pod = None;
            }
        }
        if let Some(m) = TRAVEL.captures(line) {
            self.peer = endpoint(&m[1], &m[2]);
            self.menu = self.peer.is_none();
            self.ingame = !self.menu;
        }
        if let Some(m) = POD.captures(line) {
            self.pod = pod_city(&m[1]);
        }
        if let Some(m) = PREFERRED.captures(line) {
            self.preferred = m[1].split(',').find_map(pod_city);
        }
        if let Some(m) = SHARD.captures(line) {
            self.shard = match m[1].to_ascii_lowercase().as_str() {
                "kr" => Some("Seoul"),
                "eu" => Some("Frankfurt"),
                "br" => Some("Sao Paulo"),
                "ap" => Some("Tokyo"),
                "na" => Some("Oregon"),
                "latam" => Some("Dallas"),
                _ => None,
            };
        }
    }

    pub fn source(&mut self, line: &str) {
        static RELAY: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(r"(?i)\b(?:routed via|primary relay|front router|relay)[^0-9a-z]{0,6}([a-z]{3,4})#\d+\s*\(([0-9.]+):([0-9]{2,5})\)").unwrap()
        });
        let lower = line.to_ascii_lowercase();
        if lower.contains("disconnecting from server")
            || lower.contains("cl: disconnect")
            || lower.contains("-> csgo_game_ui_state_mainmenu")
        {
            self.menu = true;
            self.ingame = false;
            self.pop = None;
            self.peer = None;
        } else if lower.contains("-> csgo_game_ui_state_ingame")
            || lower.contains("-> csgo_game_ui_state_loadingscreen")
        {
            self.menu = false;
            self.ingame = true;
        } else if let Some(m) = RELAY.captures(line) {
            self.peer = endpoint(&m[2], &m[3]);
            self.pop = Some(m[1].to_ascii_lowercase());
        }
    }
}

fn pod_city(token: &str) -> Option<&'static str> {
    let pod = token.to_ascii_lowercase();
    let (_, city) = pod.split_once("-gp-")?;
    Some(match city.split('-').next()? {
        "oregon" => "Oregon",
        "norcal" | "sanjose" | "california" => "N. California",
        "losangeles" => "Los Angeles",
        "illinois" | "chicago" => "Chicago",
        "texas" | "dallas" => "Dallas",
        "atlanta" | "georgia" => "Atlanta",
        "virginia" | "ashburn" => "Ashburn",
        "miami" => "Miami",
        "tokyo" => "Tokyo",
        "osaka" => "Osaka",
        "seoul" => "Seoul",
        "singapore" => "Singapore",
        "hongkong" => "Hong Kong",
        "sydney" => "Sydney",
        "mumbai" => "Mumbai",
        "frankfurt" => "Frankfurt",
        "london" => "London",
        "paris" => "Paris",
        "stockholm" => "Stockholm",
        "warsaw" => "Warsaw",
        "madrid" => "Madrid",
        "istanbul" => "Istanbul",
        "saopaulo" => "Sao Paulo",
        "santiago" => "Santiago",
        "mexico" => "Mexico City",
        _ => return None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn league_requires_public_game_address_and_prefers_platform() {
        let (ip, region) = league(
            r#""C:\Games\League of Legends.exe" "192.207.0.1 5111 xxxx" -PlatformID=KR -Region=NA"#,
        );
        assert_eq!(ip, Some("192.207.0.1:5111".parse().unwrap()));
        assert_eq!(region, Some("Seoul"));
        assert_eq!(league("127.0.0.1:5999 192.207.0.1 5111").0, ip);
        for args in [
            "127.0.0.1:5000",
            "8.8.8.8:443",
            "9.8.7.6:65536",
            "-PlatformID=JP1",
        ] {
            assert!(league(args).0.is_none());
        }
    }

    #[test]
    fn pregame_and_return_to_menu_clear_riot_endpoint() {
        let mut log = Log::default();
        log.valorant("https://glz-na-1.na.a.pvp.net/?aresriot.aws-atl2-prod.na-gp-atlanta-2=70&preferredgamepods=aresriot.aws-usw1-prod.na-gp-norcal-1,aresriot.aws-usw2-prod.na-gp-oregon-1");
        log.valorant("LogGameFlowStateManager: Transitioning from MainMenu to TransitionToPregame");
        assert!(log.menu && log.peer.is_none());
        log.valorant("LogTravelManager: Beginning travel to 192.207.0.1:7161");
        assert_eq!(log.peer, Some("192.207.0.1:7161".parse().unwrap()));
        assert_eq!(log.riot_region(), Some("N. California"));
        log.valorant("GamePodID: aresriot.aws-apne1-prod.ap-gp-tokyo-1");
        assert_eq!(log.riot_region(), Some("Tokyo"));
        log.valorant("LogPlatformSessionManager: Loopstate changed from INGAME to MENUS");
        assert!(log.menu && log.peer.is_none());
        log.valorant("LogTravelManager: Beginning travel to 192.207.0.1:7161");
        log.valorant("LogGameFlowStateManager: Broadcasting state changed to MainMenu");
        assert!(log.menu && log.peer.is_none());
    }

    #[test]
    fn source_needs_ingame_state_and_disconnect_clears_relay() {
        let mut log = Log::default();
        log.source("[SteamNetSockets] SDR server routed via seo#142 (146.66.152.36:27035)");
        assert!(!log.ingame);
        log.source(
            "ChangeGameUIState: CSGO_GAME_UI_STATE_LOADINGSCREEN -> CSGO_GAME_UI_STATE_INGAME",
        );
        assert!(log.ingame);
        assert_eq!(log.peer, Some("146.66.152.36:27035".parse().unwrap()));
        assert_eq!(log.pop.as_deref(), Some("seo"));
        log.source("ChangeGameUIState: CSGO_GAME_UI_STATE_INGAME -> CSGO_GAME_UI_STATE_MAINMENU");
        assert!(log.menu && log.peer.is_none());
    }
}
