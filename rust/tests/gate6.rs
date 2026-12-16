//! Audit the native disposable fixture over its public byte channel.
use discovery::json::{obj, parse, sha256, Value as V};
use discovery::transport::{identity, turn_with, validate_receipt, Transport, Turn};
use std::cell::Cell;
use std::fs;
use std::io::Write;
use std::os::unix::fs::DirBuilderExt;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::time::{Duration, Instant};

#[derive(Default)]
struct Channel {
    calls: Cell<usize>,
    wire_len: Cell<usize>,
    cut_request: bool,
    cut_answer: bool,
}

impl Transport for Channel {
    fn dispatch(&self, prompt: &str, options: &V, _: &AtomicBool) -> Result<Vec<u8>, String> {
        self.calls.set(self.calls.get() + 1);
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let n = NEXT.fetch_add(1, Ordering::Relaxed);
        let path = std::env::temp_dir().join(format!("bd-gate6-{}-{n}", std::process::id()));
        fs::DirBuilder::new().mode(0o700).create(&path).unwrap();
        let mut child = Command::new(env!("CARGO_BIN_EXE_bd-rust"))
            .arg("_fixture").arg(options.to_string())
            .env_clear().env("HOME", &path).env("TMPDIR", &path).current_dir(&path)
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null())
            .spawn().unwrap();
        let mut input = child.stdin.take().unwrap();
        let sent = prompt.len() - usize::from(self.cut_request);
        for chunk in prompt.as_bytes()[..sent].chunks(7) {
            input.write_all(chunk).unwrap();
        }
        drop(input);
        let mut output = child.wait_with_output().unwrap();
        fs::remove_dir(&path).unwrap();
        if !output.status.success() {
            assert_eq!(output.status.code(), Some(2));
            assert!(output.stdout.is_empty());
            return Err("fixture rejected request".into());
        }
        if self.cut_answer { output.stdout.pop().unwrap(); }
        self.wire_len.set(output.stdout.len());
        Ok(output.stdout)
    }
}

fn context() -> V {
    parse(r#"{"turn":0,"operations":{"raw":{}},"remaining":8,"observations":[],"field":{"bounds":[-3,3]}}"#).unwrap()
}

fn turn(context: &V) -> Turn<'_> {
    Turn { context, session: "s1", action_id: "grant-1", retry_of: None, scenario: None }
}

#[test]
fn fragmented_turns_are_billed_once_and_replayed_without_children() {
    let cancel = AtomicBool::new(false);
    for strategy in ["survey", "partition"] {
        let spec = identity(strategy).unwrap();
        let channel = Channel::default();
        let mut first = context();
        first["brief"] = "invented".repeat(3000).into();
        let mut next = first.clone();
        next["turn"] = 1.into();
        next["observations"] = parse(r#"[{"stride":1,"samples":[
            {"dx":-1,"flux":1,"uncertainty":1},{"dx":0,"flux":10,"uncertainty":1},
            {"dx":1,"flux":1,"uncertainty":1}]}]"#).unwrap();
        let a = turn(&first);
        let b = Turn { action_id: "grant-2", ..turn(&next) };
        for (call, op) in [(a, "raw"), (b, "submit")] {
            let result = turn_with(&channel, &spec, call, &cancel).unwrap();
            let prompt = call.context.to_string();
            let transport = &result["transport"];
            let answer = obj([("decision", result["decision"].clone()), ("status", "ok".into())]);
            let tokens = prompt.len().div_ceil(64) + answer.to_string().len().div_ceil(64);
            assert_eq!(result["decision"]["op"], V::from(op));
            assert_eq!(transport["observed"]["settings"], spec["settings"]);
            assert_eq!(transport["observed"]["context_sha256"], V::from(sha256(prompt.as_bytes())));
            assert_eq!(result["bytes"], V::from(prompt.len() + channel.wire_len.get()));
            assert_eq!(result["tokens"], V::from(tokens));
            assert_eq!(result["cost"], V::from(1 + tokens.div_ceil(256)));
            for _ in 0..2 {
                validate_receipt(&spec, &result, call.action_id, call.session, call.context, None, None).unwrap();
            }
            assert!(validate_receipt(&spec, &result, call.action_id, call.session,
                                      if op == "raw" { &next } else { &first }, None, None).is_err());
        }
        assert_eq!(channel.calls.get(), 2);
    }
}

#[test]
fn partial_json_and_faulted_children_never_release_a_bill() {
    let spec = identity("survey").unwrap();
    let context = context();
    let cancel = AtomicBool::new(false);
    for fault in ["unknown", "malformed", "alias", "fallback", "crash"] {
        let channel = Channel::default();
        let request = Turn { scenario: Some(fault), ..turn(&context) };
        assert!(turn_with(&channel, &spec, request, &cancel).is_err());
        assert_eq!(channel.calls.get(), 1);
    }
    for cut_request in [true, false] {
        let channel = Channel { cut_request, cut_answer: !cut_request, ..Channel::default() };
        assert!(turn_with(&channel, &spec, turn(&context), &cancel).is_err());
        assert_eq!(channel.calls.get(), 1);
    }
}

#[test]
fn default_callback_honors_cancellation_before_and_after_dispatch() {
    struct Cancel(Cell<usize>);
    impl Transport for Cancel {
        fn dispatch(&self, _: &str, _: &V, cancel: &AtomicBool) -> Result<Vec<u8>, String> {
            self.0.set(self.0.get() + 1);
            cancel.store(true, Ordering::Release);
            Ok(Vec::new())
        }
    }
    let channel = Cancel(Cell::new(0));
    let cancel = AtomicBool::new(false);
    for _ in 0..2 {
        let deadline = Instant::now() + Duration::from_secs(5);
        assert_eq!(channel.dispatch_until("{}", &V::Null, &cancel, deadline).unwrap_err(), "fixture cancelled");
    }
    assert_eq!(channel.0.get(), 1);
}
