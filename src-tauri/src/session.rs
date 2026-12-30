//! A session owns the detector, route comparisons, and active tunnel. The only long-lived
//! wait when disconnected is a blocking receive for the user's choice after a comparison.
mod compare;
mod monitor;
use crate::{
    catalog::Server,
    controller::{change, Controller, Request, Screen, SessionView},
    detection::{Detector, Match},
    network,
    probes::{self, Protocol, Stats, Target},
    settings::Region,
    tunnel::{Mode, Tunnel},
    vault::{self, Login},
};
use serde_json::{json, Value};
use std::{
    net::Ipv4Addr,
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc::{Receiver, RecvTimeoutError},
    },
    time::{Duration, Instant},
};
use tauri::{AppHandle, Emitter, Manager};

pub enum Start {
    Manual {
        region: Box<Region>,
        fast: bool,
        force: bool,
    },
    Auto,
}
struct Worker<'a> {
    app: &'a AppHandle,
    cancel: &'a AtomicBool,
    rx: Receiver<Request>,
    login: Login,
}
struct Plan {
    id: String,
    name: String,
    city: String,
    target: Target,
    split: bool,
    apps: Vec<String>,
    process_icon: Option<String>,
    game: Option<Match>,
}
impl Plan {
    fn manual(r: &Region) -> Result<Self, String> {
        let ip = probes::resolve_ipv4(r.host(), r.port.unwrap_or(443))
            .and_then(|ip| ip.parse().ok())
            .ok_or("Cannot resolve a public IPv4 address for this destination.")?;
        let protocol = match r.probe_type.as_str() {
            "icmp" => Protocol::Icmp,
            "tcp" => Protocol::Tcp(r.port.unwrap_or(443)),
            "udp_gamelift" => Protocol::GameLift,
            _ => return Err("Unknown probe protocol.".into()),
        };
        Ok(Self {
            id: r.id.clone(),
            name: r.name.clone(),
            city: if !r.city_hint.is_empty() {
                r.city_hint.clone()
            } else if probes::target_host(&r.id) == Some(r.host()) {
                r.id.clone()
            } else {
                crate::geo::locate(ip).unwrap_or_default().to_owned()
            },
            target: Target { ip, protocol },
            split: r.routing_mode == "split",
            apps: r.split_apps.clone(),
            process_icon: None,
            game: None,
        })
    }
    fn auto(game: Match) -> Self {
        let city = game
            .region
            .clone()
            .or_else(|| {
                if game.valve {
                    None
                } else {
                    crate::geo::locate(game.ip).map(str::to_owned)
                }
            })
            .unwrap_or_default();
        let location = if city.is_empty() {
            game.ip.to_string()
        } else {
            city.clone()
        };
        let name = if game.valve {
            format!("{} · SDR ({location})", game.game)
        } else {
            format!("{} ({location})", game.game)
        };
        Self {
            id: format!("auto:{}", game.ip),
            name,
            city,
            target: Target {
                ip: game.ip,
                protocol: Protocol::Icmp,
            },
            split: true,
            apps: vec![game.process.clone()],
            process_icon: game.process_icon(),
            game: Some(game),
        }
    }
    fn mode(&self) -> Mode {
        if !self.split {
            return Mode::Full;
        }
        let mut ips = vec![self.target.ip];
        if let Some(m) = &self.game {
            ips.push(m.ip);
            ips.extend(&m.routes);
        }
        ips.sort_unstable();
        ips.dedup();
        Mode::Split(ips)
    }
    fn routing(&self) -> &'static str {
        if self.split {
            "split"
        } else {
            "full"
        }
    }
    fn scan(&self, fast: bool) -> Value {
        json!({"region_id":self.id,"region_name":self.name,"process_icon":self.process_icon,"routing_mode":self.routing(),"target_ip":self.target.ip,"fast_connect":fast,"auto_initiated":self.game.is_some(),"routes":[],"progress":0.0,"message":"Selecting route…"})
    }
}

pub fn run(
    app: &AppHandle,
    start: Start,
    cancel: &AtomicBool,
    rx: Receiver<Request>,
) -> Result<(), String> {
    let login = vault::read(None)
        .ok()
        .flatten()
        .ok_or("Cannot read saved credentials. Please sign in again.")?;
    let worker = Worker {
        app,
        cancel,
        rx,
        login,
    };
    let mut detector = Detector::default();
    match start {
        Start::Auto => worker.watch(&mut detector),
        Start::Manual {
            region,
            fast,
            force,
        } => {
            change(app, |m| {
                m.screen = if fast {
                    Screen::Connecting
                } else {
                    Screen::Scanning
                };
                m.view.scan = json!({"region_id":region.id,"fast_connect":fast,"routing_mode":region.routing_mode});
            });
            let plan = Plan::manual(&region)?;
            let (servers, baseline) = if fast {
                let servers = worker.candidates(&plan.city, force)?;
                let stats = plan.target.measure(3, cancel, None, |_, _| {})?;
                (servers, stats.median())
            } else {
                worker.compare(&plan, force)?
            };
            worker.connect_and_monitor(&plan, servers, baseline, &mut detector)
        }
    }
}

