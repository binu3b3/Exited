use crate::{
    network,
    probes::{round1, Stats},
};
use serde::Serialize;
use serde_json::{json, Value};
use std::{collections::VecDeque, net::Ipv4Addr, time::Instant};

#[derive(Serialize)]
struct Sample {
    ping: Option<f64>,
    jitter: Option<f64>,
    lost: bool,
    rx: Option<f64>,
    tx: Option<f64>,
}

pub struct Monitor {
    start: Instant,
    index: Option<u32>,
    previous: Option<(Instant, u64, u64)>,
    bytes: u64,
    sent: u64,
    received: u64,
    history: VecDeque<Sample>,
}
impl Monitor {
    pub fn new(local: Option<Ipv4Addr>) -> Self {
        Self {
            start: Instant::now(),
            index: local.and_then(network::interface),
            previous: None,
            bytes: 0,
            sent: 0,
            received: 0,
            history: VecDeque::with_capacity(60),
        }
    }
    fn bandwidth(&mut self) -> Option<(f64, f64)> {
        let (rx, tx) = network::counters(self.index?)?;
        let now = Instant::now();
        let (t, r, s) = self.previous.replace((now, rx, tx))?;
        let sec = now.duration_since(t).as_secs_f64();
        if sec <= 0.0 {
            return None;
        }
        let (down, up) = (rx.checked_sub(r)?, tx.checked_sub(s)?);
        self.bytes += down + up;
        Some((
            round1(down as f64 * 0.008 / sec),
            round1(up as f64 * 0.008 / sec),
        ))
    }
    pub fn sample(&mut self, ping: Option<f64>, games: &[Value], routed: bool) -> Value {
        self.sent += 1;
        self.received += u64::from(ping.is_some());
        let ping = ping.map(round1);
        let jitter = ping
            .zip(self.history.iter().rev().find_map(|p| p.ping))
            .map(|(a, b)| round1((a - b).abs()));
        let bw = self.bandwidth();
        let rx = bw.map(|s| s.0);
        let tx = bw.map(|s| s.1);
        if self.history.len() == 60 {
            self.history.pop_front();
        }
        self.history.push_back(Sample {
            ping,
            jitter,
            lost: ping.is_none(),
            rx,
            tx,
        });
        let stats = Stats {
            sent: self.history.len(),
            samples: self.history.iter().filter_map(|p| p.ping).collect(),
        };
        let avg = (!stats.samples.is_empty())
            .then(|| round1(stats.samples.iter().sum::<f64>() / stats.samples.len() as f64));
        json!({"uptime_sec":self.start.elapsed().as_secs(),"current_ms":ping,"avg_ms":avg,
            "min_ms":stats.samples.iter().copied().reduce(f64::min),"max_ms":stats.samples.iter().copied().reduce(f64::max),
            "p95_ms":stats.p95(),"jitter_ms":stats.jitter().map(round1),"loss_pct":round1(stats.loss()),
            "sent":self.sent,"received":self.received,"history":self.history,"rx_kbps":rx,"tx_kbps":tx,
            "total_mb":bw.map(|_|self.bytes as f64/1048576.0),"routed":routed,"games":games})
    }
}

#[test]
fn loss_is_not_zero_latency_and_history_is_bounded() {
    let mut monitor = Monitor::new(None);
    monitor.sample(None, &[], true);
    monitor.sample(Some(10.), &[], true);
    let snapshot = monitor.sample(Some(14.), &[], true);
    assert_eq!(snapshot["avg_ms"], 12.0);
    assert_eq!(snapshot["jitter_ms"], 4.0);
    assert_eq!(snapshot["loss_pct"], 33.3);
    for _ in 0..60 {
        monitor.sample(Some(25.), &[], true);
    }
    let snapshot = monitor.sample(Some(25.), &[], true);
    assert_eq!(snapshot["history"].as_array().unwrap().len(), 60);
    assert_eq!(snapshot["sent"], 64);
    assert_eq!(snapshot["received"], 63);
    assert_eq!(snapshot["loss_pct"], 0.0);
}
