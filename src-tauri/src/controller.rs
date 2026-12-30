//! The UI owns navigation, not tunnel lifetime. Exactly one session may own the network.
use crate::{scanner::Scanner, session, settings::Settings, tunnel, updater, vault};
use serde::Serialize;
use serde_json::{json, Value};
use std::sync::{
    atomic::{AtomicBool, Ordering},
    mpsc, Arc, Mutex,
};
use tauri::{AppHandle, Emitter, Manager};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Screen {
    Onboarding,
    Select,
    Auto,
    Scanning,
    Ready,
    Connecting,
    Connected,
}

pub enum Request {
    Connect(Option<String>),
    Rescan,
    Switch(String),
    Wake,
}
struct Job {
    cancel: Arc<AtomicBool>,
    tx: mpsc::Sender<Request>,
}
impl Job {
    fn stop(&self) {
        self.cancel.store(true, Ordering::Release);
        let _ = self.tx.send(Request::Wake);
    }
}

#[derive(Default)]
pub struct SessionView {
    pub scan: Value,
    pub auto_mode: Value,
    pub connection: Value,
    pub telemetry: Value,
    pub better_route: Value,
    pub shadow: Option<String>,
}

pub struct Model {
    pub screen: Screen,
    pub view: SessionView,
    pub settings: Settings,
    pub credentials: bool,
    pub corrupt: bool,
    pub update: Option<updater::UpdateInfo>,
    pub error: Option<String>,
    pub korean: bool,
    pub catalog: Option<Result<usize, String>>,
    job: Option<Job>,
    closing: bool,
}

impl Model {
    fn load() -> Self {
        let path = vault::default_credentials_path().with_file_name("routes.json");
        let settings = Settings::load(path);
        let login = vault::read(None);
        let credentials = matches!(login, Ok(Some(_)));
        let korean = unsafe { windows_sys::Win32::Globalization::GetUserDefaultUILanguage() }
            & 0x3ff
            == 0x12;
        Self {
            screen: if credentials {
                Screen::Select
            } else {
                Screen::Onboarding
            },
            credentials,
            corrupt: matches!(login, Err(vault::VaultError::Corrupt(_))),
            error: settings.as_ref().err().cloned(),
            settings: settings.unwrap_or_default(),
            korean,
            update: None,
            catalog: None,
            view: SessionView::default(),
            job: None,
            closing: false,
        }
    }
    pub fn snapshot(&self) -> Value {
        let (catalog_status, count) = match &self.catalog {
            Some(Ok(n)) => ("ready", *n),
            Some(Err(_)) => ("error", 0),
            None => ("loading", 0),
        };
        let v = &self.view;
        json!({"version":updater::APP_VERSION,"locale":if self.korean && !self.settings.prefer_english {"ko"} else {"en"}, "is_korean_os":self.korean,
            "screen": self.screen, "busy":matches!(self.screen,Screen::Scanning | Screen::Connecting),
            "elevated": tunnel::elevated(), "openvpn_installed":tunnel::executable().is_some(),
            "has_credentials":self.credentials,"credentials_corrupt":self.corrupt,
            "catalog_status": catalog_status, "catalog_count":count, "regions":self.settings.regions(),
            "update":self.update, "scan":v.scan, "auto_mode":v.auto_mode,"connection":v.connection,
            "better_route":v.better_route, "shadow_status":if v.shadow.is_some(){"probing"}else{"idle"},"shadow_target":v.shadow,
            "telemetry":v.telemetry, "error": self.error.as_ref().map(|e|json!({"error":e}))})
    }
    pub fn idle(&self) -> Result<(), String> {
        if self.job.is_some() || self.closing {
            Err("Disconnect or cancel the current session first.".into())
        } else {
            Ok(())
        }
    }
    pub fn stop(&self) {
        if let Some(job) = &self.job {
            job.stop();
        }
    }
    pub fn request(&self, req: Request) -> Result<(), String> {
        let job = self.job.as_ref().ok_or("No active session.")?;
        job.tx.send(req).map_err(|_| "Session ended.".into())
    }
    pub fn dashboard(&mut self, open: bool) -> Result<(), String> {
        if self.view.connection.is_null() {
            return Err("Not connected.".into());
        }
        self.screen = if open {
            Screen::Connected
        } else {
            Screen::Select
        };
        Ok(())
    }
    pub fn emit(&self, app: &AppHandle) {
        if !self.closing {
            let _ = app.emit("exited", json!({"type":"state","state":self.snapshot()}));
        }
    }
    pub fn start(&mut self, app: &AppHandle, start: session::Start) -> Result<(), String> {
        self.idle()?;
        if self.screen != Screen::Select || !self.credentials {
            return Err("Save your service credentials first.".into());
        }
        if !tunnel::elevated() {
            return Err("Restart Exited as administrator.".into());
        }
        if tunnel::executable().is_none() {
            return Err("Missing OpenVPN runtime. Extract the complete ZIP.".into());
        }
        self.error = None;
        let (tx, rx) = mpsc::channel();
        let cancel = Arc::new(AtomicBool::new(false));
        self.job = Some(Job {
            tx,
            cancel: cancel.clone(),
        });
        let handle = app.clone();
        std::thread::spawn(move || {
            let result = session::run(&handle, start, &cancel, rx);
            // All tunnel and route guards must have dropped before accepting another job.
            let state = handle.state::<Controller>();
            let mut model = state.model.lock().unwrap();
            model.job = None;
            model.screen = Screen::Select;
            model.view = SessionView::default();
            if !cancel.load(Ordering::Acquire) {
                model.error = result.err();
            }
            if model.closing {
                drop(model);
                handle.exit(0);
            } else {
                model.emit(&handle);
            }
        });
        Ok(())
    }
}

