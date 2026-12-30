use super::*;
use std::collections::HashMap;

impl Worker<'_> {
    pub(super) fn compare(
        &self,
        plan: &Plan,
        mut force: bool,
    ) -> Result<(Vec<Server>, Option<f64>), String> {
        loop {
            self.checkpoint()?;
            change(self.app, |m| {
                m.screen = Screen::Scanning;
                m.view.scan = plan.scan(false);
            });
            let servers = self.candidates(&plan.city, force)?;
            let mut rows =
                vec![json!({"id":"direct","city":"Local ISP","label":"Direct","status":"testing"})];
            let mut entrances = Vec::new();
            {
                let state = self.app.state::<Controller>();
                let scanner = state.scanner.lock().unwrap();
                for s in &servers {
                    let entrance = scanner.entrance_ms(s);
                    entrances.push(entrance);
                    rows.push(json!({"id":s.host,"label":s.label(),"city":s.city,"status":"waiting","entrance_ms":entrance}));
                }
            }
            change(self.app, |m| {
                m.view.scan["routes"] = json!(rows);
                m.view.scan["fleet_rtts"] = json!(entrances);
            });
            let original = network::local(plan.target.ip).ok_or("No route to destination.")?;
            let mut results = HashMap::new();
            for i in 0..rows.len() {
                self.checkpoint()?;
                if network::local(plan.target.ip) != Some(original) {
                    return Err("Network changed during comparison. Please try again.".into());
                }
                let id = rows[i]["id"].as_str().unwrap().to_string();
                change(self.app, |m| {
                    m.view.scan["progress"] = json!(0.16 + 0.84 * i as f64 / rows.len() as f64);
                    m.view.scan["message"] = json!(format!(
                        "{} / {} · {}",
                        i + 1,
                        rows.len(),
                        crate::catalog::server_label(&id)
                    ));
                    m.view.scan["routes"][i]["status"] =
                        json!(if i == 0 { "testing" } else { "connecting" });
                });
                let probe = |seq, rtt: Option<f64>| {
                    if seq == 0 && i != 0 {
                        change(self.app, |m| {
                            m.view.scan["routes"][i]["status"] = json!("testing")
                        });
                    }
                    self.event(json!({"type":"probe","route_id":id,"seq":seq,"rtt":rtt}));
                };
                let stats = if i == 0 {
                    plan.target.measure(6, self.cancel, None, probe)
                } else {
                    self.trial(&servers[i - 1], plan.target, 6, probe)
                };
                match stats {
                    Ok(stats) => {
                        rows[i]["status"] = json!(if stats.samples.is_empty() {
                            "failed"
                        } else {
                            "done"
                        });
                        rows[i]["median_ms"] = json!(stats.median());
                        rows[i]["loss_pct"] = json!(stats.loss());
                        results.insert(id, stats);
                    }
                    Err(e) if e.starts_with("AUTH_FAILED:") => return Err(e),
                    Err(e) => {
                        rows[i]["status"] = json!("failed");
                        rows[i]["error"] = json!(e);
                    }
                }
                change(self.app, |m| m.view.scan["routes"][i] = rows[i].clone());
            }
            self.checkpoint()?;
            let winner = probes::pick_best_route(&results)
                .ok_or("No reliable route. Check the probe address and try again.")?;
            let direct = results.get("direct").and_then(Stats::median);
            let best = results[&winner].median().unwrap();
            let saved = direct.map(|d| (d - best).max(0.)).unwrap_or(0.);
            let percent = direct.filter(|d| *d > 0.).map(|d| saved / d * 100.);
            change(self.app, |m| {
                m.screen = Screen::Ready;
                let scan = &mut m.view.scan;
                scan["phase"] = json!("complete");
                scan["progress"] = json!(1.0);
                scan["winner"] = json!(winner);
                scan["direct_ms"] = json!(direct);
                scan["best_ms"] = json!(best);
                scan["saved_ms"] = json!(saved);
                scan["saved_pct"] = json!(percent);
            });
            let req = self.rx.recv().map_err(|_| "Session ended.")?;
            self.checkpoint()?;
            match req {
                Request::Rescan => force = true,
                Request::Connect(host) => {
                    let chosen = host.as_deref().unwrap_or(&winner);
                    if results.get(chosen).and_then(reliable).is_none() {
                        return Err("Route was not verified.".into());
                    }
                    if chosen == "direct" {
                        return Ok((vec![], direct));
                    }
                    let mut ranked: Vec<_> = servers
                        .into_iter()
                        .filter(|s| results.get(&s.host).and_then(reliable).is_some())
                        .collect();
                    ranked.sort_by_key(|s| s.host != chosen);
                    return Ok((ranked, direct));
                }
                _ => return Err("Unexpected session command.".into()),
            }
        }
    }
}

#[test]
fn losing_or_unresponsive_nodes_are_never_offered_as_winner() {
    let mut results = HashMap::from([(
        "lossy".into(),
        Stats {
            sent: 6,
            samples: vec![1.; 5],
        },
    )]);
    assert_eq!(probes::pick_best_route(&results), None);
    for key in ["direct", "vpn"] {
        results.insert(
            key.into(),
            Stats {
                sent: 6,
                samples: vec![30.; 6],
            },
        );
    }
    assert_eq!(probes::pick_best_route(&results).as_deref(), Some("direct"));
}
