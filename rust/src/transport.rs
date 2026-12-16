//! One disposable offline CLI per grant. Only the controller can retry, and
//! only a verified reply can release a reservation. Replay never calls a CLI.
//! All usage units, prices, settings and the dated model identity are invented.

use crate::json::{digest, obj, parse, sha256, Value as V};
use crate::policy;
use std::fs::{self, DirBuilder};
use std::io::{self, Read, Write};
use std::os::unix::fs::DirBuilderExt;
use std::path::PathBuf;
use std::process::Command;
use crate::worker::{check_active, io_error};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::OnceLock;
#[cfg(test)]
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const PROMPT: usize = 32768;
const ANSWER: usize = 4096;
const WIRE: usize = 65536;
const BLOCK: usize = 64;
const WINDOW: usize = (PROMPT + ANSWER) / BLOCK;
const TIMEOUT: Duration = Duration::from_secs(5);
const FAULTS: &[&str] = &["alias", "fallback", "unknown", "malformed", "crash", "retry", "abstain"];

fn settings() -> V {
    obj([
        ("provider", "openai".into()),
        ("revision", "gpt-6.3-astra-2001-01-01".into()),
        ("effort", "high".into()),
        ("tier", "standard".into()),
        ("context_window", WINDOW.into()),
        ("fallback", false.into()),
        ("unobservable", V::Array(vec![])),
        ("sampling", obj([("temperature", 0.into()), ("top_p", 1.0.into()), ("seed", 42.into())])),
    ])
}

fn price(tokens: usize) -> usize {
    1 + (tokens + 255) / 256
}

fn optional(s: Option<&str>) -> V {
    s.map(V::from).unwrap_or(V::Null)
}

/// The pin comes from the compiled fixture, never from a path in a campaign.
pub fn identity(strategy: &str) -> Result<V, String> {
    if !matches!(strategy, "survey" | "partition") {
        return Err("unregistered fixture strategy".into());
    }
    static CLI: OnceLock<String> = OnceLock::new();
    static POLICY: OnceLock<String> = OnceLock::new();
    let cli = CLI.get_or_init(|| sha256(include_bytes!("transport.rs")));
    let policy = POLICY.get_or_init(policy::source_hash);
    Ok(obj([
        ("kind", "offline-turns.v1".into()),
        ("settings", settings()),
        ("strategy", strategy.into()),
        ("cli_sha256", cli.clone().into()),
        ("policy_sha256", policy.clone().into()),
        ("max_prompt_bytes", PROMPT.into()),
        ("max_answer_bytes", ANSWER.into()),
        ("bytes", WIRE.into()),
        ("tariff", obj([
            ("bytes_per_token", BLOCK.into()),
            ("base_cost", 1.into()),
            ("tokens_per_cost_unit", 256.into()),
        ])),
        ("tokens", WINDOW.into()),
        ("cost", price(WINDOW).into()),
    ]))
}

pub fn validate_identity(spec: &V) -> Result<(), String> {
    let expected = identity(spec["strategy"].as_str().ok_or("missing fixture strategy")?)?;
    if *spec != expected {
        return Err("fixture identity mismatch".into());
    }
    Ok(())
}

fn identifier(s: &str) -> bool {
    s.len() <= 256
        && s.as_bytes().first().is_some_and(u8::is_ascii_alphanumeric)
        && s.bytes().all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
}

// Library callers can construct values that the bounded wire parser never
// emits. Check a lower bound on bytes before cloning or formatting them.
fn bounded(value: &V, limit: usize) -> Result<(), String> {
    fn visit(value: &V, depth: usize, left: &mut usize) -> Result<(), String> {
        if depth > 64 || *left == 0 {
            return Err("fixture JSON exceeds bounds".into());
        }
        *left -= 1;
        match value {
            V::Float(n) if !n.is_finite() => return Err("non-finite fixture number".into()),
            V::String(s) => *left = left.checked_sub(s.len()).ok_or("oversized field")?,
            V::Array(a) => {
                for item in a {
                    visit(item, depth + 1, left)?;
                }
            }
            V::Object(o) => {
                for (key, item) in o {
                    *left = left.checked_sub(key.len()).ok_or("oversized fixture key")?;
                    visit(item, depth + 1, left)?;
                }
            }
            _ => {}
        }
        Ok(())
    }
    let mut remaining = limit;
    visit(value, 0, &mut remaining)
}

