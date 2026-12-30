//! The downloaded .ovpn is data, never an executable configuration.
use super::{Driver, Mode};
use crate::catalog::{is_public_ipv4, Server};
use crate::vault::Login;
use regex::Regex;
use reqwest::{blocking::Client, redirect::Policy};
use std::{io::Read, net::Ipv4Addr, time::Duration};

const LIMIT: usize = 32 * 1024;
const INVALID: &str =
    "The UDP profile does not match the selected server. Refresh the server list.";
const DOWNLOAD: &str = "Could not download the official NordVPN UDP profile.";

pub(super) fn endpoint(server: &Server) -> Result<Ipv4Addr, String> {
    if !Regex::new(r"\A[a-z]{2}[0-9]{1,7}\.nordvpn\.com\z")
        .unwrap()
        .is_match(&server.host)
        || !is_public_ipv4(&server.ip)
    {
        return Err(INVALID.into());
    }
    server.ip.parse().map_err(|_| INVALID.into())
}

pub(super) fn download(
    host: &str,
    ip: Ipv4Addr,
    mode: &Mode,
    driver: Driver,
) -> Result<String, String> {
    let url =
        format!("https://downloads.nordcdn.com/configs/files/ovpn_udp/servers/{host}.udp_2.6.ovpn");
    let response = Client::builder()
        .redirect(Policy::none())
        .timeout(Duration::from_secs(8))
        .build()
        .and_then(|client| client.get(&url).send())
        .map_err(|_| DOWNLOAD)?;
    if response.status() != reqwest::StatusCode::OK || response.url().as_str() != url {
        return Err(DOWNLOAD.into());
    }
    let mut text = String::new();
    response
        .take(LIMIT as u64 + 1)
        .read_to_string(&mut text)
        .map_err(|_| DOWNLOAD)?;
    parse(host, ip, mode, driver, &text)
}

fn parse(
    host: &str,
    ip: Ipv4Addr,
    mode: &Mode,
    driver: Driver,
    raw: &str,
) -> Result<String, String> {
    if raw.len() > LIMIT || !raw.is_ascii() || raw.contains('\0') {
        return Err(INVALID.into());
    }
    let text = raw.replace("\r\n", "\n");
    for required in [
        "proto udp",
        "remote-cert-tls server",
        &format!("verify-x509-name CN={host}"),
    ] {
        if !text.lines().any(|line| line == required) {
            return Err(INVALID.into());
        }
    }
    let mut remotes = String::new();
    let mut count = 0;
    let prefix = format!("remote {ip} ");
    for port in text.lines().filter_map(|line| line.strip_prefix(&prefix)) {
        let port = port.trim_end_matches(' ');
        count += 1;
        if count > 12 || port.len() > 5 || !port.bytes().all(|b| b.is_ascii_digit()) {
            return Err(INVALID.into());
        }
        let port = port.parse::<std::num::NonZeroU16>().map_err(|_| INVALID)?;
        remotes.push_str(&format!("remote {ip} {port}\n"));
    }
    if count == 0 {
        return Err(INVALID.into());
    }
    let ca = Regex::new(r"<ca>\s*(-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+\n-----END CERTIFICATE-----)\s*</ca>")
        .unwrap().captures(&text).ok_or(INVALID)?;
    let key = Regex::new(r"<tls-crypt>\s*(?:#[^\n]*\n)*(-----BEGIN OpenVPN Static key V1-----\n(?:[0-9a-fA-F]{32}\n){16}-----END OpenVPN Static key V1-----)\s*</tls-crypt>")
        .unwrap().captures(&text).ok_or(INVALID)?;

    // Driver directives: DCO uses kernel offload (no disable-dco); Wintun/TAP explicitly disable DCO.
    let driver_opts = match driver {
        Driver::Dco => "",
        Driver::Wintun => "disable-dco\nwindows-driver wintun\n",
        Driver::Tap => "disable-dco\nwindows-driver tap-windows6\n",
    };

    // Routing directives:
    // - Full: redirect default IPv4 gateway cleanly.
    // - Split: ignore pushed global routes/DNS (note trailing space on "route " so
    //   "route-gateway" is preserved!), and install only explicit /32 host routes.
    // - Shadow: zero OS routes or DNS changes; probes bind directly to Tunnel #2's local IP.
    let routing = match mode {
        Mode::Full => "pull-filter ignore \"redirect-gateway\"\nredirect-gateway def1".to_string(),
        Mode::Split(ips) => {
            let mut lines = vec![
                "pull-filter ignore \"redirect-\"".to_string(),
                "pull-filter ignore \"route \"".to_string(),
                "pull-filter ignore \"route-ipv6\"".to_string(),
                "pull-filter ignore \"dhcp-option\"".to_string(),
                "pull-filter ignore \"dns\"".to_string(),
                "pull-filter ignore \"block-outside-dns\"".to_string(),
                "pull-filter ignore \"register-dns\"".to_string(),
                "pull-filter ignore \"ifconfig-ipv6\"".to_string(),
            ];
            for target in ips {
                if *target != ip && is_public_ipv4(&target.to_string()) {
                    lines.push(format!("route {target} 255.255.255.255 vpn_gateway"));
                }
            }
            lines.join("\n")
        }
        Mode::Shadow(_) => r#"route-nopull
route-noexec
pull-filter ignore "redirect-"
pull-filter ignore "route "
pull-filter ignore "route-ipv6"
pull-filter ignore "dhcp-option"
pull-filter ignore "dns"
pull-filter ignore "block-outside-dns"
pull-filter ignore "register-dns"
pull-filter ignore "ifconfig-ipv6""#
            .to_string(),
    };

    Ok(format!(
        "client
dev tun
{driver_opts}proto udp4
{remotes}nobind
ping-timer-rem
explicit-exit-notify 2
remote-cert-tls server
verify-x509-name {host} name
tls-version-min 1.2
reneg-sec 0
script-security 1
ping 10
ping-restart 60
auth-retry none
verb 3
{routing}
<ca>
{}
</ca>
<tls-crypt>
{}
</tls-crypt>
",
        &ca[1], &key[1]
    ))
}

