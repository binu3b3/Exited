#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod catalog;
mod controller;
mod detection;
mod geo;
mod network;
mod probes;
mod scanner;
mod session;
mod settings;
mod telemetry;
mod tunnel;
mod updater;
mod vault;

use controller::{Controller, Request, Screen};
use serde::Deserialize;
use serde_json::{json, Value};
use std::{ffi::OsStr, os::windows::ffi::OsStrExt, ptr::null};
use tauri::{AppHandle, Manager};
use windows_sys::Win32::UI::Shell::ShellExecuteW;

const NORD_MANUAL: &str = "https://my.nordaccount.com/dashboard/nordvpn/manual-configuration/";

#[derive(Deserialize)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
enum Action {
    GetState,
    SaveCredentials { username: String, password: String },
    DeleteCredentials,
    OpenNordManualUrl,
    OpenUpdateUrl,
    Elevate,
    SaveRegion { region: Value },
    DeleteRegion { id: String },
    ResetRegions,
    ListApplications,
    BrowseApplication,
    StartAutoMode,
    SetAutoTargetApp { process: Option<String> },
    FastConnect { id: String },
    StartScan { id: String, force: bool },
    Connect { host: Option<String> },
    Dashboard { open: bool },
    Stop,
    SwitchServer { host: String },
    DismissBetterRoute,
}

fn shell(verb: &str, target: &OsStr) -> Result<(), String> {
    let verb: Vec<_> = verb.encode_utf16().chain([0]).collect();
    let target: Vec<_> = target.encode_wide().chain([0]).collect();
    let status = unsafe {
        ShellExecuteW(
            std::ptr::null_mut(),
            verb.as_ptr(),
            target.as_ptr(),
            null(),
            null(),
            1,
        )
    };
    if status as isize <= 32 {
        return Err("Windows could not open the requested item.".into());
    }
    Ok(())
}

fn handle(app: &AppHandle, action: Action) -> Result<Value, String> {
    use Action::*;
    let ok = json!({"ok":true});
    match action {
        ListApplications => return Ok(Value::Array(detection::applications())),
        BrowseApplication => {
            let selected = rfd::FileDialog::new()
                .add_filter("Application", &["exe"])
                .pick_file();
            let name = selected
                .as_deref()
                .and_then(|p| p.file_name())
                .and_then(OsStr::to_str);
            return Ok(json!({"ok":name.is_some(),"process":name}));
        }
        OpenNordManualUrl => {
            shell("open", NORD_MANUAL.as_ref())?;
            return Ok(ok);
        }
        _ => {}
    }
    let state = app.state::<Controller>();
    let mut m = state.model.lock().unwrap();
    match action {
        GetState => return Ok(m.snapshot()),
        SaveCredentials { username, password } => {
            m.idle()?;
            vault::save(&vault::Login::new(username, password)?, None)?;
            m.credentials = true;
            m.corrupt = false;
            m.screen = Screen::Select;
        }
        DeleteCredentials => {
            m.idle()?;
            vault::delete(None)?;
            m.credentials = false;
            m.corrupt = false;
            m.screen = Screen::Onboarding;
        }
        OpenUpdateUrl => {
            let url = m
                .update
                .as_ref()
                .map(|u| u.url.clone())
                .unwrap_or_else(|| updater::RELEASES_URL.into());
            drop(m);
            shell("open", url.as_ref())?;
            return Ok(ok);
        }
        Elevate => {
            m.idle()?;
            if !tunnel::elevated() {
                let exe = std::env::current_exe().map_err(|e| e.to_string())?;
                shell("runas", exe.as_os_str())?;
                drop(m);
                app.exit(0);
            }
            return Ok(ok);
        }
        SaveRegion { region } => m.settings.save_region(region)?,
        DeleteRegion { id } => m.settings.delete_region(&id)?,
        ResetRegions => m.settings.reset_regions()?,
        StartAutoMode => m.start(app, session::Start::Auto)?,
        SetAutoTargetApp { process } => {
            if m.screen != Screen::Auto {
                return Err("Auto Mode is not waiting.".into());
            }
            let process = process
                .map(|p| settings::process_name(&p).ok_or("Invalid application name."))
                .transpose()?;
            m.view.auto_mode["target_app"] = json!(process);
            m.request(Request::Wake)?;
        }
        FastConnect { ref id } | StartScan { ref id, .. } => {
            let fast = matches!(action, FastConnect { .. });
            let force = matches!(action, StartScan { force: true, .. });
            if !fast && m.screen == Screen::Ready && m.view.scan["region_id"] == id.as_str() {
                m.request(Request::Rescan)?;
            } else {
                let region = m
                    .settings
                    .regions()
                    .iter()
                    .find(|r| &r.id == id)
                    .ok_or("Unknown region.")?
                    .clone();
                m.start(
                    app,
                    session::Start::Manual {
                        region: Box::new(region),
                        fast,
                        force,
                    },
                )?;
            }
        }
        Connect { host } => {
            if m.screen != Screen::Ready {
                return Err("No comparison available.".into());
            }
            m.request(Request::Connect(host))?;
            m.screen = Screen::Connecting;
        }
        Stop => {
            m.stop();
            return Ok(ok);
        }
        Dashboard { open } => m.dashboard(open)?,
        SwitchServer { host } => {
            if m.view.better_route["host"] != host {
                return Err("Route is no longer available.".into());
            }
            m.request(Request::Switch(host))?;
            m.view.better_route = Value::Null;
        }
        DismissBetterRoute => m.view.better_route = Value::Null,
        ListApplications | BrowseApplication | OpenNordManualUrl => unreachable!(),
    }
    m.emit(app);
    Ok(ok)
}

#[tauri::command]
async fn dispatch(app: AppHandle, action: Action) -> Value {
    tauri::async_runtime::spawn_blocking(move || handle(&app, action))
        .await
        .unwrap_or_else(|_| Err("Operation failed.".into()))
        .unwrap_or_else(|e| json!({"ok":false,"error":e}))
}

fn main() {
    tauri::Builder::default()
        .plugin(
            tauri::plugin::Builder::<tauri::Wry>::new("local-only")
                .on_navigation(|_, url| {
                    matches!(url.scheme(), "http" | "https")
                        && url.host_str() == Some("tauri.localhost")
                        && url.port().is_none()
                })
                .build(),
        )
        .setup(|app| {
            Controller::setup(app.handle());
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![dispatch])
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                if window.state::<Controller>().closing() {
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("Exited failed to launch");
}

#[test]
fn privileged_actions_do_not_accept_paths_or_urls_from_the_webview() {
    assert!(serde_json::from_value::<Action>(json!({"type":"run","path":"other.exe"})).is_err());
    assert!(serde_json::from_value::<Action>(
        json!({"type":"fast_connect","id":"Tokyo","url":"https://example.com"})
    )
    .is_err());
}
