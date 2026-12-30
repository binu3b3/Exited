//! NordVPN entrance prescreen: one native echo per /24, then a small regional retest.
use crate::{
    catalog::{self, Server},
    probes,
};
use std::{
    collections::{HashMap, HashSet},
    net::Ipv4Addr,
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc, Mutex,
    },
    thread,
    time::{Duration, Instant},
};

const CACHE_TTL: Duration = Duration::from_secs(180);
const MAX_WORKERS: usize = 64;
const TIMEOUT_MS: u32 = 750;

#[derive(Default)]
pub struct Scanner {
    catalog: Option<Catalog>,
}

struct Catalog {
    fetched: Instant,
    count: usize,
    entries: Vec<Entry>,
    scanned: bool,
    picks: HashMap<Plan, Vec<Entry>>,
    last_plan: Option<Plan>,
}

#[derive(Clone)]
struct Entry {
    server: Server,
    prefix: u32,
    ms: Option<f64>,
    instability_ms: f64,
}

impl Entry {
    fn score(&self) -> f64 {
        let load = self.server.load;
        let penalty = match load {
            0..=45 => 0.0,
            46..=75 => f64::from(load - 45) * 0.15,
            _ => 4.5 + f64::from(load - 75) * 0.5,
        };
        self.ms.unwrap_or(f64::INFINITY) + self.instability_ms + penalty
    }

    fn rank(&self, other: &Self) -> std::cmp::Ordering {
        self.score()
            .total_cmp(&other.score())
            .then_with(|| self.server.load.cmp(&other.server.load))
            .then_with(|| self.server.host.cmp(&other.server.host))
    }
}

#[derive(Clone, Copy, Eq, PartialEq, Hash)]
struct Plan {
    primary: &'static [&'static str],
    relays: &'static [&'static str],
    quota: usize,
}

fn plan(region: &str) -> Plan {
    let route = |primary, relays, quota| Plan {
        primary,
        relays,
        quota,
    };
    match region {
        "Tokyo" | "Osaka" => route(&["Tokyo", "Osaka"], &["Seattle", "Vancouver", "Seoul"], 2),
        "Seoul" => route(
            &["Seoul"],
            &["Tokyo", "Osaka", "Taipei", "Seattle", "Vancouver"],
            1,
        ),
        "Singapore" => route(
            &["Singapore"],
            &["Tokyo", "Hong Kong", "Taipei", "Seattle"],
            1,
        ),
        "Hong Kong" => route(
            &["Hong Kong"],
            &["Tokyo", "Taipei", "Singapore", "Seattle"],
            1,
        ),
        "Sydney" => route(
            &["Sydney"],
            &["Melbourne", "Auckland", "Los Angeles", "Singapore", "Tokyo"],
            2,
        ),
        "Oregon" => route(
            &["Seattle", "Vancouver"],
            &["San Francisco", "Los Angeles"],
            2,
        ),
        "N. California" => route(
            &["San Francisco", "Los Angeles"],
            &["Seattle", "Vancouver"],
            2,
        ),
        "Los Angeles" => route(
            &["Los Angeles", "San Francisco"],
            &["Seattle", "Phoenix", "Dallas"],
            2,
        ),
        "LoL NA" | "Chicago" => route(
            &["Chicago"],
            &["Toronto", "Dallas", "Seattle", "Vancouver"],
            2,
        ),
        "Frankfurt" => route(
            &["Frankfurt"],
            &["Amsterdam", "London", "Toronto", "New York"],
            2,
        ),
        "London" => route(
            &["London"],
            &["Amsterdam", "Frankfurt", "New York", "Toronto"],
            2,
        ),
        "Seattle" => route(&["Seattle"], &["Vancouver", "San Francisco"], 2),
        "Dallas" => route(&["Dallas"], &["Chicago", "Phoenix"], 2),
        "Toronto" => route(&["Toronto"], &["Chicago", "New York"], 2),
        "New York" => route(&["New York"], &["Toronto", "Chicago"], 2),
        "Ashburn" => route(&["Ashburn", "Manassas"], &["New York", "Atlanta"], 2),
        "Atlanta" => route(&["Atlanta"], &["Miami", "Dallas"], 2),
        "Miami" => route(&["Miami"], &["Atlanta", "Dallas"], 2),
        "Taipei" => route(&["Taipei"], &["Hong Kong", "Tokyo"], 2),
        "Amsterdam" => route(&["Amsterdam"], &["Frankfurt", "London"], 2),
        "Paris" => route(&["Paris"], &["Frankfurt", "London"], 2),
        "Madrid" => route(&["Madrid"], &["Paris", "London"], 2),
        "Warsaw" => route(&["Warsaw"], &["Frankfurt", "Stockholm"], 2),
        "Stockholm" => route(&["Stockholm"], &["Frankfurt", "Warsaw"], 2),
        "Vienna" => route(&["Vienna"], &["Frankfurt", "Warsaw"], 2),
        "Istanbul" => route(&["Istanbul"], &["Vienna", "Frankfurt"], 2),
        "Dubai" => route(&["Dubai"], &["Istanbul", "Singapore"], 2),
        "Sao Paulo" => route(&["Sao Paulo", "São Paulo"], &["Santiago", "Miami"], 2),
        "Santiago" | "Lima" => route(&["Santiago", "Lima"], &["Sao Paulo", "Miami"], 2),
        "Mumbai" | "Chennai" => route(&["Mumbai", "Chennai"], &["Singapore", "Hong Kong"], 2),
        _ => route(&[], &[], 0),
    }
}