#[derive(Clone, Copy)]
pub struct Turn<'a> {
    pub action_id: &'a str,
    pub session: &'a str,
    pub context: &'a V,
    pub scenario: Option<&'a str>,
    pub retry_of: Option<&'a str>,
}

struct Request {
    prompt: String,
    options: V,
}

impl Turn<'_> {
    fn prepare(self, spec: &V) -> Result<Request, String> {
        validate_identity(spec)?;
        if !identifier(self.action_id) || !identifier(self.session) {
            return Err("invalid fixture scope".into());
        }
        if self.scenario.is_some_and(|s| !FAULTS.contains(&s)) {
            return Err("unknown fixture scenario".into());
        }
        let turn = self.context["turn"].as_u64().ok_or("invalid conversation turn")?;
        let mut fault = if turn == 0 { self.scenario } else { None };
        if let Some(prior) = self.retry_of {
            if !identifier(prior) || prior == self.action_id || fault != Some("retry") {
                return Err("invalid retry scope".into());
            }
            fault = None;
        }
        bounded(self.context, PROMPT)?;
        let prompt = self.context.to_string();
        if prompt.len() > PROMPT || parse(&prompt)? != *self.context {
            return Err("invalid or excessive fixture context".into());
        }
        let hash = digest(&obj([
            ("provider", spec.clone()),
            ("action_id", self.action_id.into()),
            ("session", self.session.into()),
            ("context_sha256", sha256(prompt.as_bytes()).into()),
            ("scenario", optional(self.scenario)),
            ("retry_of", optional(self.retry_of)),
        ]));
        let options = obj([
            ("settings", settings()),
            ("request_sha256", hash.into()),
            ("strategy", spec["strategy"].clone()),
            ("fault", optional(fault)),
        ]);
        Ok(Request { prompt, options })
    }

    fn receipt(self, request: &Request, wire: &V) -> V {
        obj([
            ("session", self.session.into()),
            ("action_id", self.action_id.into()),
            ("status", wire["status"].clone()),
            ("decision", wire["decision"].clone()),
            ("tokens", wire["tokens"].clone()),
            ("cost", wire["cost"].clone()),
            ("bytes", (request.prompt.len() + wire.to_string().len()).into()),
            ("transport", obj([
                ("observed", wire["observed"].clone()),
                ("usage", wire["usage"].clone()),
                ("decision_sha256", digest(&wire["decision"]).into()),
                ("retry_of", optional(self.retry_of)),
            ])),
        ])
    }
}

impl Request {
    fn fault(&self) -> Option<&str> {
        self.options["fault"].as_str()
    }

    /// Recompute every envelope field from the frozen request. The policy
    /// owns the decision content, whose grammar the controller checks next.
    fn wire(&self, spec: &V, decision: &V) -> Result<V, String> {
        bounded(decision, ANSWER)?;
        let transient = self.fault() == Some("retry");
        if (transient && !decision.is_null()) || (!transient && decision.as_object().is_none()) {
            return Err("invalid fixture decision".into());
        }
        let mut wire = obj([
            ("status", V::from(if transient { "transient" } else { "ok" })),
            ("decision", decision.clone()),
        ]);
        let size = wire.to_string().len();
        if size > ANSWER {
            return Err("response exceeds reserved context".into());
        }
        let input = (self.prompt.len() + BLOCK - 1) / BLOCK;
        let output = (size + BLOCK - 1) / BLOCK;
        let tokens = input + output;
        wire["observed"] = obj([
            ("settings", settings()),
            ("request_sha256", self.options["request_sha256"].clone()),
            ("strategy", spec["strategy"].clone()),
            ("context_sha256", sha256(self.prompt.as_bytes()).into()),
            ("cli_sha256", spec["cli_sha256"].clone()),
            ("policy_sha256", spec["policy_sha256"].clone()),
        ]);
        wire["usage"] = obj([
            ("input_tokens", input.into()),
            ("output_tokens", output.into()),
            ("cached_tokens", 0.into()),
            ("reasoning_tokens", 0.into()),
        ]);
        wire["tokens"] = tokens.into();
        wire["cost"] = price(tokens).into();
        Ok(wire)
    }

