use super::*;
use crate::telemetry::Monitor;
use std::{sync::mpsc, thread};

struct Backup {
    server: Server,
    path: Option<network::Path>,
}
struct Foreground {
    vpn: Tunnel,
    server: Server,
}

fn suggestion(avg: f64, stats: &Stats) -> Option<(f64, f64)> {
    let ms = reliable(stats)?;
    let saved = avg - ms;
    (saved >= 8. || (saved >= 5. && saved >= avg * 0.1)).then_some((ms, saved))
}

impl Worker<'_> {
    fn connect(&self, plan: &Plan, servers: &[Server]) -> Result<Option<Foreground>, String> {
        if servers.is_empty() {
            return Ok(None);
        }
        let mut error = String::from("No working VPN route.");
        for s in servers {
            self.checkpoint()?;
            self.stage("tunnel", &s.label());
            let mut vpn = match Tunnel::connect(s, &self.login, plan.mode(), self.cancel) {
                Ok(v) => v,
                Err(e) if e.starts_with("AUTH_FAILED:") => return Err(e),
                Err(e) => {
                    error = e;
                    continue;
                }
            };
            self.stage("adapter", vpn.driver_name());
            let local = vpn.local_ip();
            let deadline = Instant::now() + Duration::from_secs(4);
            while network::local(plan.target.ip) != Some(local)
                && Instant::now() < deadline
                && vpn.alive()
            {
                self.wait(Duration::from_millis(150))?;
            }
            self.stage("routing", plan.routing());
            if network::local(plan.target.ip) != Some(local) || !vpn.alive() {
                error = "Windows did not activate the selected VPN route.".into();
                continue;
            }
            self.stage("verify", &plan.name);
            if plan.target.sample(Some(local)).is_none()
                && probes::probe_tcp_once(
                    "1.1.1.1",
                    443,
                    Duration::from_millis(1200),
                    Some(&local.to_string()),
                )
                .is_none()
            {
                error =
                    "VPN control channel connected, but data traffic could not be verified.".into();
                continue;
            }
            self.checkpoint()?;
            return Ok(Some(Foreground {
                vpn,
                server: s.clone(),
            }));
        }
        Err(error)
    }
    pub(super) fn connect_and_monitor(
        &self,
        plan: &Plan,
        mut servers: Vec<Server>,
        baseline: Option<f64>,
        detector: &mut Detector,
    ) -> Result<(), String> {
        loop {
            let backups: Vec<_> = servers
                .iter()
                .map(|s| Backup {
                    server: s.clone(),
                    path: s.ip.parse().ok().and_then(network::Path::capture),
                })
                .collect();
            let mut active = self.connect(plan, &servers)?;
            self.checkpoint()?;
            let local = active.as_ref().map(|a| a.vpn.local_ip());
            let driver = active
                .as_ref()
                .map(|a| a.vpn.driver_name())
                .unwrap_or("Direct");
            let server=active.as_ref().map(|a|json!({"label":a.server.label(),"host":a.server.host,"ip":a.server.ip,"city":a.server.city,"load":a.server.load}));
            change(self.app, |m| {
                m.screen = Screen::Connected;
                m.view.telemetry = Value::Null;
                m.view.scan = Value::Null;
                m.view.shadow = None;
                m.view.better_route = Value::Null;
                if plan.game.is_some() {
                    m.view.auto_mode["status"] = json!("connected");
                }
                m.view.connection = json!({"active":true,"mode":if local.is_some(){"vpn"}else{"direct"},"routing_mode":plan.routing(),
                    "server":server,"region_id":plan.id,"region_name":plan.name,"process_icon":plan.process_icon,
                    "target_ip":plan.target.ip,"driver":driver,"tunnel_ip":local,"auto_mode":plan.game.is_some(),"direct_baseline_ms":baseline});
            });
            let (tx, rx) = mpsc::channel();
            let stop = AtomicBool::new(false);
            let switch = thread::scope(|scope| {
                let mut shadow_worker = None;
                if let Some(fg) = active
                    .as_ref()
                    .filter(|_| plan.game.is_none() && backups.len() > 1)
                {
                    let pid = fg.vpn.pid();
                    let foreground = fg.vpn.local_ip();
                    let host = fg.server.host.clone();
                    let login = &self.login;
                    let app = self.app;
                    let stop = &stop;
                    let handle = scope.spawn(move || {
                        // Avoid back-to-back logins while the foreground route settles.
                        let deadline = Instant::now() + Duration::from_secs(15);
                        while Instant::now() < deadline {
                            if stop.load(Ordering::Acquire) {
                                return;
                            }
                            thread::park_timeout(
                                deadline.saturating_duration_since(Instant::now()),
                            );
                        }
                        for b in backups
                            .into_iter()
                            .filter(|b| b.server.host != host)
                            .take(2)
                        {
                            if stop.load(Ordering::Acquire) {
                                break;
                            }
                            change(app, |m| m.view.shadow = Some(b.server.label()));
                            let stats = shadow(&b, plan, pid, foreground, login, stop);
                            if let Ok(stats) = stats {
                                let _ = tx.send((b.server, stats));
                            } else if stats.is_err_and(|e| e.starts_with("AUTH_FAILED:")) {
                                break;
                            }
                        }
                        change(app, |m| m.view.shadow = None);
                    });
                    shadow_worker = Some(handle.thread().clone());
                }
                let result = self.monitor(plan, detector, active.as_mut(), rx);
                stop.store(true, Ordering::Release);
                if let Some(thread) = shadow_worker {
                    thread.unpark();
                }
                result
            });
            drop(active);
            let Some(host) = switch? else {
                return Ok(());
            };
            if !servers.iter().any(|s| s.host == host) {
                return Err("Route not in current candidates.".into());
            }
            servers.sort_by_key(|s| s.host != host);
            change(self.app, |m| {
                m.screen = Screen::Connecting;
                m.view = SessionView {
                    scan: plan.scan(true),
                    ..Default::default()
                };
            });
        }
    }
    fn monitor(
        &self,
        plan: &Plan,
        detector: &mut Detector,
        mut active: Option<&mut Foreground>,
        rx: Receiver<(Server, Stats)>,
    ) -> Result<Option<String>, String> {
        let local = active.as_ref().map(|f| f.vpn.local_ip());
        let mut monitor = Monitor::new(local.or_else(|| network::local(plan.target.ip)));
        let apps: Vec<_> = plan.apps.iter().map(String::as_str).collect();
        let mut games = vec![];
        let mut primary_game_ip: Option<Ipv4Addr> = None;
        let mut game_icmp_misses: u32 = 0;
        let mut displayed_exe = None;
        let mut misses = 0;
        let mut tick = 0u64;
        let mut trials = Vec::new();
        let mut offered = None;
        loop {
            self.checkpoint()?;
            let started = Instant::now();
            if let Some(fg) = active.as_mut() {
                if !fg.vpn.alive() || network::local(plan.target.ip) != local {
                    return Err("VPN route disconnected.".into());
                }
            }
            if tick % 3 == 0 {
                let mut detected = detector.poll_many(&apps);
                if let Some(game) = &plan.game {
                    detected.retain(|d| {
                        d.process.eq_ignore_ascii_case(&game.process)
                            && (!game.valve || game.ip == d.ip || game.routes.contains(&d.ip))
                    });
                    if detected.is_empty() {
                        misses += 1;
                    } else {
                        misses = 0;
                    }
                    if misses >= 4 {
                        return Ok(None);
                    }
                }
                // Manual sessions keep their region flag in the header. Only update the
                // game card when the primary executable changes, never in 1 Hz telemetry.
                if plan.game.is_none() {
                    if let Some(game) = detected.first() {
                        if displayed_exe != game.executable {
                            displayed_exe = game.executable.clone();
                            let icon = game.process_icon();
                            change(self.app, |m| {
                                m.view.connection["process_icon"] = json!(icon)
                            });
                        }
                    }
                }
                games.clear();
                let next_game_ip = detected.first().map(|d| d.ip);
                if next_game_ip != primary_game_ip {
                    primary_game_ip = next_game_ip;
                    game_icmp_misses = 0;
                }
                for d in detected {
                    if let Some(fg) = active.as_mut().filter(|_| plan.split) {
                        let destinations = if d.valve {
                            std::slice::from_ref(&d.ip)
                        } else {
                            &d.routes[..]
                        };
                        for &ip in destinations {
                            if network::local(ip) != local {
                                fg.vpn.add_route(ip)?;
                            }
                        }
                    }
                    let routed = local.is_some() && network::local(d.ip) == local;
                    games.push(json!({"game":d.game,"process":d.process,"ping_ms":Value::Null,"endpoints":[{"remote_ip":d.ip,"remote_port":d.port,"proto":d.proto,"routed_via_vpn":routed}]}));
                }
            }
            // Measure primary detected game server IP independently (in parallel with region beacon)
            // so the Game Card displays true game-server RTT rather than copying the region beacon ping.
            let should_probe_game = primary_game_ip.is_some_and(|gip| {
                gip != plan.target.ip && (game_icmp_misses < 3 || tick % 15 == 0)
            });
            let (ping, game_ping) = if should_probe_game {
                let gip = primary_game_ip.unwrap();
                thread::scope(|s| {
                    let g_handle =
                        s.spawn(move || probes::win32_icmp_ping(&gip.to_string(), 650, None));
                    let target_rtt = plan.target.sample(local);
                    let game_rtt = g_handle.join().ok().flatten();
                    (target_rtt, game_rtt)
                })
            } else {
                let target_rtt = plan.target.sample(local);
                let reused = primary_game_ip
                    .filter(|&gip| gip == plan.target.ip)
                    .and(target_rtt);
                (target_rtt, reused)
            };
            if should_probe_game {
                if game_ping.is_some() {
                    game_icmp_misses = 0;
                } else {
                    game_icmp_misses = game_icmp_misses.saturating_add(1);
                }
            }
            if let Some(first_game) = games.first_mut() {
                first_game["ping_ms"] = json!(game_ping.map(probes::round1));
            }
            self.checkpoint()?;
            let snapshot = monitor.sample(
                ping,
                &games,
                local.is_none() || network::local(plan.target.ip) == local,
            );
            trials.extend(rx.try_iter());
            if let Some(avg) = snapshot["avg_ms"].as_f64().filter(|_| tick >= 2) {
                for (server, stats) in trials.drain(..) {
                    if let Some((ms, saved)) = suggestion(avg, &stats) {
                        if offered.is_none_or(|prior| ms < prior) {
                            offered = Some(ms);
                            change(
                                self.app,
                                |m| m.view.better_route = json!({"host":server.host,"label":server.label(),"city":server.city,"ms":ms,"saved_ms":saved}),
                            );
                        }
                    }
                }
            }
            let state = self.app.state::<Controller>();
            state.model.lock().unwrap().view.telemetry = snapshot.clone();
            self.event(json!({"type":"telemetry","telemetry":snapshot}));
            tick += 1;
            if let Some(Request::Switch(host)) =
                self.wait(Duration::from_secs(1).saturating_sub(started.elapsed()))?
            {
                return Ok(Some(host));
            }
        }
    }
}