fn checkpoint(cancel: &AtomicBool) -> Result<(), String> {
    if cancel.load(Ordering::Relaxed) {
        Err("cancelled".into())
    } else {
        Ok(())
    }
}

// Only the caller reports progress; workers take one entry at a time so a slow
// subnet doesn't block a fixed chunk. No worker survives a cancelled scan.
fn measure(
    entries: &mut [Entry],
    cancel: &AtomicBool,
    progress: impl Fn(usize, usize),
    probe: impl Fn(&mut Entry) + Sync,
) -> Result<(), String> {
    checkpoint(cancel)?;
    let total = entries.len();
    let jobs = Mutex::new(entries.iter_mut());
    let (tx, rx) = mpsc::channel();
    thread::scope(|scope| {
        for _ in 0..total.min(MAX_WORKERS) {
            let (tx, jobs, probe) = (tx.clone(), &jobs, &probe);
            thread::Builder::new()
                .spawn_scoped(scope, move || {
                    while !cancel.load(Ordering::Relaxed) {
                        let Some(entry) = jobs.lock().unwrap().next() else {
                            break;
                        };
                        probe(entry);
                        if tx.send(()).is_err() {
                            break;
                        }
                    }
                })
                .map_err(|e| format!("Could not start prescreen worker: {e}"))?;
        }
        drop(tx);
        for (i, ()) in rx.into_iter().enumerate() {
            checkpoint(cancel)?;
            progress(i + 1, total);
        }
        checkpoint(cancel)
    })
}

fn finalists(entries: &[Entry], plan: Plan) -> Vec<Entry> {
    if plan.primary.is_empty() {
        // Never assume an unknown destination is in Asia. Retest the best measured entrances.
        let mut ranked: Vec<_> = entries.iter().collect();
        ranked.sort_unstable_by(|a, b| a.rank(b));
        return ranked.into_iter().take(12).cloned().collect();
    }
    let mut pool = Vec::new();
    for (i, city) in plan.primary.iter().chain(plan.relays).enumerate() {
        let limit = if i < plan.primary.len() { 6 } else { 3 };
        let mut local: Vec<_> = entries
            .iter()
            .filter(|e| e.server.city.eq_ignore_ascii_case(city))
            .collect();
        local.sort_unstable_by(|a, b| a.rank(b));
        // Only rescue over TCP when the entire city was silent on ICMP.
        let silent = local.first().is_some_and(|e| e.ms.is_none());
        pool.extend(
            local
                .into_iter()
                .filter(|e| silent || e.ms.is_some())
                .take(limit)
                .cloned(),
        );
    }
    pool
}