pub struct Controller {
    pub model: Mutex<Model>,
    pub scanner: Mutex<Scanner>,
}
impl Controller {
    pub fn setup(app: &AppHandle) {
        app.manage(Self {
            model: Mutex::new(Model::load()),
            scanner: Mutex::new(Scanner::default()),
        });
        let a = app.clone();
        std::thread::spawn(move || {
            let result = a.state::<Self>().scanner.lock().unwrap().warm();
            change(&a, |m| m.catalog = Some(result));
        });
        let a = app.clone();
        std::thread::spawn(move || {
            if let Some(info) =
                updater::check_latest_release(updater::APP_VERSION).filter(|u| u.available)
            {
                change(&a, |m| m.update = Some(info));
            }
        });
    }
    pub fn closing(&self) -> bool {
        let mut m = self.model.lock().unwrap();
        m.closing = true;
        m.stop();
        m.job.is_some()
    }
}

pub fn change(app: &AppHandle, edit: impl FnOnce(&mut Model)) {
    let state = app.state::<Controller>();
    let mut m = state.model.lock().unwrap();
    edit(&mut m);
    m.emit(app);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn dashboard_preserves_the_session_until_explicit_stop() {
        let cancel = Arc::new(AtomicBool::new(false));
        let (tx, rx) = mpsc::channel();
        let mut m = Model {
            screen: Screen::Connected,
            credentials: true,
            corrupt: false,
            korean: false,
            settings: Settings::default(),
            view: SessionView {
                connection: json!({"active":true,"mode":"direct"}),
                ..Default::default()
            },
            job: Some(Job {
                cancel: cancel.clone(),
                tx,
            }),
            error: None,
            closing: false,
            catalog: None,
            update: None,
        };
        m.dashboard(false).unwrap();
        assert_eq!(m.snapshot()["screen"], "select");
        assert_eq!(m.snapshot()["connection"]["active"], true);
        assert!(m.idle().is_err());
        m.dashboard(true).unwrap();
        assert_eq!(m.snapshot()["screen"], "connected");
        assert!(!cancel.load(Ordering::Acquire));
        m.stop();
        assert!(cancel.load(Ordering::Acquire));
        assert!(rx.try_recv().is_ok());
    }
}