/// Shadow traffic is source-bound to a second Wintun interface. No target or DNS routes.
fn shadow(
    backup: &Backup,
    plan: &Plan,
    pid: u32,
    foreground: Ipv4Addr,
    login: &Login,
    cancel: &AtomicBool,
) -> Result<Stats, String> {
    let _path = if plan.split {
        None
    } else {
        Some(
            backup
                .path
                .and_then(network::Path::bypass)
                .ok_or("No independent route for the backup server.")?,
        )
    };
    let mut vpn = Tunnel::connect(&backup.server, login, Mode::Shadow(pid), cancel)?;
    let source = vpn.local_ip();
    if source == foreground || network::local(plan.target.ip) != Some(foreground) {
        return Err("Shadow adapter conflict.".into());
    }
    let stats = plan.target.measure(5, cancel, Some(source), |_, _| {})?;
    if !vpn.alive() || network::local(plan.target.ip) != Some(foreground) {
        return Err("Route changed during verification.".into());
    }
    Ok(stats)
}

#[test]
fn switch_suggestion_needs_a_reliable_meaningful_gain() {
    let stats = Stats {
        sent: 5,
        samples: vec![45.; 5],
    };
    assert!(suggestion(49., &stats).is_none());
    assert_eq!(suggestion(50., &stats), Some((45., 5.)));
    let stats = Stats {
        sent: 5,
        samples: vec![92.; 5],
    };
    assert!(suggestion(99., &stats).is_none());
    assert!(suggestion(100., &stats).is_some());
}