fn choose(mut pool: Vec<Entry>, plan: Plan) -> Vec<Entry> {
    // When the network blocks both methods, still allow OpenVPN verification
    // of the least-loaded nodes. Otherwise prefer only measured routes.
    if pool.iter().any(|e| e.ms.is_some()) {
        pool.retain(|e| e.ms.is_some());
    }
    pool.sort_unstable_by(Entry::rank);
    let (mut primary, mut relays): (Vec<_>, Vec<_>) = pool.into_iter().partition(|e| {
        plan.primary
            .iter()
            .any(|name| e.server.city.eq_ignore_ascii_case(name))
    });
    // Prefer a second upstream /16 when it costs at most 12 ms.
    if let Some(first) = primary.first().filter(|e| e.ms.is_some()) {
        if let Some(i) = primary
            .iter()
            .position(|e| e.prefix >> 8 != first.prefix >> 8 && e.score() <= first.score() + 12.0)
        {
            let alternate = primary.remove(i);
            primary.insert(1, alternate);
        }
    }
    let mut picks: Vec<_> = primary.drain(..plan.quota.min(primary.len())).collect();
    for city in plan.relays {
        if picks.len() == 3 {
            break;
        }
        if let Some(i) = relays
            .iter()
            .position(|e| e.server.city.eq_ignore_ascii_case(city))
        {
            picks.push(relays.remove(i));
        }
    }
    picks.extend(primary.into_iter().chain(relays).take(3 - picks.len()));
    picks
}

#[derive(Clone, Copy)]
enum Method {
    Echo,
    Tcp,
}

impl Scanner {
    fn catalog(
        &mut self,
        fetch: impl FnOnce() -> Result<Vec<Server>, String>,
    ) -> Result<&mut Catalog, String> {
        if self
            .catalog
            .as_ref()
            .is_none_or(|c| c.fetched.elapsed() >= CACHE_TTL)
        {
            let mut servers = fetch()?;
            let count = servers.len();
            servers.sort_unstable_by(|a, b| (a.load, &a.host).cmp(&(b.load, &b.host)));
            let mut seen = HashSet::new();
            let entries: Vec<_> = servers
                .into_iter()
                .filter_map(|server| {
                    let prefix = u32::from(server.ip.parse::<Ipv4Addr>().ok()?) >> 8;
                    seen.insert(prefix).then_some(Entry {
                        server,
                        prefix,
                        ms: None,
                        instability_ms: 0.0,
                    })
                })
                .collect();
            if entries.is_empty() {
                return Err("No NordVPN servers available.".into());
            }
            self.catalog = Some(Catalog {
                fetched: Instant::now(),
                count,
                entries,
                scanned: false,
                picks: HashMap::new(),
                last_plan: None,
            });
        }
        Ok(self.catalog.as_mut().unwrap())
    }

    pub fn warm(&mut self) -> Result<usize, String> {
        Ok(self.catalog(catalog::fetch_servers)?.count)
    }

    /// Report the measured RTT, not the load or stability penalties used for ranking.
    pub fn entrance_ms(&self, server: &Server) -> Option<f64> {
        let fleet = self.catalog.as_ref().filter(|c| c.scanned)?;
        let last = fleet.last_plan.and_then(|plan| fleet.picks.get(&plan));
        last.into_iter()
            .flatten()
            .chain(&fleet.entries)
            .find(|e| e.server.ip == server.ip)?
            .ms
    }

    pub fn candidates(
        &mut self,
        region: &str,
        force: bool,
        cancel: &AtomicBool,
        progress: impl Fn(usize, usize),
    ) -> Result<Vec<Server>, String> {
        self.scan(
            region,
            force,
            cancel,
            progress,
            catalog::fetch_servers,
            |ip, method| match method {
                Method::Echo => probes::win32_icmp_ping(ip, TIMEOUT_MS, None),
                Method::Tcp => {
                    probes::probe_tcp_once(ip, 443, Duration::from_millis(TIMEOUT_MS.into()), None)
                }
            },
        )
    }

