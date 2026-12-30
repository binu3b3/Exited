//! App-managed persistent credential storage (DPAPI-protected local file on Windows).
//! 100% binary-compatible with Exited v0.2 `%LOCALAPPDATA%\RoutePilot\credentials.dat`.

use base64::Engine as _;
use serde::{Deserialize, Serialize};
use std::fs;
use std::path::{Path, PathBuf};

#[derive(Clone, PartialEq, Eq)]
pub struct Login {
    pub username: String,
    pub password: String,
}

impl std::fmt::Debug for Login {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Login")
            .field("username", &"<redacted>")
            .finish()
    }
}

impl Login {
    pub fn new(username: impl Into<String>, password: impl Into<String>) -> Result<Self, String> {
        let u = username.into();
        let p = password.into();
        for v in [&u, &p] {
            let valid = !v.is_empty()
                && v.len() <= 128
                && v.is_ascii()
                && v.bytes()
                    .all(|b| (0x21..=0x7E).contains(&b) && b != b'<' && b != b'>');
            if !valid {
                return Err(
                    "Enter valid NordVPN manual-setup service credentials (ASCII, no spaces or angle brackets)."
                        .to_string(),
                );
            }
        }
        Ok(Self {
            username: u,
            password: p,
        })
    }
}

#[derive(Serialize, Deserialize)]
struct Envelope {
    v: u32,
    scheme: String,
    data: String,
}

pub fn default_credentials_path() -> PathBuf {
    let base = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            std::env::var_os("USERPROFILE")
                .map(|p| PathBuf::from(p).join(".config"))
                .unwrap_or_else(|| PathBuf::from("."))
        });
    base.join("RoutePilot").join("credentials.dat")
}

#[cfg(windows)]
fn dpapi_protect(raw: &[u8]) -> Result<Vec<u8>, String> {
    use windows_sys::Win32::Foundation::LocalFree;
    use windows_sys::Win32::Security::Cryptography::{CryptProtectData, CRYPT_INTEGER_BLOB};

    let desc: Vec<u16> = "RoutePilot\0".encode_utf16().collect();
    let blob_in = CRYPT_INTEGER_BLOB {
        cbData: raw.len() as u32,
        pbData: raw.as_ptr() as *mut u8,
    };
    let mut blob_out = CRYPT_INTEGER_BLOB {
        cbData: 0,
        pbData: std::ptr::null_mut(),
    };

    let ok = unsafe {
        CryptProtectData(
            &blob_in,
            desc.as_ptr(),
            std::ptr::null(),
            std::ptr::null(),
            std::ptr::null(),
            0,
            &mut blob_out,
        )
    };
    if ok == 0 || blob_out.pbData.is_null() {
        return Err("DPAPI encryption failed.".to_string());
    }
    let out =
        unsafe { std::slice::from_raw_parts(blob_out.pbData, blob_out.cbData as usize).to_vec() };
    unsafe {
        LocalFree(blob_out.pbData as _);
    }
    Ok(out)
}

#[cfg(windows)]
fn dpapi_unprotect(enc: &[u8]) -> Result<Vec<u8>, String> {
    use windows_sys::Win32::Foundation::LocalFree;
    use windows_sys::Win32::Security::Cryptography::{CryptUnprotectData, CRYPT_INTEGER_BLOB};

    let blob_in = CRYPT_INTEGER_BLOB {
        cbData: enc.len() as u32,
        pbData: enc.as_ptr() as *mut u8,
    };
    let mut blob_out = CRYPT_INTEGER_BLOB {
        cbData: 0,
        pbData: std::ptr::null_mut(),
    };

    let ok = unsafe {
        CryptUnprotectData(
            &blob_in,
            std::ptr::null_mut(),
            std::ptr::null(),
            std::ptr::null(),
            std::ptr::null(),
            0,
            &mut blob_out,
        )
    };
    if ok == 0 || blob_out.pbData.is_null() {
        return Err("Could not decrypt stored credentials.".to_string());
    }
    let out =
        unsafe { std::slice::from_raw_parts(blob_out.pbData, blob_out.cbData as usize).to_vec() };
    unsafe {
        LocalFree(blob_out.pbData as _);
    }
    Ok(out)
}

#[derive(Debug, PartialEq, Eq)]
pub enum VaultError {
    Corrupt(String),
    Io(String),
}

pub fn read(path: Option<&Path>) -> Result<Option<Login>, VaultError> {
    let target = path
        .map(PathBuf::from)
        .unwrap_or_else(default_credentials_path);
    let raw = match fs::read(&target) {
        Ok(raw) => raw,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(VaultError::Io(e.to_string())),
    };
    let env: Envelope = serde_json::from_slice(&raw)
        .map_err(|_| VaultError::Corrupt("Corrupt credentials".into()))?;
    if env.v != 2 || env.scheme != "dpapi" {
        return Err(VaultError::Corrupt("Unsupported credential format".into()));
    }
    let blob = base64::engine::general_purpose::STANDARD
        .decode(env.data.as_bytes())
        .map_err(|_| VaultError::Corrupt("Invalid base64".into()))?;
    let plain = dpapi_unprotect(&blob).map_err(VaultError::Corrupt)?;

    let pair: Vec<String> = serde_json::from_slice(&plain)
        .map_err(|_| VaultError::Corrupt("Invalid payload".into()))?;
    if pair.len() != 2 {
        return Err(VaultError::Corrupt("Invalid credential pair".into()));
    }
    Login::new(pair[0].clone(), pair[1].clone())
        .map(Some)
        .map_err(VaultError::Corrupt)
}

pub fn save(login: &Login, path: Option<&Path>) -> Result<(), String> {
    let target = path
        .map(PathBuf::from)
        .unwrap_or_else(default_credentials_path);
    if let Some(parent) = target.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let payload =
        serde_json::to_vec(&[&login.username, &login.password]).map_err(|e| e.to_string())?;
    let enc = dpapi_protect(&payload)?;

    let env = Envelope {
        v: 2,
        scheme: "dpapi".to_string(),
        data: base64::engine::general_purpose::STANDARD.encode(&enc),
    };
    let encoded = serde_json::to_vec(&env).map_err(|e| e.to_string())?;
    crate::settings::atomic_write(&target, &encoded).map_err(|e| e.to_string())?;
    match read(Some(&target)) {
        Ok(Some(verified)) if verified == *login => Ok(()),
        _ => Err("Could not verify saved credentials.".to_string()),
    }
}

pub fn delete(path: Option<&Path>) -> Result<(), String> {
    let target = path
        .map(PathBuf::from)
        .unwrap_or_else(default_credentials_path);
    match fs::remove_file(&target) {
        Ok(()) => Ok(()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(e) => Err(e.to_string()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dpapi_roundtrip_and_validation() {
        assert!(Login::new("bad user", "pass1234").is_err());
        assert!(Login::new("user", "bad<pass>").is_err());
        let login = Login::new("qQ8x2LkP9vB3", "s3cr3tPass!").unwrap();
        let dir = std::env::temp_dir().join(format!("exited_vault_test_{}", std::process::id()));
        let file = dir.join("credentials.dat");
        save(&login, Some(&file)).unwrap();
        let loaded = read(Some(&file)).unwrap();
        assert_eq!(loaded, Some(login));
        delete(Some(&file)).unwrap();
        assert_eq!(read(Some(&file)).unwrap(), None);
        let _ = fs::remove_dir_all(&dir);
    }
}
