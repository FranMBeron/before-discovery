//! Process-level tests. Every campaign is generated in a new temporary root.
use discovery::json::{parse, Value as V};
use discovery::{execute, prepare_with, transport::Transport, Controls, Mode};
use std::cell::Cell;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};

const CLI: &str = env!("CARGO_BIN_EXE_bd-rust");

struct Scratch(PathBuf);
impl Scratch {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let id = NEXT.fetch_add(1, Ordering::Relaxed);
        let path = std::env::temp_dir().join(format!("bd-integration-{}-{id}", std::process::id()));
        fs::create_dir(&path).unwrap();
        Self(path)
    }
    fn root(&self) -> PathBuf { self.0.join("campaign") }
    fn cli(&self, code: i32, mode: &str, args: &[&str]) -> String {
        let out = Command::new(CLI).arg(mode).arg(self.root()).args(args)
            .env_clear().env("HOME", &self.0).env("TMPDIR", &self.0)
            .current_dir(&self.0).output().unwrap();
        assert_eq!(out.status.code(), Some(code), "{}", String::from_utf8_lossy(&out.stderr));
        String::from_utf8(out.stdout).unwrap().trim().to_owned()
    }
}
impl Drop for Scratch {
    fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
}

fn document(path: &Path) -> V { parse(&fs::read_to_string(path).unwrap()).unwrap() }

#[test]
fn closed_cli_rejects_bad_seeds_external_inputs_and_adapter_switches() {
    let dir = Scratch::new();
    for args in [
        vec!["--seed", "-1"], vec!["--seed", "4294967296"],
        vec!["--seed", "1", "--seed", "2"], vec!["--seed", "1", "--strategy", "external"],
        vec!["--seed", "1", "--input", "anything"], vec!["--seed", "1", "--model", "another"],
        vec!["--seed", "1", "--command", "ignored"], vec!["--seed", "1", "--live"],
    ] {
        dir.cli(2, "prepare", &args);
        assert!(!dir.root().exists());
    }
}

#[test]
fn process_exits_replay_audited_history_and_reject_changed_files() {
    let dir = Scratch::new();
    let pin = dir.cli(0, "prepare", &["--seed", "202", "--faulted", "--strategy", "partition"]);
    let reopen = ["--pin", pin.as_str(), "--deny-dispatch"];
    dir.cli(2, "verify", &reopen);
    dir.cli(2, "run", &["--pin", "invalid"]);
    let stops = [
        "prepared:0:retry", "recorded:1:coding", "settled:2:tool",
        "claimed:10:provider", "returned:11:coding",
    ];
    for (i, point) in stops.iter().enumerate() {
        dir.cli(77, if i == 0 { "run" } else { "resume" }, &["--pin", &pin, "--stop", point]);
        dir.cli(2, "resume", &reopen);
    }
    let report = dir.cli(0, "resume", &["--pin", &pin]);
    let result = parse(&report).unwrap();
    let trials = result["trials"].as_array().unwrap();
    assert_eq!(trials.len(), 18);
    assert_eq!(trials.iter().filter(|r| r["pending"] == V::Bool(true)).count(), 7);
    assert_eq!(trials.iter().filter(|r| r["success"] == V::Bool(true)).count(), 8);
    assert_eq!(trials.iter().filter(|r| r["retries"] == V::Int(1)).count(), 3);
    assert_eq!(result["statistics"]["contrasts"]["C-B"]["role"].as_str(), Some("primary"));
    for r in trials {
        assert_eq!(r["accounting"]["total_cost"].is_null(), r["pending"] == V::Bool(true));
        assert_eq!(r["projection"].is_null(), r["arm"].as_str() != Some("C"));
    }
    dir.cli(2, "run", &["--pin", &pin]);
    for _ in 0..2 {
        assert_eq!(dir.cli(0, "resume", &reopen), report);
        assert_eq!(dir.cli(0, "verify", &reopen), report);
    }
    let manifest = document(&dir.root().join("manifest.json"));
    let slot = &manifest["assignments"][0];
    let home = dir.root().join("private").join(slot["session"].as_str().unwrap());
    fs::write(home.join("cache/foreign"), b"other").unwrap();
    dir.cli(2, "verify", &reopen);
    fs::remove_file(home.join("cache/foreign")).unwrap();
    let target = dir.root().join("report.json");
    fs::write(&target, b"{}").unwrap();
    dir.cli(2, "verify", &reopen);
    fs::write(target, report).unwrap();
    fs::remove_file(home.join("v1/calibration.json")).unwrap();
    dir.cli(2, "verify", &reopen);
}

// An external library host can supply a test channel without becoming a CLI.
struct TestChannel<'a> { cwd: &'a Path, calls: Cell<usize> }
impl Transport for TestChannel<'_> {
    fn dispatch(&self, prompt: &str, options: &V, _: &AtomicBool) -> Result<Vec<u8>, String> {
        self.calls.set(self.calls.get() + 1);
        let mut child = Command::new(CLI).arg("_fixture").arg(options.to_string())
            .current_dir(self.cwd).env_clear().stdin(Stdio::piped()).stdout(Stdio::piped())
            .spawn().map_err(|e| e.to_string())?;
        child.stdin.take().unwrap().write_all(prompt.as_bytes()).map_err(|e| e.to_string())?;
        let reply = child.wait_with_output().map_err(|e| e.to_string())?;
        if !reply.status.success() { return Err("fixture failed".into()); }
        Ok(reply.stdout)
    }
}