    fn scan(
        &mut self,
        region: &str,
        force: bool,
        cancel: &AtomicBool,
        progress: impl Fn(usize, usize),
        fetch: impl FnOnce() -> Result<Vec<Server>, String>,
        probe: impl Fn(&str, Method) -> Option<f64> + Sync,
    ) -> Result<Vec<Server>, String> {
        checkpoint(cancel)?;
        let fleet = self.catalog(fetch)?;
        checkpoint(cancel)?;
        let plan = plan(region);
        let total = fleet.entries.len();
        if force || !fleet.scanned {
            fleet.scanned = false;
            fleet.picks.clear();
            measure(&mut fleet.entries, cancel, &progress, |e| {
                e.ms = probe(&e.server.ip, Method::Echo);
            })?;
            fleet.scanned = true;
        } else {
            progress(total, total);
            checkpoint(cancel)?;
        }
        if let Some(picks) = fleet.picks.get(&plan) {
            fleet.last_plan = Some(plan);
            return Ok(picks.iter().map(|e| e.server.clone()).collect());
        }
        let mut pool = finalists(&fleet.entries, plan);
        measure(
            &mut pool,
            cancel,
            |_, _| {},
            |e| {
                let Some(first) = e.ms else {
                    e.ms = probe(&e.server.ip, Method::Tcp);
                    return;
                };
                let mut stats = probes::Stats {
                    sent: 3,
                    samples: vec![first],
                };
                for _ in 0..2 {
                    if cancel.load(Ordering::Relaxed) {
                        return;
                    }
                    if let Some(ms) = probe(&e.server.ip, Method::Echo) {
                        stats.samples.push(ms);
                    }
                }
                let jitter = (stats.jitter().unwrap_or_default() * 0.5).min(15.0);
                e.ms = stats.median();
                // Each missed sample adds 20 ms to the ranking, not the displayed RTT.
                e.instability_ms = jitter + stats.loss() * 0.6;
            },
        )?;
        let picks = choose(pool, plan);
        checkpoint(cancel)?;
        if picks.is_empty() {
            return Err(format!("No NordVPN servers available for {region}."));
        }
        fleet.last_plan = Some(plan);
        let servers = picks.iter().map(|e| e.server.clone()).collect();
        if picks.iter().any(|e| e.ms.is_some()) {
            fleet.picks.insert(plan, picks);
        } else if fleet.entries.iter().all(|e| e.ms.is_none()) {
            // Do not hold a transient total outage for the entire cache TTL.
            fleet.scanned = false;
        }
        Ok(servers)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;

    fn server(name: &str, city: &str, ip: &str, load: u32) -> Server {
        Server {
            host: name.into(),
            city: city.into(),
            ip: ip.into(),
            load,
        }
    }

    #[test]
    fn ranks_distinct_subnets_by_latency_load_and_region() {
        let mut scanner = Scanner::default();
        let cancel = AtomicBool::new(false);
        let done = Cell::new(0);
        let picks = scanner
            .scan(
                "Tokyo",
                false,
                &cancel,
                |n, total| {
                    assert_eq!(total, 6);
                    assert_eq!(n, done.get() + 1);
                    done.set(n);
                },
                || {
                    Ok(vec![
                        server("same-subnet", "Tokyo", "192.0.2.2", 25),
                        server("best", "TOKYO", "192.0.2.1", 10),
                        server("busy", "Tokyo", "192.0.3.1", 99),
                        server("slow", "Tokyo", "192.0.4.1", 3),
                        server("backup", "Osaka", "192.0.5.1", 20),
                        server("relay", "Seattle", "198.51.100.1", 10),
                        server("unrelated", "London", "203.0.113.1", 1),
                    ])
                },
                |ip, _| {
                    Some(match ip {
                        "192.0.2.1" => 30.0,
                        "192.0.3.1" => 28.0,
                        "192.0.4.1" => 80.0,
                        "192.0.5.1" => 33.0,
                        "198.51.100.1" => 5.0,
                        "203.0.113.1" => 1.0,
                        _ => panic!("unexpected endpoint {ip}"),
                    })
                },
            )
            .unwrap();
        assert_eq!(done.get(), 6);
        assert_eq!(
            picks.iter().map(|s| s.host.as_str()).collect::<Vec<_>>(),
            ["best", "backup", "relay"]
        );
        assert_eq!(scanner.entrance_ms(&picks[0]), Some(30.0));
    }

    #[test]
    fn refinement_penalizes_loss_without_inflating_reported_latency() {
        use std::sync::atomic::AtomicUsize;
        let mut scanner = Scanner::default();
        let sample = AtomicUsize::new(0);
        let picks = scanner
            .scan(
                "Chicago",
                false,
                &AtomicBool::new(false),
                |_, _| {},
                || {
                    Ok(vec![
                        server("lossy", "Chicago", "192.0.2.1", 1),
                        server("stable", "Chicago", "198.51.100.1", 5),
                    ])
                },
                |ip, _| {
                    if ip == "192.0.2.1" {
                        [Some(4.0), None, Some(8.0)][sample.fetch_add(1, Ordering::Relaxed)]
                    } else {
                        Some(15.0)
                    }
                },
            )
            .unwrap();
        assert_eq!(picks[0].host, "stable");
        assert_eq!(scanner.entrance_ms(&picks[1]), Some(6.0));
    }

    #[test]
    fn reuses_catalog_and_rescued_routes_until_forced() {
        let mut scanner = Scanner::default();
        let cancel = AtomicBool::new(false);
        let first = scanner
            .scan(
                "Seoul",
                false,
                &cancel,
                |_, _| {},
                || {
                    Ok(vec![
                        server("kr", "Seoul", "192.0.2.1", 10),
                        server("jp", "Tokyo", "198.51.100.1", 20),
                        server("tw", "Taipei", "203.0.113.1", 10),
                    ])
                },
                |_, method| match method {
                    Method::Echo => None,
                    Method::Tcp => Some(42.0),
                },
            )
            .unwrap();
        assert_eq!(
            first.iter().map(|s| s.host.as_str()).collect::<Vec<_>>(),
            ["kr", "jp", "tw"]
        );
        assert_eq!(scanner.entrance_ms(&first[0]), Some(42.0));
        let cached = scanner
            .scan(
                "Seoul",
                false,
                &cancel,
                |_, _| {},
                || panic!("refetch"),
                |_, _| panic!("reprobe"),
            )
            .unwrap();
        assert_eq!(cached, first);
        let fresh = scanner
            .scan(
                "Seoul",
                true,
                &cancel,
                |_, _| {},
                || panic!("refetch"),
                |_, _| Some(12.0),
            )
            .unwrap();
        assert_eq!(scanner.entrance_ms(&fresh[0]), Some(12.0));
    }

    #[test]
    fn cancelled_scan_does_not_publish_partial_results() {
        let mut scanner = Scanner::default();
        let cancel = AtomicBool::new(true);
        let stopped = scanner.scan(
            "London",
            false,
            &cancel,
            |_, _| {},
            || panic!("fetch after cancellation"),
            |_, _| panic!("probe after cancellation"),
        );
        assert!(stopped.is_err());
        cancel.store(false, Ordering::Relaxed);
        let node = server("uk", "London", "192.0.2.1", 10);
        let interrupted = scanner.scan(
            "London",
            false,
            &cancel,
            |_, _| cancel.store(true, Ordering::Relaxed),
            || Ok(vec![node.clone()]),
            |_, _| Some(5.0),
        );
        assert!(interrupted.is_err());
        assert_eq!(scanner.entrance_ms(&node), None);
        cancel.store(false, Ordering::Relaxed);
        scanner
            .scan(
                "London",
                false,
                &cancel,
                |_, _| {},
                || panic!("refetch"),
                |_, _| Some(20.0),
            )
            .unwrap();
        assert_eq!(scanner.entrance_ms(&node), Some(20.0));
    }
}
