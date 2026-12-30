//! Local IPv4 match detection. Call on a blocking worker, not the UI thread.
//! A poll takes one process/socket snapshot and, if necessary, a single bounded
//! UDP sample shared by all eligible games. Nothing runs or writes between polls.
//! Missing privileges/logs, ambiguous ports, IPv6-only servers and short or
//! low-rate flows can yield no match. Generic detection is necessarily heuristic.
//! Only Valve's public directory lookup uses the network; no local data is sent.

mod games;
mod icon;
mod logs;
mod valve;
mod windows;

use games::{game, Kind};
use logs::Log;
use serde_json::{json, Value};
use std::{
    cmp::Reverse,
    collections::{HashMap, HashSet},
    net::{Ipv4Addr, SocketAddrV4},
    path::PathBuf,
    time::{Duration, Instant},
};

#[derive(Clone, Debug)]
pub struct Match {
    pub game: String,
    pub process: String,
    // Native-only, never include the installation path in UI events.
    pub executable: Option<PathBuf>,
    pub ip: Ipv4Addr,
    pub port: u16,
    pub proto: String,
    pub region: Option<String>,
    pub valve: bool,
    /// For a Valve match verify only this spare relay. None means stay direct.
    pub sibling: Option<Ipv4Addr>,
    /// Final routes (including the active relay), never trial routes.
    pub routes: Vec<Ipv4Addr>,
}

impl Match {
    pub fn process_icon(&self) -> Option<String> {
        icon::from_exe(self.executable.as_deref()?)
    }
}

fn public(ip: Ipv4Addr) -> bool {
    crate::catalog::is_public_ipv4(&ip.to_string())
}

fn game_port(port: u16) -> bool {
    !matches!(port,0..=1023|3478..=3481|5222|5223|5228|8080|8443)
}

#[derive(Default)]
struct Application {
    name: String,
    pid: u32,
    sockets: HashSet<(u32, SocketAddrV4)>,
}

/// Non-elevated picker: only established, public IPv4 TCP sockets can be
/// enumerated without sampling. Do not open raw sockets just to show the list.
pub fn applications() -> Vec<Value> {
    picker(windows::processes(), windows::tcp())
}

fn picker(procs: Vec<(u32, String)>, tcp: HashMap<u32, Vec<SocketAddrV4>>) -> Vec<Value> {
    let mut apps = HashMap::<String, Application>::new();
    for (pid, name) in procs {
        let key = name.to_lowercase();
        if games::excluded(&key) {
            continue;
        }
        let app = apps.entry(key).or_insert_with(|| Application {
            name,
            pid,
            ..Application::default()
        });
        if let Some(peers) = tcp.get(&pid) {
            app.sockets.extend(peers.iter().map(|peer| (pid, *peer)));
        }
    }
    let mut rows = Vec::new();
    for (key, app) in apps {
        let known = game(&key);
        let display = known
            .map(|(title, _)| title)
            .unwrap_or(&app.name[..app.name.len() - 4]);
        let active = app.sockets.len();
        let count = app
            .sockets
            .iter()
            .filter(|(_, p)| game_port(p.port()))
            .count();
        let mut ips: Vec<_> = app.sockets.iter().map(|(_, p)| *p.ip()).collect();
        ips.sort_unstable();
        ips.dedup();
        ips.truncate(4);
        let order = (
            known.is_none(),
            count == 0,
            active == 0,
            Reverse(count),
            Reverse(active),
            display.to_lowercase(),
            key,
        );
        rows.push((order,json!({"process":app.name,"display_name":display,"pid":app.pid,"is_game":known.is_some(),"active_sockets":active,"game_sockets":count,"remote_ips":ips})));
    }
    rows.sort_unstable_by(|a, b| a.0.cmp(&b.0));
    rows.into_iter().take(80).map(|(_, row)| row).collect()
}

#[derive(Default)]
struct Flows(HashMap<(u32, SocketAddrV4), Traffic>);

#[derive(Default)]
struct Traffic {
    first: Duration,
    last: Duration,
    incoming: u32,
    outgoing: u32,
    bytes: u32,
}

impl Flows {
    fn record(&mut self, pid: u32, peer: SocketAddrV4, bytes: u16, incoming: bool, at: Duration) {
        let traffic = self.0.entry((pid, peer)).or_insert_with(|| Traffic {
            first: at,
            ..Traffic::default()
        });
        traffic.last = at;
        traffic.bytes += u32::from(bytes);
        if incoming {
            traffic.incoming += 1;
        } else {
            traffic.outgoing += 1;
        }
    }

