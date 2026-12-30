//! One owned OpenVPN process per tunnel. Only this process's stdin sees the
//! credentials. Its reverse management connection carries state and shutdown.
mod profile;
mod win;

use crate::{
    catalog::{is_public_ipv4, Server},
    vault::Login,
};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{Ipv4Addr, TcpListener, TcpStream};
use std::os::windows::{io::OwnedHandle, process::CommandExt};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Arc, Mutex, OnceLock,
};
use std::time::{Duration, Instant};
use windows_sys::Win32::{System::Threading::CREATE_NO_WINDOW, UI::Shell::IsUserAnAdmin};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Driver {
    Dco,
    Wintun,
    Tap,
}

impl Driver {
    pub fn label(self) -> &'static str {
        match self {
            Driver::Dco => "DCO",
            Driver::Wintun => "Wintun",
            Driver::Tap => "TAP",
        }
    }
}

pub enum Mode {
    Full,
    Split(Vec<Ipv4Addr>),
    /// Zero routes; only the caller's foreground Tunnel::pid() may coexist.
    Shadow(u32),
}

pub fn elevated() -> bool {
    unsafe { IsUserAnAdmin() != 0 }
}

pub fn executable() -> Option<PathBuf> {
    let bundled = std::env::current_exe()
        .ok()?
        .parent()?
        .join("openvpn/openvpn.exe");
    if bundled.is_file() {
        return Some(bundled);
    }
    #[cfg(debug_assertions)]
    {
        let vendor = Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()?
            .join("vendor/openvpn/openvpn.exe");
        if vendor.is_file() {
            return Some(vendor);
        }
    }
    None
}

fn checkpoint(cancel: &AtomicBool) -> Result<(), String> {
    if cancel.load(Ordering::Acquire) {
        Err("cancelled".into())
    } else {
        Ok(())
    }
}

fn command(exe: &Path) -> Command {
    let mut cmd = Command::new(exe);
    cmd.current_dir(exe.parent().unwrap())
        .creation_flags(CREATE_NO_WINDOW)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    cmd
}

#[derive(Clone, Copy)]
struct DriverSupport {
    dco: bool,
    wintun: bool,
    tap: bool,
}

fn detect_drivers(exe: &Path) -> DriverSupport {
    static CACHE: OnceLock<DriverSupport> = OnceLock::new();
    *CACHE.get_or_init(|| {
        let wintun = exe.with_file_name("wintun.dll").is_file();
        let output = command(exe)
            .arg("--show-adapters")
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .output();
        let text = match output {
            Ok(out) => {
                let mut combined = out.stdout;
                combined.extend_from_slice(&out.stderr);
                String::from_utf8_lossy(&combined).to_ascii_lowercase()
            }
            Err(_) => String::new(),
        };
        DriverSupport {
            dco: text.contains("ovpn-dco"),
            wintun,
            tap: text.contains("tap-windows6"),
        }
    })
}

fn driver_plan(exe: &Path, mode: &Mode) -> Vec<Driver> {
    if matches!(mode, Mode::Shadow(_)) {
        return vec![Driver::Wintun];
    }
    let sup = detect_drivers(exe);
    let mut plan = Vec::with_capacity(3);
    // Prefer kernel-mode DCO when installed (avoids Wintun/Tailscale adapter contention
    // and reduces CPU overhead); fall back cleanly to Wintun and TAP-Windows6.
    if sup.dco {
        plan.push(Driver::Dco);
    }
    if sup.wintun {
        plan.push(Driver::Wintun);
    }
    if sup.tap {
        plan.push(Driver::Tap);
    }
    if plan.is_empty() {
        plan.push(Driver::Wintun);
    }
    plan
}

struct OpenVpn {
    child: Child,
    _job: OwnedHandle,
    channel: Option<TcpStream>,
    log_tail: Arc<Mutex<Vec<String>>>,
}

impl OpenVpn {
    fn spawn(cmd: &mut Command, log_tail: Arc<Mutex<Vec<String>>>) -> Result<Self, String> {
        let mut child = cmd.spawn().map_err(|_| "Cannot launch bundled OpenVPN.")?;
        let job = win::kill_on_close(&child).map_err(|_| {
            let _ = child.kill();
            win::exited(&child, 5000);
            "Cannot supervise the OpenVPN process."
        })?;
        Ok(Self {
            child,
            _job: job,
            channel: None,
            log_tail,
        })
    }