pub(super) fn payload(config: String, login: &Login) -> Result<Vec<u8>, String> {
    // Login's fields are public: enforce the vault's line/inline-tag constraints
    // even if a caller didn't use Login::new. Never log the resulting buffer.
    let login = Login::new(&login.username, &login.password)
        .map_err(|_| "AUTH_FAILED: Invalid NordVPN service credentials.")?;
    let mut data = config.into_bytes();
    data.extend_from_slice(b"<auth-user-pass>\n");
    data.extend_from_slice(login.username.as_bytes());
    data.push(b'\n');
    data.extend_from_slice(login.password.as_bytes());
    data.extend_from_slice(b"\n</auth-user-pass>\n");
    // The anonymous pipe must fit the complete inline configuration even if
    // the child stops consuming input during startup.
    if data.len() > 4096 {
        return Err("Unsupported OpenVPN profile size.".into());
    }
    Ok(data)
}

#[cfg(test)]
mod tests {
    use super::*;
    const HOST: &str = "jp123.nordvpn.com";
    const IP: Ipv4Addr = Ipv4Addr::new(1, 2, 3, 4);
    const TARGET: Ipv4Addr = Ipv4Addr::new(15, 181, 181, 182);

    fn sample() -> String {
        format!(
            "proto udp\nremote {IP} 53\nremote 8.8.8.8 443\nverify-x509-name CN={HOST}\nremote-cert-tls server\n\
            plugin bad.dll\nup evil\nredirect-gateway def1\ncomp-lzo\nauth-user-pass file\n\
            <ca>\n-----BEGIN CERTIFICATE-----\nQUJD\n-----END CERTIFICATE-----\n</ca>\n\
            <tls-crypt>\n# key\n-----BEGIN OpenVPN Static key V1-----\n{}-----END OpenVPN Static key V1-----\n</tls-crypt>\n",
            "abcdef0123456789abcdef0123456789\n".repeat(16)
        )
    }

    #[test]
    fn download_requires_a_nord_server_and_public_address() {
        let mut server = Server {
            host: HOST.into(),
            ip: IP.to_string(),
            city: "Tokyo".into(),
            load: 5,
        };
        assert_eq!(endpoint(&server).unwrap(), IP);
        for host in [
            "jp1.nordvpn.com/../file",
            "jp1.nordvpn.com\nup evil",
            "jp12345678.nordvpn.com",
            "jp123.example.com",
        ] {
            server.host = host.into();
            assert!(endpoint(&server).is_err());
        }
        server.host = HOST.into();
        for ip in ["10.0.0.1", "127.0.0.1", "224.0.0.1", "1.2.3.4\nup evil"] {
            server.ip = ip.into();
            assert!(endpoint(&server).is_err());
        }
    }

    #[test]
    fn restricted_profiles_pin_identity_and_never_accept_global_routes_or_dns() {
        let shadow = parse(
            HOST,
            IP,
            &Mode::Shadow(888),
            Driver::Wintun,
            &sample().replace('\n', "\r\n"),
        )
        .unwrap();
        for line in [
            "windows-driver wintun",
            "remote 1.2.3.4 53",
            "verify-x509-name jp123.nordvpn.com name",
            "<tls-crypt>",
            "route-noexec",
            "route-nopull",
            "pull-filter ignore \"route \"",
            "pull-filter ignore \"dns\"",
        ] {
            assert!(shadow.lines().any(|l| l == line), "{line}");
        }
        for line in shadow.lines() {
            assert!(
                ![
                    "redirect-",
                    "route ",
                    "dhcp-",
                    "dns ",
                    "plugin ",
                    "up ",
                    "comp-lzo",
                    "auth-user-pass",
                    "remote 8."
                ]
                .iter()
                .any(|s| line.starts_with(s)),
                "{line}"
            );
        }

        let split = parse(HOST, IP, &Mode::Split(vec![TARGET]), Driver::Dco, &sample()).unwrap();
        assert!(!split.contains("disable-dco"));
        assert!(split.contains("pull-filter ignore \"route \"\n"));
        assert!(split.contains("route 15.181.181.182 255.255.255.255 vpn_gateway\n"));
        assert!(!split.contains("\nredirect-gateway def1\n"));

        let full = parse(HOST, IP, &Mode::Full, Driver::Dco, &sample()).unwrap();
        assert!(full.contains("\nredirect-gateway def1\n"));
        assert!(!full.contains("disable-dco"));
        assert!(!full.contains("route-nopull"));
    }

    #[test]
    fn rejects_mismatches_injection_bad_keys_and_ports() {
        for text in [
            sample().replace(HOST, "jp124.nordvpn.com"),
            sample().replace("1.2.3.4", "1.2.3.5"),
            sample().replace(" 53", " 0"),
            sample().replace(" 53", " 65536"),
            sample().replace("QUJD", "QUJD\n</ca>\nup evil"),
            sample().replace("abcdef", "Zbcdef"),
            sample().replace("proto udp", "proto tcp"),
            "x".repeat(LIMIT + 1),
        ] {
            assert!(parse(HOST, IP, &Mode::Full, Driver::Dco, &text).is_err());
        }
        let login = Login {
            username: "user".into(),
            password: "</auth-user-pass>\nup evil".into(),
        };
        assert!(payload(String::new(), &login)
            .unwrap_err()
            .starts_with("AUTH_FAILED:"));
    }
}