    fn peers(&self, pid: u32, kind: Kind) -> Vec<SocketAddrV4> {
        let mut peers = Vec::new();
        for (&(owner, peer), t) in &self.0 {
            if pid != owner
                || t.last - t.first < Duration::from_millis(120)
                || t.incoming < 2
                || t.outgoing < 2
            {
                continue;
            }
            // Menu ping sweeps and one-way telemetry are not gameplay. Restrict
            // fallback peers for games with dedicated adapters to gameplay bands.
            let packets = t.incoming + t.outgoing;
            let ok = match kind {
                Kind::Source(_) => {
                    (27000..=27299).contains(&peer.port()) && packets >= 12 && t.bytes >= 900
                }
                Kind::Valorant => {
                    (7000..=8000).contains(&peer.port()) && packets >= 12 && t.bytes >= 900
                }
                Kind::League => {
                    (5000..=5500).contains(&peer.port()) && packets >= 8 && t.bytes >= 400
                }
                Kind::Udp | Kind::Selected => packets >= 10 && t.bytes >= 600,
                _ => false,
            };
            if ok {
                peers.push((Reverse(packets), Reverse(t.bytes), peer));
            }
        }
        peers.sort_unstable();
        peers.into_iter().map(|(_, _, p)| p).collect()
    }
}

struct Candidate {
    pid: u32,
    process: String,
    game: String,
    kind: Kind,
    started: u64,
    executable: Option<PathBuf>,
    log_path: Option<PathBuf>,
    league_peer: Option<SocketAddrV4>,
    region: Option<&'static str>,
}

impl Candidate {
    fn inspect(pid: u32, process: String, selected: bool, has_udp: bool) -> Option<Self> {
        let key = process.to_lowercase();
        let known = game(&key);
        if known.is_none() && !selected && !has_udp {
            return None;
        }
        let image = windows::image(pid, &process);
        let (title, kind) = match known {
            Some(g) => g,
            None if selected => (&process[..process.len() - 4], Kind::Selected),
            None if games::generic(&key, &image.as_ref()?.path.to_string_lossy()) => {
                (&process[..process.len() - 4], Kind::Udp)
            }
            None => return None,
        };
        let log_path = match kind {
            Kind::Source(folder) => image
                .as_ref()
                .and_then(|i| i.path.ancestors().nth(3))
                .map(|dir| dir.join(folder).join("console.log")),
            Kind::Valorant => std::env::var_os("LOCALAPPDATA")
                .map(|dir| PathBuf::from(dir).join(r"VALORANT\Saved\Logs\ShooterGame.log")),
            _ => None,
        };
        let (league_peer, region) = image
            .as_ref()
            .and_then(|i| i.league_args.as_deref())
            .map(logs::league)
            .unwrap_or_default();
        Some(Self {
            pid,
            game: title.to_owned(),
            process,
            kind,
            started: image.as_ref().map_or(0, |i| i.started),
            executable: image.map(|i| i.path),
            log_path,
            league_peer,
            region,
        })
    }

    fn result(&self, log: &Log, flows: &Flows, tcp: &[SocketAddrV4]) -> Option<Match> {
        if log.menu || self.kind == Kind::Lobby {
            return None;
        }
        let mut region = self.region;
        let mut peers = flows.peers(self.pid, self.kind);
        let mut proto = "UDP";
        let authoritative = match self.kind {
            Kind::League => self.league_peer,
            Kind::Valorant => {
                region = log.riot_region();
                log.peer
            }
            Kind::Source(_) if log.ingame && peers.is_empty() => log.peer,
            Kind::Tcp | Kind::Selected if peers.is_empty() => {
                peers.extend(tcp.iter().copied().filter(|p| game_port(p.port())));
                peers.sort_unstable();
                proto = "TCP";
                None
            }
            _ => None,
        };
        let primary = authoritative.or_else(|| peers.first().copied())?;
        let valve = matches!(self.kind, Kind::Source(_));
        let mut routes = vec![*primary.ip()];
        if matches!(self.kind, Kind::Selected | Kind::Tcp | Kind::Udp) {
            for peer in peers {
                if !routes.contains(peer.ip()) {
                    routes.push(*peer.ip());
                }
                if routes.len() == 16 {
                    break;
                }
            }
        }
        Some(Match {
            game: self.game.clone(),
            process: self.process.clone(),
            executable: self.executable.clone(),
            ip: *primary.ip(),
            port: primary.port(),
            proto: proto.into(),
            region: region.map(str::to_owned),
            valve,
            sibling: None,
            routes,
        })
    }
}

