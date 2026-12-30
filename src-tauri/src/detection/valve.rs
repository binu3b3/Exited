//! Public Valve relay directory only. No local metadata is sent. A guessed /24,
//! an unrelated relay, or the live relay itself is never a verification target.

use super::{public, Match};
use serde_json::Value;
use std::{
    collections::{HashMap, HashSet},
    io::Read,
    net::Ipv4Addr,
    time::{Duration, Instant},
};

#[derive(Default)]
pub(super) struct Directory {
    next_fetch: Option<Instant>,
    by_ip: HashMap<Ipv4Addr, String>,
}

fn fetch() -> Option<Value> {
    let client = reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(2))
        .redirect(reqwest::redirect::Policy::none())
        .build()
        .ok()?;
    let response = client
        .get("https://api.steampowered.com/ISteamApps/GetSDRConfig/v1?appid=730")
        .send()
        .ok()?
        .error_for_status()
        .ok()?;
    serde_json::from_reader(response.take(1024 * 1024)).ok()
}

fn parse(config: &Value) -> Option<HashMap<Ipv4Addr, String>> {
    let mut out: HashMap<Ipv4Addr, String> = HashMap::new();
    for (key, pop) in config.get("pops")?.as_object()? {
        let Some(relays) = pop.get("relays").and_then(Value::as_array) else {
            continue;
        };
        if key.is_empty() || !key.bytes().all(|ch| ch.is_ascii_alphanumeric()) {
            continue;
        }
        let code = key.to_ascii_lowercase();
        for relay in relays {
            let Some(ip) = relay
                .get("ipv4")
                .and_then(Value::as_str)
                .and_then(|s| s.parse().ok())
                .filter(|ip| public(*ip))
            else {
                continue;
            };
            out.entry(ip)
                .and_modify(|prior| {
                    if *prior != code {
                        prior.clear();
                    }
                })
                .or_insert_with(|| code.clone());
        }
    }
    out.retain(|_, code| !code.is_empty());
    (!out.is_empty()).then_some(out)
}

impl Directory {
    pub fn refresh(&mut self) {
        if self.next_fetch.is_some_and(|at| at > Instant::now()) {
            return;
        }
        self.by_ip = fetch().as_ref().and_then(parse).unwrap_or_default();
        self.next_fetch = Some(
            Instant::now() + Duration::from_secs(if self.by_ip.is_empty() { 60 } else { 3600 }),
        );
    }

    pub fn enrich(&self, m: &mut Match, hint: Option<&str>, busy: &HashSet<Ipv4Addr>) {
        let pop = self.by_ip.get(&m.ip).map(String::as_str);
        m.region = pop.or(hint).and_then(city).map(str::to_owned);
        let Some(pop) = pop else {
            return;
        };
        if hint.is_some_and(|s| s != pop) {
            return;
        }
        let mut siblings: Vec<_> = self
            .by_ip
            .iter()
            .filter_map(|(&ip, code)| (ip != m.ip && code == pop).then_some(ip))
            .collect();
        siblings.sort_unstable();
        m.sibling = siblings.iter().copied().find(|ip| !busy.contains(ip));
        m.routes.extend(siblings);
    }
}

fn city(pop: &str) -> Option<&'static str> {
    Some(match pop {
        "seo" => "Seoul",
        "tyo" | "tok" => "Tokyo",
        "osa" => "Osaka",
        "hkg" => "Hong Kong",
        "sgp" => "Singapore",
        "syd" => "Sydney",
        "sea" => "Seattle",
        "lax" => "Los Angeles",
        "sjc" => "N. California",
        "ord" => "Chicago",
        "dfw" => "Dallas",
        "atl" => "Atlanta",
        "iad" => "Ashburn",
        "ewr" => "New York",
        "fra" => "Frankfurt",
        "ams" => "Amsterdam",
        "lhr" => "London",
        "par" => "Paris",
        "sto" => "Stockholm",
        "waw" => "Warsaw",
        "vie" => "Vienna",
        "mad" => "Madrid",
        "gru" => "Sao Paulo",
        "scl" => "Santiago",
        "lim" => "Lima",
        "bom" => "Mumbai",
        "maa" => "Chennai",
        "dxb" => "Dubai",
        _ => return None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn sibling_requires_exact_unambiguous_membership_and_idle_address() {
        let cfg = serde_json::json!({"pops":{
            "seo":{"relays":[{"ipv4":"146.66.152.36"},{"ipv4":"146.66.152.37"},{"ipv4":"146.66.152.39"},{"ipv4":"146.66.152.40"},{"ipv4":"10.1.1.1"}]},
            "lax":{"relays":[{"ipv4":"146.66.152.38"},{"ipv4":"146.66.152.39"}]}
        }});
        let dir = Directory {
            by_ip: parse(&cfg).unwrap(),
            next_fetch: None,
        };
        let ip = Ipv4Addr::new(146, 66, 152, 36);
        let backup = Ipv4Addr::new(146, 66, 152, 37);
        let idle = Ipv4Addr::new(146, 66, 152, 40);
        let base = Match {
            game: "Counter-Strike 2".into(),
            process: "cs2.exe".into(),
            executable: None,
            ip,
            port: 27035,
            proto: "UDP".into(),
            valve: true,
            sibling: None,
            region: None,
            routes: vec![ip],
        };
        let mut result = base.clone();
        dir.enrich(&mut result, Some("seo"), &HashSet::from([ip, backup]));
        assert_eq!(result.region.as_deref(), Some("Seoul"));
        assert_eq!(result.sibling, Some(idle));
        assert_eq!(result.routes, vec![ip, backup, idle]);
        let mut unknown = Match {
            ip: Ipv4Addr::new(146, 66, 152, 42),
            ..base.clone()
        };
        dir.enrich(&mut unknown, Some("seo"), &HashSet::new());
        assert_eq!(unknown.sibling, None);
        let mut conflict = base;
        dir.enrich(&mut conflict, Some("lax"), &HashSet::new());
        assert_eq!(conflict.sibling, None);
    }
}
