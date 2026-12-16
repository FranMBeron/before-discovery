//! Exercise the public registry, fake participants and the private C extension
//! together. All signals are invented here. No provider or bridge is needed.
use discovery::json::{arr, digest, obj, parse, Value as V};
use discovery::memory::Memory;
use discovery::policy::{fixture, operations, validate, MAX_STEPS};

#[test]
fn stopping_reasons_use_the_python_nonblank_utf8_rule() {
    for arm in ["A", "B", "C"] {
        for op in ["stop", "abstain"] {
            let mut decision = obj([("op", op.into()), ("refs", arr([])), ("reason", V::Null)]);
            for text in ["\u{001c}", "\u{001d}", "\u{001e}", "\u{001f}", "\t\u{2002}\n"] {
                decision["reason"] = text.into();
                assert!(validate(arm, &decision, &[]).is_err(), "{arm} {op} {text:?}");
            }
            decision["reason"] = "é".repeat(128).into();
            assert!(validate(arm, &decision, &[]).is_ok());
            decision["reason"] = "é".repeat(129).into();
            assert!(validate(arm, &decision, &[]).is_err());
        }
    }
}

fn view(arm: &str) -> V {
    let mut view = parse(r#"{
        "field":{"bounds":[-12,12]}, "observations":[], "remaining":4,
        "project":{"passed":true}
    }"#).unwrap();
    view["operations"] = operations(arm).unwrap();
    if arm == "C" {
        view["memory"] = Memory::new("toy", &"a".repeat(64)).unwrap().context(4).unwrap();
    }
    view
}

#[test]
fn only_c_gets_a_plan_and_the_tool_sees_the_same_grid_as_b() {
    for strategy in ["survey", "partition"] {
        let raw = fixture(&view("A"), strategy).unwrap();
        let stack = fixture(&view("B"), strategy).unwrap();
        let planned = fixture(&view("C"), strategy).unwrap();
        assert_eq!(raw["op"].as_str(), Some("raw"));
        assert_eq!(stack["op"].as_str(), Some("stack"));
        assert!(validate("A", &raw, &[]).is_ok());
        assert!(validate("A", &stack, &[]).is_err());
        assert!(validate("B", &stack, &[]).is_ok());
        assert!(validate("C", &stack, &[]).is_err());
        for arm in ["A", "B"] {
            assert!(validate(arm, &planned, &[]).is_err());
        }
        let tool = validate("C", &planned, &[]).unwrap().measurement().unwrap();
        assert_eq!(tool, stack);
        let mut c_raw = planned;
        c_raw["op"] = "raw".into();
        assert_eq!(validate("C", &c_raw, &[]).unwrap().measurement(), Some(raw));
        assert!(validate("A", &c_raw, &[]).is_err());
        assert!(validate("B", &c_raw, &[]).is_err());
    }
}

// Only uncertainty changes. The same sample is present in both first scans.
fn followup(strategy: &str, uncertainty: f64, remaining: usize) -> V {
    let mut v = view("C");
    let first = fixture(&v, strategy).unwrap();
    let mut scan = validate("C", &first, &[]).unwrap().measurement().unwrap();
    scan.as_object_mut().unwrap().remove("op");
    scan["input_sha256"] = "a".repeat(64).into();
    let step = scan["stride"].as_u64().unwrap() as usize;
    let grid = scan["start"].as_i64().unwrap()..=scan["stop"].as_i64().unwrap();
    scan["samples"] = arr(grid.step_by(step).map(|dx| obj([
        ("dx", dx.into()), ("count", 5.into()), ("uncertainty", uncertainty.into()),
        ("flux", if dx == -6 { 30.0.into() } else { 0.0.into() }),
    ])));
    let mut m = Memory::new("toy", &"a".repeat(64)).unwrap();
    m.advance_scoped("toy", 0, &first, Some(&scan)).unwrap();
    v["memory"] = m.context(remaining).unwrap();
    v["remaining"] = remaining.into();
    v["observations"] = arr([scan.clone()]);
    let next = fixture(&v, strategy).unwrap();
    let action = validate("C", &next, std::slice::from_ref(&scan)).unwrap();
    let refs = if action.kind() == "tool" { &next["plan"]["refs"] } else { &next["refs"] };
    assert_eq!(*refs, arr([digest(&scan).into()]));
    m.validate(&next).unwrap();
    if next["op"].as_str() == Some("abandon") {
        for arm in ["A", "B"] {
            assert!(validate(arm, &next, std::slice::from_ref(&scan)).is_err());
        }
    }
    next
}

