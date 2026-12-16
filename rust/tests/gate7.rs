//! Independent observer checks with generated deliveries and a disposable
//! channel that captures only the first public request of each assignment.
use discovery::budget::limits;
use discovery::experiment::{freeze, report, row, schedule, Observation};
use discovery::json::{arr, digest, obj, parse, sha256, Value as V};
use discovery::{execute, prepare_with, transport::Transport, Controls, Mode};
use std::cell::RefCell;
use std::collections::BTreeSet;
use std::fs;
use std::os::unix::fs::MetadataExt;
use std::path::PathBuf;
use std::sync::atomic::AtomicBool;

fn jobs() -> Vec<V> {
    let scenes: Vec<_> = (0..6).map(|i| {
        let input = digest(&V::Int(i));
        obj([
            ("input_sha256", input.clone().into()),
            ("truth", obj([("input_sha256", input.into())])),
        ])
    }).collect();
    schedule(7, false, &"7".repeat(32), &scenes).unwrap()
}

fn empty_account() -> V {
    obj([
        ("claims", 0.into()), ("attempts", 0.into()), ("receipts", 0.into()),
        ("total_tokens", 0.into()), ("total_cost", 0.into()), ("outstanding", V::Null),
        ("observed_usage", obj(["input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens"]
            .map(|name| (name, 0.into())))),
    ])
}

fn success(job: &V) -> V {
    let mut trial = job.clone();
    trial["observed"] = limits();
    trial["pending"] = false.into();
    trial["interventions"] = 0.into();
    trial["time_to_valid"] = 1.into();
    trial["verdict"] = obj([("passed", true.into()), ("replay_success", true.into())]);
    trial["success"] = true.into();
    trial
}

#[test]
fn mixed_numbers_cannot_hide_excess_cost_or_late_delivery() {
    const CAP: i64 = 1 << 53;
    let jobs = jobs();
    let mut caps = limits();
    caps["cost"] = V::Float(CAP as f64);
    caps["wall_seconds"] = V::Float(CAP as f64);
    let plan = freeze(&jobs, &caps).unwrap();
    let mut trial = success(&jobs[0]);
    trial["observed"]["cost"] = (CAP + 1).into();
    let result = report(&plan, &[trial.clone()]).unwrap();
    assert_eq!(result["trials"][0]["reason"], V::from("over_limit"));
    trial["observed"]["cost"] = CAP.into();
    trial["observed"]["wall_seconds"] = caps["wall_seconds"].clone();
    trial["time_to_valid"] = CAP.into();
    let result = report(&plan, &[trial.clone()]).unwrap();
    assert_eq!(result["trials"][0]["success"], V::Bool(true));
    trial["time_to_valid"] = (CAP + 1).into();
    assert!(report(&plan, &[trial.clone()]).is_err());
    trial["time_to_valid"] = V::Null;
    trial["censored_at"] = (CAP + 1).into();
    assert!(report(&plan, &[trial.clone()]).is_err());

    // The shortest JSON decimal, rather than the binary significand,
    // determines the observer's exact comparison (observer.exact).
    caps["wall_seconds"] = V::Float(1.0000000000000001e18);
    let plan = freeze(&jobs, &caps).unwrap();
    trial["observed"]["wall_seconds"] = 1_000_000_000_000_000_101i64.into();
    trial["time_to_valid"] = 1.into();
    trial["censored_at"] = V::Null;
    let result = report(&plan, &[trial]).unwrap();
    assert_eq!(result["trials"][0]["reason"], V::from("over_limit"));
}

#[test]
fn assignment_and_trial_reject_tool_or_key_substitution() {
    let mut jobs = jobs();
    let plan = freeze(&jobs, &limits()).unwrap();
    for job in &jobs[..3] {
        let mut trial = success(job);
        trial["tools"] = (!trial["tools"].as_bool().unwrap()).into();
        assert!(report(&plan, &[trial]).is_err());
    }
    jobs[0]["truth_sha256"] = jobs[4]["truth_sha256"].clone();
    assert!(freeze(&jobs, &limits()).is_err());
}

#[test]
fn one_charge_cannot_conceal_another_turns_invalid_subset() {
    let jobs = jobs();
    let usage = |input: i64, output: i64, cache: i64, reasoning: i64| obj([
        ("input_tokens", input.into()), ("output_tokens", output.into()),
        ("cached_tokens", cache.into()), ("reasoning_tokens", reasoning.into()),
    ]);
    let grant = |action: &str, tokens: V| obj([
        ("stage", "settled".into()),
        ("request", obj([("kind", "provider".into()), ("action", action.into())])),
        ("receipt", obj([("result", obj([
            ("cost", 1.into()), ("transport", obj([("usage", tokens)])),
        ]))])),
    ]);
    let account = obj([
        ("claims", 2.into()), ("attempts", 2.into()), ("receipts", 2.into()),
        ("total_tokens", 8.into()), ("total_cost", 2.into()), ("outstanding", V::Null),
        ("observed_usage", usage(4, 4, 3, 3)),
    ]);
    let outcome = obj([
        ("status", "stopped".into()),
        ("observed", obj([("tokens", 8.into()), ("cost", 2.into())])),
    ]);
    for (cached, reasoning, valid) in [(2, 2, true), (3, 2, false), (2, 3, false)] {
        let records = [
            grant("first", usage(2, 2, cached, reasoning)),
            grant("last", usage(2, 2, 3 - cached, 3 - reasoning)),
        ];
        let view = Observation {
            job: &jobs[0], history: &[], samples: &[], delivered: &V::Null,
            outcome: &outcome, memory: &V::Null, records: &records, accounting: &account,
        };
        assert_eq!(row(view, |_, _| panic!("unexpected scoring")).is_ok(), valid);
    }
}

