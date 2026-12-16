//! Kill a disposable controller inside the provider call, before any reply.
use discovery::json::Value as V;
use discovery::transport::Transport;
use discovery::{execute, prepare_with, Controls, Mode};
use std::fs::{self, File};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicBool, Ordering};

struct Scratch(PathBuf);

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

struct LostReply;

impl Transport for LostReply {
    fn dispatch(&self, _: &str, _: &V, _: &AtomicBool) -> Result<Vec<u8>, String> {
        assert!(std::env::var_os("BD_LOST_REPLY_PIN").is_some(), "unexpected redispatch");
        File::create_new("invoked").unwrap().sync_all().unwrap();
        std::process::exit(75);
    }
}

#[test]
fn lost_reply_keeps_hold_and_never_reenters_transport() {
    let cancel = AtomicBool::new(false);
    let mut controls = Controls::new(&cancel)
        .with_fixture(&LostReply, include_bytes!("gate5.rs"))
        .unwrap();
    if let Ok(pin) = std::env::var("BD_LOST_REPLY_PIN") {
        execute(Path::new("trial"), &pin, Mode::Run, &controls).unwrap();
        panic!("child never reached the provider");
    }

    let path = std::env::temp_dir().join(format!("bd-lost-reply-{}", std::process::id()));
    fs::create_dir(&path).unwrap();
    let scratch = Scratch(path);
    let root = scratch.0.join("trial");
    let pin = prepare_with(&root, 101, false, "survey", &controls).unwrap();
    let status = Command::new(std::env::current_exe().unwrap())
        .args(["--exact", "lost_reply_keeps_hold_and_never_reenters_transport"])
        .current_dir(&scratch.0)
        .env_clear()
        .env("HOME", &scratch.0)
        .env("TMPDIR", &scratch.0)
        .env("BD_LOST_REPLY_PIN", &pin)
        .status()
        .unwrap();
    assert_eq!(status.code(), Some(75));
    assert!(scratch.0.join("invoked").is_file());

    // Leave dispatch enabled throughout recovery of slot zero. Cancel only
    // when the next assignment starts, so a duplicate grant fails the test.
    let halt = |_: &str, index: usize, _: &str| {
        if index == 1 {
            cancel.store(true, Ordering::Release);
        }
    };
    controls.checkpoint = &halt;
    let report = execute(&root, &pin, Mode::Resume, &controls).unwrap();
    assert!(cancel.load(Ordering::Acquire));
    let first = &report["trials"][0];
    assert_eq!(first["pending"], V::Bool(true));
    let account = &first["accounting"];
    assert_eq!(account["attempts"], V::Int(1));
    assert_eq!(account["receipts"], V::Int(0));
    assert_eq!(account["outstanding"]["kind"].as_str(), Some("provider"));
    assert!(account["outstanding"]["hold"]["tokens"].as_u64().unwrap() > 0);
    assert!(account["total_cost"].is_null() && account["total_tokens"].is_null());
    cancel.store(false, Ordering::Release);
    controls.deny_dispatch = true;
    for mode in [Mode::Resume, Mode::Verify, Mode::Resume, Mode::Verify] {
        assert_eq!(execute(&root, &pin, mode, &controls).unwrap(), report);
        assert!(!cancel.load(Ordering::Acquire));
    }
}