    fn verify(&self, spec: &V, decision: &V) -> Result<V, String> {
        if matches!(self.fault(), Some("crash" | "alias" | "fallback" | "unknown" | "malformed")) {
            return Err("unverifiable fixture outcome".into());
        }
        self.wire(spec, decision)
    }
}

/// Pure replay. Authority for the immutable decision hash belongs to the journal.
pub fn validate_receipt(
    spec: &V, result: &V, action_id: &str, session: &str, context: &V,
    scenario: Option<&str>, retry_of: Option<&str>,
) -> Result<(), String> {
    let turn = Turn { action_id, session, context, scenario, retry_of };
    let request = turn.prepare(spec)?;
    let wire = request.verify(spec, &result["decision"])?;
    if *result != turn.receipt(&request, &wire) {
        return Err("unverified fixture receipt".into());
    }
    Ok(())
}

/// Replaceable at the trusted library boundary only. Implementations receive
/// a public view and opaque commitment, never another session or grant.
pub trait Transport {
    fn dispatch(&self, prompt: &str, options: &V, cancel: &AtomicBool) -> Result<Vec<u8>, String>;

    fn dispatch_until(&self, prompt: &str, options: &V, cancel: &AtomicBool,
                      deadline: Instant) -> Result<Vec<u8>, String> {
        check_active(cancel, deadline)?;
        let reply = self.dispatch(prompt, options, cancel)?;
        check_active(cancel, deadline)?;
        Ok(reply)
    }
}

pub struct Fixture;

pub fn turn_with(
    transport: &dyn Transport, spec: &V, call: Turn<'_>, cancel: &AtomicBool,
) -> Result<V, String> {
    turn_until(transport, spec, call, cancel, Instant::now() + TIMEOUT)
}

pub(crate) fn turn_until(
    transport: &dyn Transport, spec: &V, call: Turn<'_>, cancel: &AtomicBool, deadline: Instant,
) -> Result<V, String> {
    let limit = deadline.min(Instant::now() + TIMEOUT);
    check_active(cancel, limit)?;
    let request = call.prepare(spec)?;
    check_active(cancel, limit)?;
    let output = transport.dispatch_until(&request.prompt, &request.options, cancel, limit)?;
    check_active(cancel, limit)?;
    if output.len() > WIRE - PROMPT {
        return Err("fixture output overflow".into());
    }
    let wire = parse(std::str::from_utf8(&output).map_err(|_| "invalid fixture UTF-8")?)?;
    let expected = request.wire(spec, &wire["decision"])?;
    if output.as_slice() != expected.to_string().as_bytes() {
        return Err("unexpected fixture wire".into());
    }
    let receipt = call.receipt(&request, &expected);
    validate_receipt(spec, &receipt, call.action_id, call.session, call.context,
                     call.scenario, call.retry_of)?;
    check_active(cancel, limit)?;
    Ok(receipt)
}

pub fn turn(
    strategy: &str, action_id: &str, session: &str, context: &V,
    scenario: Option<&str>, retry_of: Option<&str>,
) -> Result<V, String> {
    let call = Turn { action_id, session, context, scenario, retry_of };
    turn_with(&Fixture, &identity(strategy)?, call, &AtomicBool::new(false))
}

/// Empty private working directory. The trusted child never creates files.
struct PrivateDir(PathBuf);

impl PrivateDir {
    fn create() -> Result<Self, String> {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let tick = SystemTime::now().duration_since(UNIX_EPOCH).map_err(|_| "invalid clock")?;
        let name = format!(
            "bd-turn-{}-{}-{}", std::process::id(), tick.as_nanos(), NEXT.fetch_add(1, Ordering::Relaxed)
        );
        let path = std::env::temp_dir().canonicalize().map_err(io_error)?.join(name);
        DirBuilder::new().mode(0o700).create(&path).map_err(io_error)?;
        Ok(Self(path))
    }
}

impl Drop for PrivateDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir(&self.0);
    }
}

fn exchange(
    command: &mut Command, prompt: &[u8], cancel: &AtomicBool, deadline: Instant,
) -> Result<Vec<u8>, String> {
    crate::worker::exchange(command, prompt, cancel, deadline, WIRE - PROMPT)
}

