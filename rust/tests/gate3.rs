//! Evidence boundaries on invented measurements and prepare-only campaigns.
use discovery::json::{arr, digest, obj, parse, Value as V};
use discovery::memory::{bounded_view, Memory};
use discovery::{execute, journal, prepare, Controls, Mode};
use std::sync::atomic::AtomicBool;

fn sample(values: &[i64]) -> (V, V) {
    let mut d = parse(r#"{
        "op":"stack", "start":0, "stride":1, "plan":{
            "hypothesis":"Flux prediction",
            "prediction":{"metric":"flux", "statistic":"max", "interval":[0, 10]},
            "max_samples":128, "refs":[], "revises":null, "stopping":"match"
        }
    }"#).unwrap();
    d["stop"] = (values.len() - 1).into();
    let rows = arr(values.iter().enumerate().map(|(dx, &flux)| {
        obj([("dx", dx.into()), ("count", 1.into()), ("uncertainty", 1.into()), ("flux", flux.into())])
    }));
    let e = obj([
        ("input_sha256", "a".repeat(64).into()), ("samples", rows),
        ("start", 0.into()), ("stride", 1.into()), ("stop", d["stop"].clone()),
    ]);
    (d, e)
}

fn fresh() -> Memory {
    Memory::new("local", &"a".repeat(64)).unwrap()
}

#[test]
fn reject_inverted_intervals_before_dispatch() {
    let mut d = sample(&[0]).0;
    let n = 1i64 << 53;
    for (low, high) in [
        ((n + 1).into(), n.into()),
        ((n + 1).into(), (n as f64).into()),
        ((-n as f64).into(), (-n - 1).into()),
        ((i64::MAX as f64).into(), i64::MAX.into()),
    ] {
        d["plan"]["prediction"]["interval"] = arr([low, high]);
        assert!(fresh().validate(&d).is_err(), "{d}");
    }
}

#[test]
fn extrema_and_stops_preserve_adjacent_integers() {
    let n = 1i64 << 53;
    for (stat, sign) in [("max", 1), ("min", -1)] {
        let value = sign * (n + 1);
        let (mut d, e) = sample(&[sign * n, value]);
        let p = &mut d["plan"]["prediction"];
        p["statistic"] = stat.into();
        p["interval"] = arr([((sign * n) as f64).into(), (sign * n).into()]);
        let mut m = fresh();
        m.advance_scoped("local", 0, &d, Some(&e)).unwrap();
        assert_eq!(m.status(), "active");
        assert_eq!(m.state()["hypotheses"][0]["measured"], V::Int(value));
    }
}

#[test]
fn integer_statistics_round_once_after_exact_accumulation() {
    let n = 1i64 << 53;
    for (metric, values, expected) in [
        ("flux", vec![n + 1, -n], 0.5),
        ("flux", vec![n + 1, 0, 0], 3_002_399_751_580_331.0),
        ("flux", vec![i64::MIN; 128], i64::MIN as f64),
        ("flux", vec![i64::MAX; 128], i64::MAX as f64),
        ("snr", vec![n + 1], 3_002_399_751_580_331.0),
    ] {
        let (mut d, mut e) = sample(&values);
        if metric == "snr" {
            e["samples"].as_array_mut().unwrap()[0]["uncertainty"] = 3.into();
        }
        let p = &mut d["plan"]["prediction"];
        p["metric"] = metric.into();
        p["statistic"] = "mean".into();
        p["interval"] = arr([expected.into(), expected.into()]);
        let mut m = fresh();
        m.advance_scoped("local", 0, &d, Some(&e)).unwrap();
        assert_eq!(m.state()["hypotheses"][0]["measured"], V::Float(expected));
        assert_eq!(m.status(), "stopped");
    }
}

#[test]
fn python_whitespace_only_is_not_a_hypothesis() {
    let mut d = sample(&[1]).0;
    d["plan"]["hypothesis"] = "\u{1c}\u{1d}\u{1e}\u{1f}".into();
    assert!(fresh().validate(&d).is_err());
}

#[test]
fn only_local_versions_and_original_receipt_digests_resolve() {
    let mut m = fresh();
    let (mut d, e) = sample(&[22]);
    m.advance_scoped("local", 0, &d, Some(&e)).unwrap();
    let initial = m.state();
    let parent = &initial["hypotheses"][0];
    let altered = sample(&[21]).1;
    d["plan"]["revises"] = parent["id"].clone();
    d["plan"]["refs"] = arr([digest(&altered).into()]);
    assert!(m.advance_scoped("local", 1, &d, Some(&altered)).is_err());
    d["plan"]["refs"] = arr([digest(&e).into()]);
    assert!(m.advance_scoped("other", 1, &d, Some(&altered)).is_err());
    assert!(m.advance_scoped("local", 0, &d, Some(&altered)).is_err());
    assert_eq!(m.state(), initial);
    m.advance_scoped("local", 1, &d, Some(&altered)).unwrap();
    let updated = m.state();
    assert_eq!(updated["hypotheses"][0]["status"], V::from("revised"));
    let current = &updated["hypotheses"][1];
    assert_eq!(current["ref"], V::from(digest(&altered)));
    assert!(m.validate(&d).is_err()); // retired version
    d["plan"]["revises"] = current["id"].clone();
    assert!(m.validate(&d).is_err()); // active parent, wrong citation
    d["plan"]["refs"] = arr([current["ref"].clone()]);
    assert!(m.validate(&d).is_ok());
    assert_eq!(m.state(), updated);
}

#[test]
fn every_prompt_cutoff_retains_the_largest_whole_suffix() {
    let rows = [V::from("a"), V::from("🙂\n\u{1c}"), V::from("\"\\")];
    let base = obj([("brief", "é".into())]);
    let candidates: Vec<_> = (0..=rows.len()).map(|i| {
        let mut v = base.clone();
        v["observations"] = arr(rows[i..].iter().cloned());
        v
    }).collect();
    for bytes in 0..=candidates[0].to_string().len() {
        let expected = candidates.iter().find(|v| v.to_string().len() <= bytes);
        assert_eq!(bounded_view(base.clone(), &rows, bytes).ok().as_ref(), expected);
    }
}

#[test]
fn repinning_an_old_interface_source_or_input_cannot_authorize_replay() {
    let root = std::env::temp_dir().join(format!("bd-evidence-{}", std::process::id()));
    let pin = prepare(&root, 101, false, "survey").unwrap();
    let path = root.join("manifest.json");
    let original = journal::read(&path).unwrap();
    assert_eq!(digest(&original), pin);
    let cancel = AtomicBool::new(false);
    let mut controls = Controls::new(&cancel);
    controls.deny_dispatch = true;
    for change in ["schema", "source", "interface", "bridge", "input"] {
        let mut m = original.clone();
        match change {
            "schema" => m["schema"] = "offline-investigation.rust.v0".into(),
            "source" => m["sources"]["memory.rs"] = "0".repeat(64).into(),
            "interface" => m["interfaces"]["C"]["plan"]["max_samples"] = arr([1.into(), 129.into()]),
            "bridge" => m["science"]["bridge"] = "1".repeat(64).into(),
            "input" => m["assignments"].as_array_mut().unwrap()[0]["input_sha256"] = "2".repeat(64).into(),
            _ => unreachable!(),
        }
        journal::atomic_write(&path, &m).unwrap();
        let error = execute(&root, &digest(&m), Mode::Verify, &controls).unwrap_err();
        assert_eq!(error, "frozen implementation or plan drift", "{change}");
    }
    std::fs::remove_dir_all(root).unwrap();
}