    fn diagnostic(&self) -> Option<String> {
        let lines = self.log_tail.lock().ok()?;
        lines
            .iter()
            .rev()
            .find(|l| {
                let low = l.to_ascii_lowercase();
                low.contains("error")
                    || low.contains("failed")
                    || low.contains("fatal")
                    || low.contains("cannot")
                    || low.contains("tls")
                    || low.contains("wintun")
                    || low.contains("dco")
                    || low.contains("exiting")
            })
            .cloned()
    }

    fn accept(
        &mut self,
        listener: TcpListener,
        port: u16,
        cancel: &AtomicBool,
    ) -> Result<(), String> {
        let deadline = Instant::now() + Duration::from_secs(7);
        while Instant::now() < deadline && !win::exited(&self.child, 0) {
            checkpoint(cancel)?;
            match listener.accept() {
                Ok((stream, peer)) => {
                    if !peer.ip().is_loopback()
                        || !win::owns_peer(self.child.id(), peer.port(), port)?
                    {
                        continue;
                    }
                    let timeout = Some(Duration::from_millis(200));
                    stream
                        .set_nonblocking(false)
                        .and_then(|_| stream.set_read_timeout(timeout))
                        .and_then(|_| stream.set_write_timeout(timeout))
                        .map_err(|_| CHANNEL)?;
                    self.channel = Some(stream);
                    return Ok(());
                }
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                    std::thread::sleep(Duration::from_millis(40))
                }
                Err(_) => return Err(CHANNEL.into()),
            }
        }
        Err("OpenVPN failed to start. Check the bundled runtime and UDP profile.".into())
    }
}

impl Drop for OpenVpn {
    fn drop(&mut self) {
        if win::exited(&self.child, 0) {
            return;
        }
        if let Some(stream) = &mut self.channel {
            if stream.write_all(b"signal SIGTERM\n").is_err() {
                // --management-client treats loss of its peer as shutdown.
                self.channel.take();
            }
            if win::exited(&self.child, 8000) {
                return;
            }
        }
        // No channel means a version probe or a child still in management-hold.
        // Never target a process by name, even if a graceful shutdown timed out.
        let _ = self.child.kill();
        win::exited(&self.child, 5000);
    }
}

fn supported_version(stdout: &[u8]) -> bool {
    let pattern = regex::bytes::Regex::new(r"\bOpenVPN ([0-9]+)\.([0-9]+)\.([0-9]+)\b").unwrap();
    let Some(parts) = pattern.captures(stdout) else {
        return false;
    };
    let number = |i: usize| std::str::from_utf8(&parts[i]).ok()?.parse::<u32>().ok();
    matches!((number(1), number(2), number(3)), (Some(a), Some(b), Some(c)) if (a,b,c) >= (2,6,14))
}

fn ready(allowed: Option<u32>, cancel: &AtomicBool) -> Result<PathBuf, String> {
    let exe = executable()
        .filter(|path| path.with_file_name("wintun.dll").is_file())
        .ok_or("Bundled OpenVPN or Wintun is missing. Extract the complete release ZIP.")?;
    if !elevated() {
        return Err("Run Exited as administrator to use the VPN.".into());
    }
    win::check_processes(allowed)?;
    // Different builds report the version on stdout or stderr. Merge the two
    // streams and drain concurrently so a verbose report can't fill the pipe.
    const VERSION_ERROR: &str = "Cannot read the OpenVPN version.";
    let (reader, writer) = io::pipe().map_err(|_| VERSION_ERROR)?;
    let mut probe = OpenVpn::spawn(
        command(&exe)
            .arg("--version")
            .stdout(writer.try_clone().map_err(|_| VERSION_ERROR)?)
            .stderr(writer),
        Arc::new(Mutex::new(Vec::new())),
    )?;
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let mut output = Vec::new();
        if reader.take(64 * 1024).read_to_end(&mut output).is_ok() {
            let _ = tx.send(output);
        }
    });
    let deadline = Instant::now() + Duration::from_secs(4);
    while !win::exited(&probe.child, 50) {
        checkpoint(cancel)?;
        if Instant::now() >= deadline {
            return Err("OpenVPN version check timed out.".into());
        }
    }
    let status = probe.child.wait().ok().and_then(|s| s.code());
    let output = rx
        .recv_timeout(deadline.saturating_duration_since(Instant::now()))
        .map_err(|_| VERSION_ERROR)?;
    if !matches!(status, Some(0 | 1)) || !supported_version(&output) {
        return Err("OpenVPN Community 2.6.14 or newer is required.".into());
    }
    Ok(exe)
}

const CHANNEL: &str = "OpenVPN management channel failed.";
const CONNECTION: &str =
    "OpenVPN connection failed or timed out. Check the adapter and UDP connectivity.";