fn reliable(stats: &Stats) -> Option<f64> {
    if stats.samples.len() < 3 || stats.loss() > 10.0 {
        None
    } else {
        stats.median()
    }
}
fn worthwhile(direct: f64, candidate: &Stats, valve: bool) -> bool {
    reliable(candidate).is_some_and(|ms| direct - ms >= if valve { 5.0 } else { 3.0 })
}
fn valve_probe(active: Ipv4Addr, sibling: Option<Ipv4Addr>, direct: f64) -> Option<Ipv4Addr> {
    sibling.filter(|ip| *ip != active && direct > 18.0)
}

impl Worker<'_> {
    fn checkpoint(&self) -> Result<(), String> {
        if self.cancel.load(Ordering::Acquire) {
            Err("Cancelled".into())
        } else {
            Ok(())
        }
    }
    fn event(&self, event: Value) {
        let _ = self.app.emit("exited", event);
    }
    fn stage(&self, stage: &str, detail: &str) {
        self.event(json!({"type":"connect_stage","stage":stage,"detail":detail}));
    }
    fn wait(&self, duration: Duration) -> Result<Option<Request>, String> {
        self.checkpoint()?;
        let result = match self.rx.recv_timeout(duration) {
            Ok(r) => Some(r),
            Err(RecvTimeoutError::Timeout) => None,
            Err(_) => return Err("Session closed.".into()),
        };
        self.checkpoint()?;
        Ok(result)
    }
    fn candidates(&self, city: &str, force: bool) -> Result<Vec<Server>, String> {
        let state = self.app.state::<Controller>();
        let mut scanner = loop {
            self.checkpoint()?;
            if let Ok(guard) = state.scanner.try_lock() {
                break guard;
            }
            self.wait(Duration::from_millis(150))?;
        };
        let then = std::cell::Cell::new(Instant::now());
        let servers = scanner.candidates(city, force, self.cancel, |done, total| {
            if then.get().elapsed() >= Duration::from_millis(350) || done == total {
                self.stage("select", &format!("{done} / {total}"));
                then.set(Instant::now());
            }
        })?;
        self.checkpoint()?;
        if servers.is_empty() {
            return Err("No available VPN candidates.".into());
        }
        Ok(servers)
    }
    fn watch(&self, detector: &mut Detector) -> Result<(), String> {
        let mut selected = None::<String>;
        loop {
            self.checkpoint()?;
            change(self.app, |m| {
                m.screen = Screen::Auto;
                m.view = SessionView {
                    auto_mode: json!({"enabled":true,"status":"watching","target_app":selected}),
                    ..Default::default()
                };
            });
            let mut last_lobby = None;
            let game = loop {
                self.checkpoint()?;
                let state = self.app.state::<Controller>();
                selected = state.model.lock().unwrap().view.auto_mode["target_app"]
                    .as_str()
                    .map(String::from);
                let found = detector.poll(selected.as_deref());
                self.checkpoint()?;
                {
                    let mut m = state.model.lock().unwrap();
                    if m.view.auto_mode["target_app"].as_str() != selected.as_deref() {
                        continue;
                    }
                    if let Some(game) = found {
                        m.screen = Screen::Connecting;
                        m.view.auto_mode["status"] = json!("connecting");
                        m.view.auto_mode["match"] = json!({"game":game.game,"process":game.process,"remote_ip":game.ip,"remote_port":game.port,"proto":game.proto});
                        break game;
                    }
                    if detector.lobby != last_lobby {
                        last_lobby = detector.lobby.clone();
                        m.view.auto_mode["lobby_game"] = json!(last_lobby);
                        m.emit(self.app);
                    }
                }
                self.wait(Duration::from_secs(2))?;
            };
            // A target-change wakeup may have arrived while the detector was polling.
            while self.rx.try_recv().is_ok() {}
            self.checkpoint()?;
            let mut plan = Plan::auto(game);
            change(self.app, |m| {
                m.view.scan = plan.scan(true);
            });
            let (choice, direct) = self.auto_choice(&mut plan, detector, selected.as_deref())?;
            self.checkpoint()?;
            if choice.is_some() {
                // A comparison can outlast a match. Never route a stale endpoint.
                let original = plan.game.as_ref().unwrap();
                if !detector
                    .poll(selected.as_deref())
                    .is_some_and(|m| m.process == original.process && m.ip == original.ip)
                {
                    continue;
                }
            }
            self.connect_and_monitor(&plan, choice.into_iter().collect(), direct, detector)?;
        }
    }
    fn auto_choice(
        &self,
        plan: &mut Plan,
        detector: &mut Detector,
        selected: Option<&str>,
    ) -> Result<(Option<Server>, Option<f64>), String> {
        let game = plan.game.as_ref().unwrap();
        let count = if game.valve { 5 } else { 3 };
        let mut stats = plan.target.measure(count, self.cancel, None, |_, _| {})?;
        if stats.samples.is_empty() && !game.valve {
            if game.proto == "TCP" && game.port != 0 {
                plan.target.protocol = Protocol::Tcp(game.port);
            } else if let Some(ip) = probes::target_host(&plan.city)
                .and_then(|h| probes::resolve_ipv4(h, probes::GAMELIFT_PORT))
                .and_then(|s| s.parse().ok())
            {
                plan.target = Target {
                    ip,
                    protocol: Protocol::GameLift,
                };
                plan.name.push_str(" · AWS");
            } else {
                return Ok((None, None));
            }
            stats = plan.target.measure(count, self.cancel, None, |_, _| {})?;
        }
        let Some(direct) = reliable(&stats) else {
            return Ok((None, stats.median()));
        };
        let mut test = plan.target;
        let mut comparison = direct;
        if game.valve {
            let Some(ip) = valve_probe(game.ip, game.sibling, direct) else {
                return Ok((None, Some(direct)));
            };
            test.ip = ip;
            let sibling = test.measure(count, self.cancel, None, |_, _| {})?;
            let Some(ms) = reliable(&sibling) else {
                return Ok((None, Some(direct)));
            };
            comparison = comparison.min(ms);
        }
        let mut best = None;
        let mut best_ms = comparison;
        for server in self.candidates(&plan.city, false)? {
            self.checkpoint()?;
            // Steam can change front relays during prescreen. Recheck before every /32 trial.
            if game.valve
                && !detector.poll(selected).is_some_and(|m| {
                    m.process == game.process && m.ip == game.ip && m.sibling == Some(test.ip)
                })
            {
                return Ok((None, Some(direct)));
            }
            self.stage("tunnel", &server.label());
            let result = self.trial(&server, test, count, |_, _| {});
            match result {
                Ok(st)
                    if worthwhile(comparison, &st, game.valve)
                        && st.median().unwrap() < best_ms =>
                {
                    best_ms = st.median().unwrap();
                    best = Some(server);
                }
                Err(e) if e.starts_with("AUTH_FAILED:") => return Err(e),
                _ => {}
            }
        }
        Ok((best, Some(direct)))
    }
    fn trial(
        &self,
        server: &Server,
        target: Target,
        count: usize,
        callback: impl FnMut(usize, Option<f64>),
    ) -> Result<Stats, String> {
        let mut vpn = Tunnel::connect(
            server,
            &self.login,
            Mode::Split(vec![target.ip]),
            self.cancel,
        )?;
        let local = vpn.local_ip();
        if network::local(target.ip) != Some(local) {
            return Err("VPN test route not installed.".into());
        }
        let stats = target.measure(count, self.cancel, Some(local), callback)?;
        if !vpn.alive() || network::local(target.ip) != Some(local) {
            return Err("VPN route lost during test.".into());
        }
        Ok(stats)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn never_test_the_active_valve_relay() {
        let a = Ipv4Addr::new(1, 2, 3, 4);
        let b = Ipv4Addr::new(1, 2, 3, 5);
        assert_eq!(valve_probe(a, Some(b), 18.), None);
        assert_eq!(valve_probe(a, None, 42.), None);
        assert_eq!(valve_probe(a, Some(a), 42.), None);
        assert_eq!(valve_probe(a, Some(b), 42.), Some(b));
    }
    #[test]
    fn no_auto_switch_on_loss_or_marginal_improvement() {
        let mut stats = Stats {
            sent: 5,
            samples: vec![20.; 4],
        };
        assert!(!worthwhile(50., &stats, false));
        stats.samples.push(20.);
        assert!(worthwhile(23., &stats, false));
        assert!(!worthwhile(24.9, &stats, true));
        assert!(worthwhile(25., &stats, true));
    }
}