struct Capture(RefCell<Vec<(V, V)>>);

impl Transport for Capture {
    fn dispatch(&self, request: &str, options: &V, _: &AtomicBool) -> Result<Vec<u8>, String> {
        self.0.borrow_mut().push((parse(request)?, options["settings"].clone()));
        Err("simulated loss after claim".into())
    }
}

struct Scratch(PathBuf);

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn all_six_orders_start_from_equal_private_inputs_with_only_assigned_capabilities() {
    let path = std::env::temp_dir().join(format!("observer-{}", std::process::id()));
    fs::create_dir(&path).unwrap();
    let tmp = Scratch(path);
    let root = tmp.0.join("pilot");
    let capture = Capture(RefCell::new(Vec::new()));
    let cancel = AtomicBool::new(false);
    let mut controls = Controls::new(&cancel)
        .with_fixture(&capture, include_bytes!("gate7.rs")).unwrap();
    controls.trace = true;
    let pin = prepare_with(&root, 37, false, "survey", &controls).unwrap();
    let trace = execute(&root, &pin, Mode::Run, &controls).unwrap();
    let jobs = trace["assignments"].as_array().unwrap();
    let requests = capture.0.borrow();
    assert_eq!(requests.len(), 18);
    assert_eq!(jobs.len(), 18);
    let original = &requests[0].0;
    let mut orders = BTreeSet::new();
    let mut identities = BTreeSet::new();
    let location = |i: usize| root.join("private").join(jobs[i]["session"].as_str().unwrap());
    for (block, triple) in jobs.chunks_exact(3).enumerate() {
        let order = triple.iter().map(|j| j["arm"].as_str().unwrap()).collect::<String>();
        assert!(orders.insert(order));
        for (offset, job) in triple.iter().enumerate() {
            let i = 3 * block + offset;
            let (view, settings) = &requests[i];
            let arm = job["arm"].as_str().unwrap();
            assert_eq!(*settings, requests[0].1);
            for common in ["brief", "turn", "project", "remaining", "observations"] {
                assert_eq!(view[common], original[common]);
            }
            assert_eq!(view["field"], requests[3 * block].0["field"]);
            assert_eq!(view["field"]["input_sha256"], job["input_sha256"]);
            for hidden in ["truth", "seed", "arm", "session", "scenario", "score"] {
                assert!(view.get(hidden).is_none());
            }
            assert_eq!(view.get("memory").is_some(), arm == "C");
            assert_eq!(view["operations"].get("abandon").is_some(), arm == "C");
            assert_eq!(view["operations"]["raw"], original["operations"]["raw"]);
            assert!(!view["operations"]["raw"].is_null());
            assert_eq!(view["operations"].get("stack").is_some(), arm != "A");
            if arm != "A" {
                let b = triple.iter().position(|j| j["arm"].as_str() == Some("B")).unwrap();
                assert_eq!(view["operations"]["stack"], requests[3 * block + b].0["operations"]["stack"]);
            }
            let home = location(i);
            for name in ["home", "scratch", "cache", "raw.fits"] {
                let path = home.join(name);
                let file = fs::symlink_metadata(&path).unwrap();
                assert!(identities.insert((file.dev(), file.ino())));
                if name == "raw.fits" {
                    assert!(file.is_file() && file.permissions().readonly());
                    assert_eq!(job["input_sha256"], V::from(sha256(&fs::read(path).unwrap())));
                } else {
                    assert!(file.is_dir());
                    assert_eq!(fs::read_dir(path).unwrap().count(), 0);
                }
            }
        }
    }
    assert_eq!(orders, BTreeSet::from(["ABC", "ACB", "BAC", "BCA", "CAB", "CBA"].map(String::from)));
    let stats = &trace["report"]["statistics"];
    for arm in ["A", "B", "C"] {
        let summary = &stats["arms"][arm];
        assert_eq!(summary["assigned"], V::Int(6));
        assert_eq!(summary["pending"], V::Int(6));
        assert_eq!(summary["successes"], V::Int(0));
        assert_eq!(summary["observed_cost"], V::Int(0));
        for key in ["total_cost", "cost_per_assigned", "cost_per_success"] {
            assert_eq!(summary[key], V::Null);
        }
    }
    for pair in ["C-B", "B-A", "C-A"] {
        let contrast = &stats["contrasts"][pair];
        assert_eq!(contrast["assigned_pairs"], V::Int(6));
        assert_eq!(contrast["missing_pairs"], V::Int(6));
        assert_eq!(contrast["differences"], arr([0; 6].map(V::Int)));
    }
    drop(requests);
    controls.deny_dispatch = true;
    assert_eq!(execute(&root, &pin, Mode::Verify, &controls).unwrap(), trace);
    // Swapping two empty private caches must still invalidate the workspace.
    let a = location(0).join("cache");
    let b = location(1).join("cache");
    let staged = tmp.0.join("swap");
    fs::rename(&a, &staged).unwrap();
    fs::rename(&b, &a).unwrap();
    fs::rename(&staged, &b).unwrap();
    assert!(execute(&root, &pin, Mode::Verify, &controls).is_err());
    assert_eq!(capture.0.borrow().len(), 18);
}