#[test]
fn cancellation_after_last_settlement_cannot_count_as_success() {
    let dir = Scratch::new();
    let cancel = AtomicBool::new(false);
    let channel = TestChannel { cwd: &dir.0, calls: Cell::new(0) };
    let stop = |stage: &str, index: usize, kind: &str| {
        if index == 0 && stage == "settled" && kind == "control" {
            cancel.store(true, Ordering::Release);
        }
    };
    let mut controls = Controls::new(&cancel).with_fixture(&channel, include_bytes!("investigation.rs")).unwrap();
    controls.checkpoint = &stop;
    let root = dir.root();
    let pin = prepare_with(&root, 101, false, "survey", &controls).unwrap();
    let changed = Controls::new(&cancel).with_fixture(&channel, b"changed").unwrap();
    assert!(execute(&root, &pin, Mode::Run, &changed).is_err());
    assert_eq!(channel.calls.get(), 0);
    let report = execute(&root, &pin, Mode::Run, &controls).unwrap();
    let calls = channel.calls.get();
    assert!(calls >= 2);
    assert!(cancel.load(Ordering::Acquire));
    assert!(report["trials"].as_array().unwrap().iter().all(|r| {
        r["success"] == V::Bool(false) && r["reason"].as_str() == Some("cancelled")
    }));
    cancel.store(false, Ordering::Release);
    controls.deny_dispatch = true;
    for mode in [Mode::Resume, Mode::Verify, Mode::Resume, Mode::Verify] {
        assert_eq!(execute(&root, &pin, mode, &controls).unwrap(), report);
    }
    assert_eq!(channel.calls.get(), calls);
}

#[test]
fn contamination_in_final_checkpoint_prevents_publication() {
    let dir = Scratch::new();
    let cancel = AtomicBool::new(false);
    let channel = TestChannel { cwd: &dir.0, calls: Cell::new(0) };
    let root = dir.root();
    let contaminate = |stage: &str, index: usize, kind: &str| {
        if stage == "settled" && index == 0 && kind == "control" {
            let manifest = document(&root.join("manifest.json"));
            let session = manifest["assignments"][0]["session"].as_str().unwrap();
            fs::write(root.join("private").join(session).join("scratch/foreign"), b"x").unwrap();
        }
    };
    let mut controls = Controls::new(&cancel).with_fixture(&channel, include_bytes!("investigation.rs")).unwrap();
    controls.checkpoint = &contaminate;
    let pin = prepare_with(&root, 101, false, "survey", &controls).unwrap();
    let error = execute(&root, &pin, Mode::Run, &controls).unwrap_err();
    assert_eq!(error, "contaminated private workspace");
    assert!(!root.join("report.json").exists());
}

#[test]
fn interrupted_setup_retains_its_hold_but_never_imports_a_foreign_staging_tree() {
    use std::os::unix::fs::DirBuilderExt;

    let dir = Scratch::new();
    let root = dir.root();
    let cancel = AtomicBool::new(false);
    let channel = TestChannel { cwd: &dir.0, calls: Cell::new(0) };
    let mut controls = Controls::new(&cancel).with_fixture(&channel, include_bytes!("investigation.rs")).unwrap();
    let pin = prepare_with(&root, 913, false, "survey", &controls).unwrap();
    let manifest = document(&root.join("manifest.json"));
    let session = manifest["assignments"][0]["session"].as_str().unwrap();
    let stage = root.join("private").join(format!(".{session}.staging"));
    let halt = |phase: &str, index: usize, kind: &str| {
        if (phase, index, kind) == ("claimed", 0, "setup") {
            fs::DirBuilder::new().mode(0o700).create(&stage).unwrap();
            fs::DirBuilder::new().mode(0o700).create(stage.join("home")).unwrap();
            cancel.store(true, Ordering::Release);
        }
    };
    controls.checkpoint = &halt;
    let report = execute(&root, &pin, Mode::Run, &controls).unwrap();
    let first = &report["trials"][0];
    assert_eq!(first["accounting"]["outstanding"]["kind"].as_str(), Some("setup"));
    assert!(first["accounting"]["total_cost"].is_null());
    assert!(!root.join("private").join(session).exists());

    cancel.store(false, Ordering::Release);
    controls.deny_dispatch = true;
    fs::write(stage.join("home/foreign"), b"unexpected").unwrap();
    assert_eq!(execute(&root, &pin, Mode::Verify, &controls).unwrap_err(),
               "invalid staged private workspace");
    fs::remove_file(stage.join("home/foreign")).unwrap();
    assert_eq!(execute(&root, &pin, Mode::Resume, &controls).unwrap(), report);
    assert!(stage.is_dir() && !root.join("private").join(session).exists());
    assert_eq!(channel.calls.get(), 0);
}