const AUTH: &str = "AUTH_FAILED: NordVPN rejected authentication. Check manual-setup credentials, concurrent sessions or rate limits before retrying.";

enum Handshake {
    Banner,
    Hold,
    Connecting,
}

// read_until appends to the same buffer across timeouts and emits the last
// unterminated line at EOF (including auth-failure on an abrupt disconnect).
fn connected(
    mut input: impl BufRead,
    mut output: impl Write,
    cancel: &AtomicBool,
) -> Result<Ipv4Addr, String> {
    let mut phase = Handshake::Banner;
    let mut last_state = String::new();
    let mut line = Vec::new();
    let deadline = Instant::now() + Duration::from_secs(28);
    while Instant::now() < deadline {
        checkpoint(cancel)?;
        let remaining = 16 * 1024 - line.len();
        if remaining == 0 {
            return Err(CHANNEL.into());
        }
        match input
            .by_ref()
            .take(remaining as u64)
            .read_until(b'\n', &mut line)
        {
            Err(e)
                if matches!(
                    e.kind(),
                    io::ErrorKind::TimedOut | io::ErrorKind::WouldBlock
                ) =>
            {
                continue
            }
            Err(_) | Ok(0) if line.is_empty() => break,
            _ => {}
        }
        let message = String::from_utf8_lossy(&line);
        let lower = message.to_ascii_lowercase();
        if ["auth-failure", "auth_failed", "verification failed"]
            .iter()
            .any(|s| lower.contains(s))
        {
            return Err(AUTH.into());
        }
        match phase {
            Handshake::Banner if message.starts_with(">INFO:OpenVPN Management Interface") => {
                phase = Handshake::Hold
            }
            Handshake::Hold if message.starts_with(">HOLD:") => {
                checkpoint(cancel)?;
                output
                    .write_all(b"state on\nhold release\n")
                    .map_err(|_| CHANNEL)?;
                phase = Handshake::Connecting;
            }
            Handshake::Connecting if message.starts_with(">STATE:") => {
                let mut parts = message.trim_end().split(',').skip(1);
                let state = parts.next().unwrap_or("");
                let desc = parts.next().unwrap_or("");
                if !state.is_empty() {
                    last_state = state.to_string();
                }
                if state == "CONNECTED" && desc == "SUCCESS" {
                    return parts
                        .next()
                        .and_then(|s| s.parse::<Ipv4Addr>().ok())
                        .filter(|ip| {
                            !ip.is_unspecified()
                                && !ip.is_multicast()
                                && !ip.is_loopback()
                                && !ip.is_broadcast()
                        })
                        .ok_or_else(|| "Invalid OpenVPN tunnel IPv4 address.".into());
                }
                if state == "EXITING" {
                    if desc.to_ascii_lowercase().contains("auth") {
                        return Err(AUTH.into());
                    }
                    break;
                }
            }
            _ => {}
        }
        line.clear();
    }
    if last_state.is_empty() {
        Err(CONNECTION.into())
    } else {
        Err(format!(
            "OpenVPN connection failed or timed out (last state: {last_state})."
        ))
    }
}

static LAST_DISCONNECT: Mutex<Option<Instant>> = Mutex::new(None);

fn pace_auth(cancel: &AtomicBool) -> Result<(), String> {
    let wait_for = LAST_DISCONNECT
        .lock()
        .ok()
        .and_then(|g| *g)
        .and_then(|t| Duration::from_millis(2000).checked_sub(t.elapsed()));
    if let Some(rem) = wait_for {
        let deadline = Instant::now() + rem;
        while Instant::now() < deadline {
            checkpoint(cancel)?;
            std::thread::sleep(Duration::from_millis(50));
        }
    }
    Ok(())
}

fn record_disconnect() {
    if let Ok(mut g) = LAST_DISCONNECT.lock() {
        *g = Some(Instant::now());
    }
}

pub struct Tunnel {
    // Rust drops fields in declaration order. Undo our /32s before adapter closes.
    routes: Option<win::Routes>,
    process: OpenVpn,
    local: Ipv4Addr,
    remote: Ipv4Addr,
    driver: Driver,
}

impl Drop for Tunnel {
    fn drop(&mut self) {
        record_disconnect();
    }
}

