//! Lightweight GitHub Releases auto-update checker for Exited.

use serde::{Deserialize, Serialize};
use std::time::Duration;

pub const APP_VERSION: &str = env!("CARGO_PKG_VERSION");
pub const LATEST_RELEASE_API: &str = "https://api.github.com/repos/binu3b3/Exited/releases/latest";
pub const RELEASES_URL: &str = "https://github.com/binu3b3/Exited/releases";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UpdateInfo {
    pub available: bool,
    pub current: String,
    pub latest: String,
    pub url: String,
    pub name: String,
}

fn split_version(raw: &str) -> Option<(Vec<u64>, String)> {
    let s = raw.trim();
    let s = s
        .strip_prefix('v')
        .or_else(|| s.strip_prefix('V'))
        .unwrap_or(s);
    let (num_part, pre_part) = match s.split_once('-') {
        Some((n, p)) => (n, p.trim().to_ascii_lowercase()),
        None => (s, String::new()),
    };
    let num_part = num_part.split('+').next().unwrap_or(num_part);
    if num_part.is_empty() {
        return None;
    }
    let mut nums = Vec::new();
    for seg in num_part.split('.') {
        let v: u64 = seg.parse().ok()?;
        nums.push(v);
    }
    Some((nums, pre_part))
}

pub fn is_newer(latest: &str, current: &str) -> bool {
    let Some((mut n_nums, n_pre)) = split_version(latest) else {
        return false;
    };
    let Some((mut c_nums, c_pre)) = split_version(current) else {
        return false;
    };
    let width = n_nums.len().max(c_nums.len());
    n_nums.resize(width, 0);
    c_nums.resize(width, 0);
    if n_nums != c_nums {
        return n_nums > c_nums;
    }
    if !c_pre.is_empty() && n_pre.is_empty() {
        return true;
    }
    if !n_pre.is_empty() && c_pre.is_empty() {
        return false;
    }
    !n_pre.is_empty() && !c_pre.is_empty() && n_pre > c_pre
}

pub fn is_safe_release_url(url: &str) -> bool {
    url.strip_prefix(RELEASES_URL)
        .and_then(|s| s.strip_prefix("/tag/"))
        .is_some_and(|tag| {
            !tag.is_empty()
                && tag
                    .bytes()
                    .all(|c| c.is_ascii_alphanumeric() || b".-_+".contains(&c))
        })
}

#[derive(Deserialize)]
struct GhRelease {
    tag_name: Option<String>,
    html_url: Option<String>,
    name: Option<String>,
    draft: Option<bool>,
}

pub fn check_latest_release(current_version: &str) -> Option<UpdateInfo> {
    let client = reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(5))
        .user_agent(format!("Exited/{current_version}"))
        .build()
        .ok()?;
    let resp = client
        .get(LATEST_RELEASE_API)
        .header("Accept", "application/vnd.github+json")
        .send()
        .ok()?;
    if !resp.status().is_success() {
        return None;
    }
    let data: GhRelease = resp.json().ok()?;
    if data.draft.unwrap_or(false) {
        return None;
    }
    let tag = data.tag_name?.trim().to_string();
    split_version(&tag)?;
    let url = data
        .html_url
        .as_deref()
        .map(str::trim)
        .filter(|u| is_safe_release_url(u))
        .map(str::to_string)
        .unwrap_or_else(|| format!("{RELEASES_URL}/latest"));
    let name = data
        .name
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .unwrap_or(&tag)
        .to_string();

    Some(UpdateInfo {
        available: is_newer(&tag, current_version),
        current: current_version.to_string(),
        latest: tag,
        url,
        name,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn semver_checks() {
        assert!(is_newer("v0.4", "0.3"));
        assert!(is_newer("v0.3.1", "0.3"));
        assert!(is_newer("0.3.0", "0.3.0-alpha"));
        assert!(!is_newer("v0.3", "0.3"));
        assert!(!is_newer("0.3.0", "0.3"));
        assert!(!is_newer("v0.2", "0.3"));
        assert!(is_safe_release_url(
            "https://github.com/binu3b3/Exited/releases/tag/v0.3"
        ));
        assert!(!is_safe_release_url("https://evil.example/releases/v0.3"));
    }
}