#[test]
fn both_strategies_react_to_uncertainty_and_preserve_room_to_report() {
    let resolved = followup("partition", 1.0, 3);
    assert_eq!(resolved["value"].as_i64(), Some(-6));
    let empty = followup("survey", 10.0, 3);
    assert_eq!(empty["op"].as_str(), Some("submit"));
    assert!(empty["value"].is_null());
    assert_eq!(followup("survey", 1.0, 3)["op"].as_str(), Some("stack"));
    assert_eq!(followup("survey", 1.0, 1)["op"].as_str(), Some("abstain"));
    for (remaining, expected) in [(3, "abandon"), (2, "stack"), (1, "abstain")] {
        let action = followup("partition", 10.0, remaining);
        assert_eq!(action["op"].as_str(), Some(expected));
        if remaining == 2 {
            assert_eq!(action["start"].as_i64(), Some(1));
            assert!(!action["plan"]["revises"].is_null());
        }
    }
}

#[test]
fn both_strategies_reject_overlong_histories_and_turn_allowances() {
    for strategy in ["survey", "partition"] {
        let mut v = view("C");
        v["remaining"] = MAX_STEPS.into();
        assert!(fixture(&v, strategy).is_ok());
        for allowance in [V::Int(-1), V::Bool(true), V::Float(1.0), (MAX_STEPS + 1).into()] {
            v["remaining"] = allowance;
            assert!(fixture(&v, strategy).is_err());
        }
        v["remaining"] = 1.into();
        assert_eq!(fixture(&v, strategy).unwrap()["op"].as_str(), Some("stop"));
        let mut scan = parse(r#"{
            "start":0, "stop":0, "stride":1,
            "samples":[{"dx":0,"flux":2,"uncertainty":1,"count":5}]
        }"#).unwrap();
        scan["input_sha256"] = "a".repeat(64).into();
        v["observations"] = vec![scan.clone(); MAX_STEPS].into();
        assert!(fixture(&v, strategy).is_ok());
        v["observations"].as_array_mut().unwrap().push(scan);
        assert!(fixture(&v, strategy).is_err());
    }
}

#[test]
fn integer_snr_just_below_six_is_not_a_detection() {
    // Python divides these integers to 5.999999999999999. Casting both to
    // binary64 before division would promote this noise sample to a detection.
    let mut v = view("B");
    v["field"]["bounds"] = arr([0.into(), 0.into()]);
    v["observations"] = parse(r#"[{"start":0,"stop":0,"stride":1,"samples":[
        {"dx":0,"flux":54043195528445953,"uncertainty":9007199254740993,"count":5}
    ]}]"#).unwrap();
    for strategy in ["survey", "partition"] {
        let result = fixture(&v, strategy).unwrap();
        assert_eq!(result["op"].as_str(), Some("submit"));
        assert!(result["value"].is_null());
    }
}

#[test]
fn distinct_credible_integer_fluxes_are_not_tied_by_rounding() {
    let mut v = view("B");
    v["field"]["bounds"] = arr([0.into(), 1.into()]);
    v["observations"] = parse(r#"[{"start":0,"stop":1,"stride":1,"samples":[
        {"dx":0,"flux":9007199254740992.0,"uncertainty":1,"count":5},
        {"dx":1,"flux":9007199254740993,"uncertainty":1,"count":5}
    ]}]"#).unwrap();
    for strategy in ["survey", "partition"] {
        assert_eq!(fixture(&v, strategy).unwrap()["value"].as_i64(), Some(1));
    }
}