#[derive(Default)]
pub struct Detector {
    pub lobby: Option<String>,
    logs: HashMap<u32, Log>,
    directory: valve::Directory,
    recent: HashMap<u32, (u64, Instant, Match)>,
}

impl Detector {
    pub fn poll(&mut self, selected: Option<&str>) -> Option<Match> {
        self.poll_many(selected.as_slice()).into_iter().next()
    }

    /// Empty selection means automatic detection. A nonempty selection never
    /// falls back to other apps, even when the requested process is absent.
    pub fn poll_many(&mut self, selected: &[&str]) -> Vec<Match> {
        self.lobby = None;
        let names: HashSet<_> = selected.iter().map(|s| games::selected_name(s)).collect();
        let mut ports = windows::udp_ports();
        let owners: HashSet<_> = ports.values().map(|(pid, _)| *pid).collect();
        let mut candidates = Vec::new();
        for (pid, process) in windows::processes() {
            let key = process.to_lowercase();
            if games::excluded(&key) || (!names.is_empty() && !names.contains(&key)) {
                continue;
            }
            if let Some((title, Kind::Lobby)) = game(&key) {
                if self.lobby.is_none() || title != "Riot Client" {
                    self.lobby = Some(title.to_owned());
                }
                continue;
            }
            if let Some(candidate) =
                Candidate::inspect(pid, process, !names.is_empty(), owners.contains(&pid))
            {
                candidates.push(candidate);
            }
        }
        candidates.sort_by_key(|c| {
            (
                match c.kind {
                    Kind::League | Kind::Valorant => 0,
                    Kind::Source(_) => 1,
                    Kind::Tcp | Kind::Udp => 2,
                    _ => 3,
                },
                c.pid,
            )
        });
        let live: HashSet<_> = candidates.iter().map(|c| c.pid).collect();
        self.logs.retain(|pid, _| live.contains(pid));
        self.recent.retain(|pid, _| live.contains(pid));
        if candidates.is_empty() {
            return Vec::new();
        }
        let tcp = if candidates
            .iter()
            .any(|c| matches!(c.kind, Kind::Tcp | Kind::Selected))
        {
            windows::tcp()
        } else {
            HashMap::new()
        };
        let mut sample = HashSet::new();
        for c in &candidates {
            let log = self.logs.entry(c.pid).or_default();
            if let Some(path) = &c.log_path {
                let parse = if c.kind == Kind::Valorant {
                    Log::valorant
                } else {
                    Log::source
                };
                if c.started == 0 || log.read(path, c.started, parse).is_err() {
                    *log = Log::default();
                }
            } else {
                *log = Log::default();
            }
            if !log.menu
                && c.kind != Kind::Tcp
                && c.league_peer.is_none()
                && !(c.kind == Kind::Valorant && log.peer.is_some())
            {
                sample.insert(c.pid);
            }
        }
        ports.retain(|_, (pid, _)| sample.contains(pid));
        let flows = windows::sample(&ports);
        let mut busy: HashSet<_> = flows.0.keys().map(|(_, p)| *p.ip()).collect();
        busy.extend(
            self.logs
                .values()
                .filter_map(|log| log.peer.map(|p| *p.ip())),
        );
        busy.extend(
            self.recent
                .values()
                .filter(|(_, at, _)| at.elapsed() < Duration::from_secs(8))
                .map(|(_, _, m)| m.ip),
        );
        let mut results = Vec::new();
        let mut matched = HashSet::new();
        for c in candidates {
            let log = &self.logs[&c.pid];
            let peers = tcp.get(&c.pid).map_or(&[][..], Vec::as_slice);
            let mut result = c.result(log, &flows, peers);
            // Cover brief sampling gaps, but never bridge PID reuse, closed
            // sockets, a new match in pregame, or an explicit menu transition.
            if !log.menu && c.started != 0 && owners.contains(&c.pid) && sample.contains(&c.pid) {
                if let Some(m) = &result {
                    if m.proto == "UDP" {
                        self.recent
                            .insert(c.pid, (c.started, Instant::now(), m.clone()));
                    }
                } else if let Some((start, at, m)) = self.recent.get(&c.pid) {
                    if *start == c.started && at.elapsed() < Duration::from_secs(8) {
                        result = Some(m.clone());
                    }
                }
            } else {
                self.recent.remove(&c.pid);
            }
            let Some(mut m) = result else {
                if matches!(c.kind, Kind::League | Kind::Valorant | Kind::Source(_)) {
                    self.lobby = Some(c.game);
                }
                continue;
            };
            if !matched.insert(m.process.to_lowercase()) {
                continue;
            }
            if m.valve {
                self.directory.refresh();
                let hint = log
                    .pop
                    .as_deref()
                    .filter(|_| log.peer.is_some_and(|p| *p.ip() == m.ip));
                self.directory.enrich(&mut m, hint, &busy);
            }
            results.push(m);
        }
        if !results.is_empty() {
            self.lobby = None;
        }
        results
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn candidate(kind: Kind) -> Candidate {
        Candidate {
            pid: 1,
            process: "game.exe".into(),
            game: "Game".into(),
            kind,
            started: 1,
            executable: None,
            log_path: None,
            league_peer: None,
            region: None,
        }
    }

    #[test]
    fn valve_rejects_menu_pings_and_foreign_traffic() {
        let source = candidate(Kind::Source("csgo"));
        let mut log = Log::default();
        let mut flows = Flows::default();
        let peer = "146.66.152.36:27035".parse().unwrap();
        for n in 0..30 {
            flows.record(2, peer, 170, n % 2 == 0, Duration::from_millis(n * 10));
        }
        for n in 0..2 {
            flows.record(1, peer, 48, n % 2 == 0, Duration::from_millis(n * 10));
        }
        assert!(source.result(&log, &flows, &[]).is_none());
        for n in 2..30 {
            flows.record(1, peer, 150, n % 2 == 0, Duration::from_millis(n * 10));
        }
        let m = source.result(&log, &flows, &[]).unwrap();
        assert!(m.valve && m.sibling.is_none());
        assert_eq!(m.port, 27035);
        log.source("CL: Disconnect");
        assert!(source.result(&log, &flows, &[]).is_none());
    }

    #[test]
    fn selected_apps_prefer_nonweb_and_never_override_riot_lobby() {
        let peers = [
            "172.65.217.212:5223".parse().unwrap(),
            "172.65.217.212:443".parse().unwrap(),
            "13.230.10.20:6040".parse().unwrap(),
        ];
        let log = Log::default();
        let flows = Flows::default();
        for kind in [
            Kind::Valorant,
            Kind::League,
            Kind::Lobby,
            Kind::Source("csgo"),
        ] {
            assert!(candidate(kind).result(&log, &flows, &peers).is_none());
        }
        let m = candidate(Kind::Selected)
            .result(&log, &flows, &peers)
            .unwrap();
        assert_eq!(m.port, 6040);
        assert_eq!(m.proto, "TCP");
        assert_eq!(m.routes, vec![Ipv4Addr::new(13, 230, 10, 20)]);
        assert_eq!(games::selected_name(r#""C:\My Games\Foo.EXE""#), "foo.exe");
        assert!(games::generic(
            "foo.exe",
            r"D:\SteamLibrary\steamapps\common\Foo\Foo.exe"
        ));
        assert!(!games::generic(
            "launcher.exe",
            r"D:\SteamLibrary\steamapps\common\Foo\launcher.exe"
        ));
    }

    #[test]
    fn picker_groups_process_names_and_sorts_games_first() {
        let rows = picker(
            vec![
                (1, "Foo.exe".into()),
                (2, "FOO.exe".into()),
                (3, "CS2.exe".into()),
                (4, "openvpn.exe".into()),
            ],
            HashMap::from([
                (1, vec!["8.8.8.8:443".parse().unwrap()]),
                (2, vec!["8.8.8.8:6040".parse().unwrap()]),
            ]),
        );
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0]["display_name"], "Counter-Strike 2");
        assert_eq!(rows[1]["active_sockets"], 2);
        assert_eq!(rows[1]["game_sockets"], 1);
        assert_eq!(rows[1]["remote_ips"], json!(["8.8.8.8"]));
    }
}
