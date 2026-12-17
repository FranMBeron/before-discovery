//! Local workspace with an isolated read-only metadata command.
mod lookup;
mod store;

use serde::{Deserialize, Serialize};
use std::path::PathBuf;
use tauri::{Manager, State, WebviewWindowBuilder};

struct Root(PathBuf);

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Profile {
    kind: String,
    label: String,
    cores: u32,
    memory: u32,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Snapshot {
    revision: u64,
    notes: [String; 3],
    profiles: [Profile; 3],
}

impl TryFrom<store::Snapshot> for Snapshot {
    type Error = String;

    fn try_from(value: store::Snapshot) -> Result<Self, String> {
        let profiles = value.profiles.into_iter().map(|p| Profile {
            kind: p.kind, label: p.label, cores: p.cores, memory: p.memory,
        }).collect::<Vec<_>>().try_into().map_err(|_| "Invalid slot count.")?;
        Ok(Self { revision: value.revision, notes: value.notes, profiles })
    }
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Limits {
    tokens: u64,
    cost: u64,
    data_bytes: u64,
    memory_bytes: u64,
    wall_seconds: u64,
    cpu_seconds: u64,
    gpu_seconds: u64,
}

#[derive(Serialize)]
struct Workspace {
    snapshot: Snapshot,
    limits: Limits,
    smoke: bool,
}

fn limits() -> Result<Limits, String> {
    serde_json::from_str(&discovery::budget::limits().to_string())
        .map_err(|_| "Unsupported core limits.".into())
}

#[tauri::command]
fn load_workspace(root: State<'_, Root>) -> Result<Workspace, String> {
    Ok(Workspace {
        snapshot: store::load(&root.0)?.try_into()?,
        limits: limits()?,
        smoke: cfg!(feature = "smoke"),
    })
}

#[tauri::command]
fn save_workspace(root: State<'_, Root>, snapshot: Snapshot) -> Result<Snapshot, String> {
    let profiles = snapshot.profiles.into_iter().map(|p| store::Profile {
        kind: p.kind, label: p.label, cores: p.cores, memory: p.memory,
    }).collect();
    store::save(&root.0, snapshot.revision, snapshot.notes, profiles)?.try_into()
}

#[tauri::command]
fn export_review(root: State<'_, Root>, text: String) -> Result<String, String> {
    store::export_review(&root.0, &text)
}

fn main() {
    tauri::Builder::default()
        .manage(std::sync::Arc::new(lookup::Gate::default()))
        .setup(|app| {
            #[cfg(not(feature = "smoke"))]
            let path = app.path().app_data_dir()?;
            // A smoke build always uses a new, private directory. It never opens user notes.
            #[cfg(feature = "smoke")]
            let path = {
                let dir = std::env::temp_dir().join(format!("bd-smoke-{}", std::process::id()));
                store::private_dir().create(&dir)?;
                dir
            };
            app.manage(Root(path));
            let window = WebviewWindowBuilder::from_config(app, &app.config().app.windows[0])?
                .on_navigation(|url| {
                    let origin = if cfg!(windows) { ("http", Some("tauri.localhost")) }
                                 else { ("tauri", Some("localhost")) };
                    (url.scheme(), url.host_str()) == origin && url.port().is_none()
                        && url.username().is_empty() && url.password().is_none()
                });
            #[cfg(feature = "smoke")]
            let window = window.on_document_title_changed(|window, title| {
                if title == "Smoke passed" || title == "Smoke failed" {
                    let root = window.state::<Root>();
                    let ok = title == "Smoke passed" && window.is_visible().unwrap_or(false)
                        && store::load(&root.0).is_ok_and(|s| s.revision == 1 && s.notes[0] == "Fixture"
                            && s.notes[1].is_empty() && s.profiles[1].cores == 9);
                    eprintln!("WKWebView + local IPC smoke: {}", if ok { "PASS" } else { "FAIL" });
                    let _ = std::fs::remove_dir_all(&root.0);
                    window.app_handle().exit(if ok { 0 } else { 1 });
                }
            });
            window.build()?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![load_workspace, save_workspace, export_review, lookup::lookup_papers])
        .run(tauri::generate_context!())
        .expect("Unable to open the local workspace");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn closed_wire_format() {
        let fixture = Snapshot::try_from(store::Snapshot::default()).unwrap();
        let value = serde_json::to_value(fixture).unwrap();
        for field in ["notes", "profiles"] {
            let mut malformed = value.clone();
            malformed[field].as_array_mut().unwrap().pop();
            assert!(serde_json::from_value::<Snapshot>(malformed).is_err());
        }
        let mut unexpected = value.clone();
        unexpected["profiles"][0]["host"] = "extra".into();
        assert!(serde_json::from_value::<Snapshot>(unexpected).is_err());
        let mut path = value;
        path["path"] = "extra".into();
        assert!(serde_json::from_value::<Snapshot>(path).is_err());
    }

    #[test]
    fn frozen_display_contract() {
        let l = limits().unwrap();
        assert_eq!([l.tokens, l.cost, l.data_bytes, l.memory_bytes, l.wall_seconds,
            l.cpu_seconds, l.gpu_seconds], [10000, 100, 1<<28, 1<<30, 120, 120, 0]);
        let [a, b, c] = ["A", "B", "C"].map(|arm| discovery::policy::operations(arm).unwrap());
        assert!(a.get("stack").is_none());
        assert!(b.get("stack").is_some());
        assert_eq!(b.get("stack"), c.get("stack"));
        assert!(a.get("plan").is_none() && b.get("plan").is_none());
        assert!(c.get("plan").is_some());
    }

    #[test]
    fn only_workspace_and_read_only_lookup_ipc_are_enabled() {
        let config: serde_json::Value =
            serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        let app = &config["app"];
        assert_eq!(app["windows"].as_array().unwrap().len(), 1);
        assert_eq!(app["windows"][0]["dragDropEnabled"], false);
        assert_eq!(app["security"]["capabilities"], serde_json::json!([{
            "identifier":"workspace", "windows":["main"],
            "permissions":["allow-load-workspace","allow-save-workspace","allow-export-review","allow-lookup-papers"]
        }]));
        let policy = app["security"]["csp"].as_str().unwrap();
        for directive in ["default-src 'none'", "script-src 'self'", "connect-src ipc:",
                          "form-action 'none'", "frame-src 'none'", "base-uri 'none'"] {
            assert!(policy.split(';').any(|rule| rule.trim() == directive));
        }
        assert!(!policy.contains("unsafe-eval"));
        assert!(!policy.contains("http"));
    }
}