pub(crate) fn fixture_executable() -> Result<PathBuf, String> {
    let exe = std::env::current_exe().map_err(io_error)?.canonicalize().map_err(io_error)?;
    if exe.file_name().and_then(|name| name.to_str()) != Some("bd-rust") {
        return Err("fixture transport requires bd-rust or an explicitly pinned test double".into());
    }
    Ok(exe)
}

impl Transport for Fixture {
    fn dispatch(&self, prompt: &str, options: &V, cancel: &AtomicBool) -> Result<Vec<u8>, String> {
        self.dispatch_until(prompt, options, cancel, Instant::now() + TIMEOUT)
    }

    fn dispatch_until(&self, prompt: &str, options: &V, cancel: &AtomicBool,
                      deadline: Instant) -> Result<Vec<u8>, String> {
        let deadline = deadline.min(Instant::now() + TIMEOUT);
        check_active(cancel, deadline)?;
        bounded(options, 1024)?;
        let args = options.to_string();
        validate_options(&args)?;
        if prompt.is_empty() || prompt.len() > PROMPT {
            return Err("invalid prompt length".into());
        }
        // A library host must supply its own in-memory double. Only re-enter
        // the trusted, locally built CLI, never an arbitrary parent program.
        let exe = fixture_executable()?;
        check_active(cancel, deadline)?;
        let dir = PrivateDir::create()?;
        let mut command = Command::new(exe);
        command.arg("_fixture").arg(args).current_dir(&dir.0).env_clear()
            .env("HOME", &dir.0).env("TMPDIR", &dir.0);
        exchange(&mut command, prompt.as_bytes(), cancel, deadline)
    }
}

fn validate_options(raw: &str) -> Result<(V, V), String> {
    if raw.len() > 1024 {
        return Err("oversized fixture options".into());
    }
    let options = parse(raw)?;
    let spec = identity(options["strategy"].as_str().ok_or("missing strategy")?)?;
    let hash = options["request_sha256"].as_str().ok_or("missing fixture pin")?;
    if options.as_object().map(|v| v.len()) != Some(4)
        || options.to_string() != raw
        || options["settings"] != settings()
        || !(options.get("fault") == Some(&V::Null)
            || options["fault"].as_str().is_some_and(|f| FAULTS.contains(&f)))
        || hash.len() != 64
        || !hash.bytes().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
        || hash.bytes().all(|c| c == b'0')
    {
        return Err("invalid fixture options".into());
    }
    Ok((spec, options))
}

fn fixture_reply(raw: &str, prompt: String) -> Result<V, String> {
    let (spec, options) = validate_options(raw)?;
    if prompt.is_empty() || prompt.len() > PROMPT {
        return Err("invalid fixture context size".into());
    }
    let context = parse(&prompt)?;
    if context["turn"].as_u64().is_none() || prompt != context.to_string() {
        return Err("invalid fixture conversation".into());
    }
    let request = Request { options, prompt };
    let decision = match request.fault() {
        Some("crash") => return Err("simulated fixture crash".into()),
        Some("retry") => V::Null,
        Some("abstain") => obj([
            ("op", "abstain".into()),
            ("refs", V::Array(vec![])),
            ("reason", "fixture".into()),
        ]),
        _ => policy::fixture(&context, spec["strategy"].as_str().ok_or("missing strategy")?)?,
    };
    let mut wire = request.wire(&spec, &decision)?;
    match request.fault() {
        Some("alias") => wire["observed"]["settings"]["revision"] = "gpt-6.3-astra".into(),
        Some("fallback") => wire["observed"]["settings"]["fallback"] = true.into(),
        Some("malformed") => wire["usage"]["reasoning_tokens"] = true.into(),
        Some("unknown") => wire["usage"] = V::Null,
        _ => {}
    }
    Ok(wire)
}