impl Tunnel {
    pub fn connect(
        server: &Server,
        login: &Login,
        mode: Mode,
        cancel: &AtomicBool,
    ) -> Result<Self, String> {
        checkpoint(cancel)?;
        let remote = profile::endpoint(server)?;
        // Serialize check + spawn within this app, including the version probe.
        static START: Mutex<()> = Mutex::new(());
        let _guard = START
            .try_lock()
            .map_err(|_| "Another VPN connection is starting.")?;
        let allowed = match mode {
            Mode::Shadow(pid) => Some(pid),
            _ => None,
        };
        let exe = ready(allowed, cancel)?;
        let plan = driver_plan(&exe, &mode);
        let mut last_err = CONNECTION.to_string();

        for driver in plan.iter().copied() {
            checkpoint(cancel)?;
            pace_auth(cancel)?;
            match Self::connect_with_driver(
                &exe, server, remote, login, &mode, driver, allowed, cancel,
            ) {
                Ok(tunnel) => return Ok(tunnel),
                Err(e) if e == "cancelled" || e.starts_with("AUTH_FAILED:") => return Err(e),
                Err(e) => {
                    last_err = e;
                    record_disconnect();
                }
            }
        }
        Err(last_err)
    }

    #[allow(clippy::too_many_arguments)]
    fn connect_with_driver(
        exe: &Path,
        server: &Server,
        remote: Ipv4Addr,
        login: &Login,
        mode: &Mode,
        driver: Driver,
        allowed: Option<u32>,
        cancel: &AtomicBool,
    ) -> Result<Self, String> {
        checkpoint(cancel)?;
        let config = profile::download(&server.host, remote, mode, driver)?;
        checkpoint(cancel)?;
        let mut payload = profile::payload(config, login)?;
        let listener = win::listener().map_err(|_| CHANNEL)?;
        let port = listener.local_addr().map_err(|_| CHANNEL)?.port();
        let before = win::interfaces()?;
        win::check_processes(allowed)?;

        let log_tail: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));
        let (log_reader, log_writer) = io::pipe().map_err(|_| CHANNEL)?;
        let mut process = OpenVpn::spawn(
            command(exe)
                .args([
                    "--config",
                    "stdin",
                    "--management",
                    "127.0.0.1",
                    &port.to_string(),
                    "--management-client",
                    "--management-hold",
                    "--remap-usr1",
                    "SIGTERM",
                    "--auth-nocache",
                ])
                .stdin(Stdio::piped())
                .stdout(log_writer.try_clone().map_err(|_| CHANNEL)?)
                .stderr(log_writer),
            log_tail.clone(),
        )?;
        // Drain OpenVPN stdout/stderr asynchronously into a bounded 24-line ring buffer
        // so the pipe never fills up and we capture real adapter/TLS diagnostics on failure.
        std::thread::spawn(move || {
            let reader = BufReader::new(log_reader);
            for line in reader.lines().map_while(Result::ok) {
                let trimmed = line.trim();
                if trimmed.is_empty() {
                    continue;
                }
                if let Ok(mut buf) = log_tail.lock() {
                    if buf.len() >= 24 {
                        buf.remove(0);
                    }
                    buf.push(trimmed.chars().take(220).collect());
                }
            }
        });

        let sent = process.child.stdin.take().unwrap().write_all(&payload);
        payload.fill(0);
        sent.map_err(|_| "Cannot pass the profile to OpenVPN.")?;
        process.accept(listener, port, cancel)?;
        let stream = process.channel.as_ref().unwrap();
        let local = match connected(BufReader::new(stream), stream, cancel) {
            Ok(ip) => ip,
            Err(e) if e == "cancelled" || e.starts_with("AUTH_FAILED:") => return Err(e),
            Err(e) => {
                if let Some(diag) = process.diagnostic() {
                    return Err(format!("{e} [{}: {diag}]", driver.label()));
                }
                return Err(format!("{e} [{}]", driver.label()));
            }
        };
        checkpoint(cancel)?;
        let after = win::interfaces()?;
        let mut matches = after.iter().filter(|(ip, _)| *ip == local);
        let &(_, luid) = matches
            .next()
            .ok_or("OpenVPN address not assigned to an adapter.")?;
        if before.iter().any(|(ip, _)| *ip == local) || matches.next().is_some() {
            return Err("The VPN address conflicts with an existing adapter.".into());
        }
        let routes = matches!(mode, Mode::Split(_)).then(|| {
            let mut r = win::Routes::new(luid);
            // OpenVPN already installed the initial Split /32 routes via `route ... vpn_gateway`;
            // record them as pre-existing so later dynamic `add_route` calls skip duplicates.
            if let Mode::Split(ips) = mode {
                r.mark_preinstalled(ips);
            }
            r
        });
        let mut tunnel = Self {
            routes,
            process,
            local,
            remote,
            driver,
        };
        checkpoint(cancel)?;
        if !tunnel.alive() {
            return Err(CONNECTION.into());
        }
        Ok(tunnel)
    }

    pub fn pid(&self) -> u32 {
        self.process.child.id()
    }
    pub fn local_ip(&self) -> Ipv4Addr {
        self.local
    }
    pub fn driver_name(&self) -> &'static str {
        self.driver.label()
    }
    pub fn alive(&mut self) -> bool {
        matches!(self.process.child.try_wait(), Ok(None))
    }

    pub fn add_route(&mut self, ip: Ipv4Addr) -> Result<(), String> {
        if ip == self.remote || ip == self.local || !is_public_ipv4(&ip.to_string()) {
            return Err("Expected a public IPv4 destination other than the VPN endpoint.".into());
        }
        if !self.alive() {
            return Err("The VPN has exited.".into());
        }
        self.routes
            .as_mut()
            .ok_or("Host routes require split mode.")?
            .add(ip)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    const BANNER: &str = ">INFO:OpenVPN Management Interface Version 4\r\n>HOLD:Waiting\r\n";
    #[test]
    #[ignore = "public HTTPS: NordVPN catalog and profile, no authentication or tunnel"]
    fn public_profile_works_with_bundled_runtime() {
        let exe = executable().unwrap();
        let out = command(&exe)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .arg("--version")
            .output()
            .unwrap();
        assert!(supported_version(&out.stdout) || supported_version(&out.stderr));
        let fleet = crate::catalog::fetch_servers().unwrap();
        let server = fleet
            .iter()
            .find(|s| s.city == "Tokyo" && profile::endpoint(s).is_ok())
            .unwrap();
        let config = profile::download(
            &server.host,
            profile::endpoint(server).unwrap(),
            &Mode::Shadow(1),
            Driver::Wintun,
        )
        .unwrap();
        assert!(config.contains("route-nopull"));
        assert!(profile::payload(config, &Login::new("synthetic", "example").unwrap()).is_ok());
    }
    #[test]
    fn version_minimum_includes_patch_and_windows_suffix() {
        for bad in [
            "OpenVPN 2.6.13",
            "OpenVPN 2.5.99",
            "OpenVPN 2.6",
            "other 9.0.0",
        ] {
            assert!(!supported_version(bad.as_bytes()));
        }
        assert!(supported_version(b"OpenVPN 2.6.14 [git:v2.6.14] Windows"));
        assert!(supported_version(b"OpenVPN 2.7.0-I001 Windows"));
    }
    #[test]
    fn release_only_after_banner_then_require_connected_success() {
        let stream = format!(">HOLD:early\n>STATE:0,CONNECTED,SUCCESS,10.9.8.7\n{BANNER}>HOLD:again\n>STATE:1,AUTH,,,,\n>STATE:2,CONNECTED,SUCCESS,10.2.3.4,1.2.3.4\r\n");
        let mut output = Vec::new();
        let ip = connected(
            BufReader::with_capacity(3, stream.as_bytes()),
            &mut output,
            &AtomicBool::new(false),
        )
        .unwrap();
        assert_eq!(ip, Ipv4Addr::new(10, 2, 3, 4));
        assert_eq!(output, b"state on\nhold release\n");
        for bad in [
            "CONNECTED,ERROR,10.2.3.4",
            "CONNECTED,SUCCESS,0.0.0.0",
            "CONNECTED,SUCCESS,abc",
        ] {
            let stream = format!("{BANNER}>STATE:2,{bad}\n");
            assert!(connected(stream.as_bytes(), io::sink(), &AtomicBool::new(false)).is_err());
        }
    }
    #[test]
    fn exiting_state_fails_fast_and_reports_last_state() {
        let stream = format!("{BANNER}>STATE:1,WAIT,,,,\n>STATE:2,EXITING,init_instance,,,,\n");
        let err = connected(stream.as_bytes(), io::sink(), &AtomicBool::new(false)).unwrap_err();
        assert!(err.contains("EXITING"), "{err}");
    }
    #[test]
    fn auth_failure_without_newline_is_terminal_and_redacted() {
        let input = format!("{BANNER}>STATE:1,EXITING,auth-failure,private-details");
        let err = connected(input.as_bytes(), io::sink(), &AtomicBool::new(false)).unwrap_err();
        assert!(err.starts_with("AUTH_FAILED:"));
        assert!(!err.contains("private-details"));
    }
    #[test]
    fn cancellation_before_hold_never_releases() {
        let mut output = Vec::new();
        let err = connected(BANNER.as_bytes(), &mut output, &AtomicBool::new(true)).unwrap_err();
        assert_eq!(err, "cancelled");
        assert!(output.is_empty());
    }
}