#[test]
fn scorer_receives_identical_canonical_evidence_across_arms() {
    let jobs = jobs();
    let point = obj([
        ("dx", 1.into()), ("flux", 8.0.into()), ("uncertainty", 1.0.into()), ("count", 4.into()),
    ]);
    let sample = obj([
        ("input_sha256", jobs[0]["input_sha256"].clone()),
        ("start", 1.into()), ("stop", 1.into()), ("stride", 1.into()), ("samples", arr([point])),
    ]);
    let answer = obj([
        ("op", "submit".into()), ("value", 1.into()), ("refs", arr([digest(&sample).into()])),
    ]);
    let outcome = obj([
        ("status", "submitted".into()), ("submission", answer.clone()),
        ("observed", obj([("tokens", 0.into()), ("cost", 0.into())])),
    ]);
    let account = empty_account();
    let private = obj([("hypotheses", arr([])), ("other", "private state".into())]);
    for job in &jobs[..3] {
        let c = job["arm"].as_str() == Some("C");
        let samples = std::slice::from_ref(&sample);
        let view = || Observation {
            job, history: &[], samples, delivered: &V::Null,
            outcome: &outcome, memory: if c { &private } else { &V::Null },
            records: &[], accounting: &account,
        };
        let trial = row(view(), |evidence, submission| {
            assert_eq!(evidence, samples);
            assert_eq!(submission, &answer);
            Ok(obj([("passed", true.into()), ("replay_success", true.into())]))
        }).unwrap();
        assert_eq!(trial["reason"], V::from("failed_calibration"));
        assert!(trial["verified_answer"].is_null());
        let never = |_: &[V], _: &V| -> Result<V, String> { panic!("crossed blind boundary") };
        if !c {
            assert!(row(Observation { memory: &private, ..view() }, never).is_err());
        }
        let mut leaked = sample.clone();
        leaked["samples"].as_array_mut().unwrap()[0]["route"] = "stack".into();
        assert!(row(Observation { samples: &[leaked], ..view() }, never).is_err());
    }
}

#[test]
fn decimal_cost_ratios_round_once_after_division() {
    let jobs = jobs();
    let plan = freeze(&jobs, &limits()).unwrap();
    let mut rows = jobs.iter().map(|job| {
        let mut trial = success(job);
        trial["observed"]["cost"] = V::Float(0.1);
        trial
    }).collect::<Vec<_>>();
    let result = report(&plan, &rows).unwrap();
    let arm = &result["statistics"]["arms"]["B"];
    assert_eq!(arm["observed_cost"], V::Float(0.6));
    assert_eq!(arm["cost_per_assigned"], V::Float(0.1));
    assert_eq!(arm["cost_per_success"], V::Float(0.1));
    for trial in &mut rows {
        trial["observed"]["cost"] = V::Float(1e-23);
    }
    let tiny = report(&plan, &rows).unwrap();
    assert_eq!(tiny["statistics"]["arms"]["B"]["cost_per_assigned"], V::Float(1e-23));
}

#[test]
fn nonfinite_library_inputs_fail_before_hashing_or_scoring() {
    let input = digest(&V::Int(3));
    let scene = obj([
        ("input_sha256", input.clone().into()),
        ("truth", obj([("input_sha256", input.into()), ("injected_flux", V::Float(f64::NAN))])),
    ]);
    assert!(schedule(7, false, &"7".repeat(32), &vec![scene; 6]).is_err());

    let jobs = jobs();
    let account = empty_account();
    let outcome = obj([
        ("status", "stopped".into()),
        ("observed", obj([("tokens", 0.into()), ("cost", 0.into()), ("cpu_seconds", V::Float(f64::INFINITY))])),
    ]);
    let view = Observation {
        job: &jobs[0], history: &[], samples: &[], delivered: &V::Null,
        outcome: &outcome, memory: &V::Null, records: &[], accounting: &account,
    };
    assert!(row(view, |_, _| panic!("unexpected scoring")).is_err());
}