/// Private CLI mode. No externally supplied path, executable or model option.
pub fn fixture_main(options: &str) -> Result<(), String> {
    let mut prompt = String::new();
    io::stdin().take((PROMPT + 1) as u64).read_to_string(&mut prompt).map_err(io_error)?;
    let wire = fixture_reply(options, prompt)?;
    io::stdout().write_all(wire.to_string().as_bytes()).map_err(io_error)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;

    fn view() -> V {
        parse(r#"{"turn":0,"remaining":10,"field":{"bounds":[-12,12]},"operations":{"raw":{}},"observations":[],"project":null}"#).unwrap()
    }

    fn call(context: &V) -> Turn<'_> {
        Turn { action_id: "first", session: "session", context, scenario: None, retry_of: None }
    }

    /// Substitute only the byte channel. Keep the same parser and pin checks.
    struct Double<'a>(&'a Cell<usize>, fn(&mut V));

    impl Transport for Double<'_> {
        fn dispatch(&self, prompt: &str, options: &V, _: &AtomicBool) -> Result<Vec<u8>, String> {
            self.0.set(self.0.get() + 1);
            let mut wire = fixture_reply(&options.to_string(), prompt.to_owned())?;
            (self.1)(&mut wire);
            Ok(wire.to_string().into_bytes())
        }
    }

    fn run(spec: &V, turn: Turn<'_>) -> Result<V, String> {
        turn_with(&Double(&Cell::new(0), |_| {}), spec, turn, &AtomicBool::new(false))
    }

    fn verify(spec: &V, result: &V, turn: Turn<'_>) -> Result<(), String> {
        validate_receipt(spec, result, turn.action_id, turn.session, turn.context,
                         turn.scenario, turn.retry_of)
    }

    #[test]
    fn both_policies_match_independently_counted_canonical_json_lengths() {
        let context = view();
        assert_eq!(context.to_string().len(), 110);
        for (strategy, stride, count) in [("survey", 3, 862), ("partition", 1, 864)] {
            let spec = identity(strategy).unwrap();
            let first = run(&spec, call(&context)).unwrap();
            assert_eq!(first["decision"]["stride"], V::Int(stride));
            assert_eq!(first["bytes"], V::Int(count));
            assert_eq!(first["tokens"], V::Int(4));
            assert_eq!(first["cost"], V::Int(2));
            let mut next = context.clone();
            next["turn"] = 1.into();
            next["observations"] = parse(r#"[{"stride":1,"samples":[
                {"dx":-4,"flux":1,"uncertainty":1},
                {"dx":-3,"flux":9,"uncertainty":1},
                {"dx":-2,"flux":1,"uncertainty":1}
            ]}]"#).unwrap();
            let second = run(&spec, Turn { action_id: "next", ..call(&next) }).unwrap();
            assert_eq!(second["decision"]["value"], V::Int(-3));
            assert_ne!(first["transport"]["observed"]["context_sha256"],
                       second["transport"]["observed"]["context_sha256"]);
        }
    }

    #[test]
    fn exact_context_limit_and_oversized_answer() {
        let spec = identity("survey").unwrap();
        let mut context = view();
        context["brief"] = "".into();
        let padding = PROMPT - context.to_string().len();
        context["brief"] = "a".repeat(padding).into();
        let mut receipt = run(&spec, call(&context)).unwrap();
        assert_eq!(receipt["transport"]["usage"]["input_tokens"], V::Int(512));
        assert_eq!(receipt["cost"], V::Int(4));
        receipt["decision"]["extra"] = "a".repeat(ANSWER).into();
        assert!(verify(&spec, &receipt, call(&context)).is_err());
        context["brief"] = "a".repeat(padding + 1).into();
        assert!(call(&context).prepare(&spec).is_err());
        context["brief"] = "☁".repeat(6000).into();
        assert!(call(&context).prepare(&spec).is_err());
        for bad in [V::Bool(true), V::Int(-1), V::Float(1.0), V::Null] {
            let mut context = view();
            context["turn"] = bad;
            assert!(call(&context).prepare(&spec).is_err());
        }
    }

    #[test]
    fn library_rejects_nonfinite_or_deep_values_before_serialization() {
        let spec = identity("survey").unwrap();
        let context = view();
        let mut result = run(&spec, call(&context)).unwrap();
        let mut deep = V::Null;
        for _ in 0..70 {
            deep = V::Array(vec![deep]);
        }
        for bad in [V::Float(f64::NAN), V::Float(f64::INFINITY), deep] {
            let mut invalid = context.clone();
            invalid["brief"] = bad.clone();
            assert!(call(&invalid).prepare(&spec).is_err());
            result["decision"]["extra"] = bad.clone();
            assert!(verify(&spec, &result, call(&context)).is_err());
            assert!(Fixture.dispatch("{}", &bad, &AtomicBool::new(false)).is_err());
        }
    }

    #[test]
    fn controller_owns_timeout_even_when_a_double_ignores_it() {
        struct Late(Cell<usize>);
        impl Transport for Late {
            fn dispatch(&self, _: &str, _: &V, _: &AtomicBool) -> Result<Vec<u8>, String> {
                panic!("expected bounded dispatch")
            }
            fn dispatch_until(&self, prompt: &str, options: &V, _: &AtomicBool,
                              deadline: Instant) -> Result<Vec<u8>, String> {
                self.0.set(self.0.get() + 1);
                let answer = fixture_reply(&options.to_string(), prompt.to_owned())?;
                thread::sleep(deadline.saturating_duration_since(Instant::now()));
                Ok(answer.to_string().into_bytes())
            }
        }
        let late = Late(Cell::new(0));
        let spec = identity("survey").unwrap();
        let context = view();
        let cancel = AtomicBool::new(false);
        let deadline = Instant::now();
        assert!(turn_until(&late, &spec, call(&context), &cancel, deadline).is_err());
        assert_eq!(late.0.get(), 0);
        let deadline = Instant::now() + Duration::from_millis(250);
        assert_eq!(turn_until(&late, &spec, call(&context), &cancel, deadline).unwrap_err(),
                   "fixture timeout");
        assert_eq!(late.0.get(), 1);
    }

    #[test]
    fn retry_has_distinct_pin_same_context_and_two_bills() {
        let spec = identity("survey").unwrap();
        let context = view();
        let first = Turn { scenario: Some("retry"), ..call(&context) };
        let retry = Turn { action_id: "second", retry_of: Some("first"), ..first };
        let billed = run(&spec, first).unwrap();
        let ok = run(&spec, retry).unwrap();
        assert_eq!(billed["bytes"], V::Int(828));
        assert_eq!(billed["status"], V::from("transient"));
        assert!(billed["decision"].is_null());
        assert_eq!(ok["status"], V::from("ok"));
        assert_eq!(billed["cost"], V::Int(2));
        assert_eq!(ok["cost"], V::Int(2));
        let one = &billed["transport"]["observed"];
        let two = &ok["transport"]["observed"];
        assert_eq!(one["context_sha256"], two["context_sha256"]);
        assert_ne!(one["request_sha256"], two["request_sha256"]);
        for _ in 0..2 {
            verify(&spec, &billed, first).unwrap();
            verify(&spec, &ok, retry).unwrap();
        }
        for prior in [None, Some("second"), Some("other")] {
            assert!(verify(&spec, &ok, Turn { retry_of: prior, ..retry }).is_err());
        }
        let mut advanced = context.clone();
        advanced["turn"] = 1.into();
        assert!(Turn { context: &advanced, ..retry }.prepare(&spec).is_err());
        assert!(Turn { scenario: None, ..retry }.prepare(&spec).is_err());
    }

    #[test]
    fn cancellation_bad_scope_and_changed_settings_never_dispatch() {
        let spec = identity("survey").unwrap();
        let context = view();
        let calls = Cell::new(0);
        let t = Double(&calls, |_| {});
        let cancel = AtomicBool::new(true);
        assert!(turn_with(&t, &spec, call(&context), &cancel).is_err());
        cancel.store(false, Ordering::Release);
        for id in ["", "-a", "trial/id", "a b", "$(touch)", &"a".repeat(257)] {
            assert!(turn_with(&t, &spec, Turn { session: id, ..call(&context) }, &cancel).is_err());
        }
        for (key, value) in [
            ("revision", "gpt-6.3-astra".into()), ("provider", "other".into()),
            ("tier", "flex".into()), ("fallback", true.into()), ("effort", "low".into()),
            ("context_window", 1024.into()), ("sampling", V::Null), ("unobservable", V::Null),
        ] {
            let mut fake = spec.clone();
            fake["settings"][key] = value;
            assert!(turn_with(&t, &fake, call(&context), &cancel).is_err());
        }
        assert_eq!(calls.get(), 0);
    }

    #[test]
    fn malformed_or_untrusted_replies_are_never_implicitly_retried() {
        let context = view();
        let spec = identity("survey").unwrap();
        let calls = Cell::new(0);
        let cancel = AtomicBool::new(false);
        for fault in ["crash", "alias", "fallback", "malformed", "unknown"] {
            let before = calls.get();
            let req = Turn { scenario: Some(fault), ..call(&context) };
            assert!(turn_with(&Double(&calls, |_| {}), &spec, req, &cancel).is_err());
            assert_eq!(calls.get(), before + 1);
        }
        let tamper: [fn(&mut V); 10] = [
            |w| w["observed"]["settings"]["fallback"] = true.into(),
            |w| w["observed"]["settings"]["sampling"]["top_p"] = 1.into(),
            |w| w["observed"]["settings"]["revision"] = "gpt-6.3-astra".into(),
            |w| w["observed"]["request_sha256"] = "a".repeat(64).into(),
            |w| w["usage"]["cached_tokens"] = false.into(),
            |w| w["usage"]["reasoning_tokens"] = 1.into(),
            |w| w["cost"] = 2.0.into(),
            |w| w["tokens"] = 0.into(),
            |w| w["extra"] = V::Null,
            |w| w["usage"] = V::Null,
        ];
        for alter in tamper {
            let before = calls.get();
            assert!(turn_with(&Double(&calls, alter), &spec, call(&context), &cancel).is_err());
            assert_eq!(calls.get(), before + 1);
        }
    }

    #[test]
    fn unframed_and_ambiguous_replies_do_not_create_receipts() {
        struct Bytes(Vec<u8>);
        impl Transport for Bytes {
            fn dispatch(&self, _: &str, _: &V, _: &AtomicBool) -> Result<Vec<u8>, String> {
                Ok(self.0.clone())
            }
        }
        let context = view();
        let spec = identity("survey").unwrap();
        let req = call(&context).prepare(&spec).unwrap();
        let mut valid = fixture_reply(&req.options.to_string(), req.prompt)
            .unwrap().to_string().into_bytes();
        valid.push(b'\n');
        for reply in [
            vec![0xff], vec![b'x'; WIRE - PROMPT + 1], valid, b"{}{}".to_vec(),
            br#"{"decision":null,"decision":{}}"#.to_vec(),
        ] {
            assert!(turn_with(&Bytes(reply), &spec, call(&context), &AtomicBool::new(false)).is_err());
        }
    }

    #[test]
    fn replay_checks_scope_and_original_decision() {
        let context = view();
        let spec = identity("partition").unwrap();
        let request = call(&context);
        let result = run(&spec, request).unwrap();
        verify(&spec, &result, request).unwrap();
        for wrong in [
            Turn { session: "another", ..request },
            Turn { action_id: "next", ..request },
            Turn { scenario: Some("abstain"), ..request },
        ] {
            assert!(verify(&spec, &result, wrong).is_err());
        }
        assert!(verify(&identity("survey").unwrap(), &result, request).is_err());
        let mut changed = result.clone();
        changed["decision"]["start"] = (-11).into();
        assert!(verify(&spec, &changed, request).is_err());
        let mut drift = result.clone();
        drift["transport"]["observed"]["policy_sha256"] = "b".repeat(64).into();
        assert!(verify(&spec, &drift, request).is_err());
        let mut changed = result.clone();
        changed["bytes"] = V::Float(864.0);
        assert!(verify(&spec, &changed, request).is_err());
    }

    #[test]
    fn options_are_closed_and_disposable_homes_are_distinct() {
        let context = view();
        let request = call(&context).prepare(&identity("survey").unwrap()).unwrap();
        let mut options = request.options;
        validate_options(&options.to_string()).unwrap();
        assert!(!options.to_string().contains("session"));
        assert!(!options.to_string().contains("operations"));
        options["command"] = "arbitrary".into();
        assert!(validate_options(&options.to_string()).is_err());
        let first = PrivateDir::create().unwrap();
        let second = PrivateDir::create().unwrap();
        assert_ne!(first.0, second.0);
        let path = first.0.clone();
        drop(first);
        assert!(!path.exists());
    }

    // A fixed test-harness child exercises pipe/timeout behavior without a
    // shell, another program, credentials or a cargo-built CLI on PATH.
    #[test]
    fn pipe_probe() {
        let Ok(mode) = std::env::var("BD_TEST_PIPE_PROBE") else { return };
        match mode.as_str() {
            "fill" => {
                let mut bytes = Vec::new();
                io::stdin().read_to_end(&mut bytes).unwrap();
                assert_eq!(bytes, vec![b'x'; PROMPT]);
                io::stdout().write_all(&vec![b'y'; 20000]).unwrap();
            }
            "overflow" => io::stdout().write_all(&vec![b'y'; WIRE]).unwrap(),
            "overflow_stall" => {
                // Keep both ends open after exceeding the bound. The reader
                // must signal overflow independently of process termination.
                let _ = io::stdout().write_all(&vec![b'y'; WIRE]);
                let _ = io::stdout().flush();
                thread::sleep(Duration::from_secs(10));
            }
            "hold" => {
                let guard = fs::File::create("alive").unwrap();
                guard.lock().unwrap();
                let mut prefix = [0; 127];
                io::stdin().read_exact(&mut prefix).unwrap();
                assert_eq!(prefix, [b'x'; 127]);
                io::stdout().write_all(b"partial").unwrap();
                io::stdout().flush().unwrap();
                fs::write("started", b"").unwrap();
                thread::sleep(Duration::from_secs(10));
            }
            "stall" => thread::sleep(Duration::from_secs(10)),
            _ => panic!("unexpected test mode"),
        }
    }

    #[test]
    fn cancel_during_partial_exchange_reaps_child_and_removes_home() {
        let dir = PrivateDir::create().unwrap();
        let home = dir.0.clone();
        let cancel = AtomicBool::new(false);
        let deadline = Instant::now() + TIMEOUT;
        let mut command = Command::new(std::env::current_exe().unwrap());
        command.args(["--exact", "transport::tests::pipe_probe", "--nocapture"])
            .env_clear().env("BD_TEST_PIPE_PROBE", "hold").current_dir(&home);
        thread::scope(|scope| {
            let interrupted = scope.spawn(|| {
                while !home.join("started").exists() {
                    assert!(Instant::now() < deadline, "child did not start");
                    thread::sleep(Duration::from_millis(1));
                }
                let guard = fs::File::open(home.join("alive")).unwrap();
                assert!(matches!(guard.try_lock(), Err(fs::TryLockError::WouldBlock)));
                cancel.store(true, Ordering::Release);
                guard
            });
            let result = exchange(&mut command, &vec![b'x'; PROMPT], &cancel, deadline);
            assert_eq!(result.unwrap_err(), "fixture cancelled");
            interrupted.join().unwrap().try_lock().unwrap();
        });
        fs::remove_file(home.join("alive")).unwrap();
        fs::remove_file(home.join("started")).unwrap();
        drop(dir);
        assert!(!home.exists());
    }

    #[test]
    fn pipe_backpressure_timeout_and_output_ceiling() {
        let cancel = AtomicBool::new(false);
        let run = |mode: &str, timeout| {
            let dir = PrivateDir::create().unwrap();
            let mut child = Command::new(std::env::current_exe().unwrap());
            child.args(["--exact", "transport::tests::pipe_probe", "--nocapture"])
                .env_clear().env("BD_TEST_PIPE_PROBE", mode).current_dir(&dir.0);
            exchange(&mut child, &vec![b'x'; PROMPT], &cancel, Instant::now() + timeout)
        };
        let response = run("fill", TIMEOUT).unwrap();
        assert!(response.len() >= 20000);
        assert!(run("overflow", TIMEOUT).is_err());
        assert_eq!(run("overflow_stall", TIMEOUT).unwrap_err(), "fixture output overflow");
        assert_eq!(run("stall", Duration::from_millis(50)).unwrap_err(), "fixture timeout");
        thread::scope(|scope| {
            scope.spawn(|| {
                thread::sleep(Duration::from_millis(50));
                cancel.store(true, Ordering::Release);
            });
            assert_eq!(run("stall", TIMEOUT).unwrap_err(), "fixture cancelled");
        });
    }
}
