//! Shared proposal grammar and two replaceable, participant-side examples.
//!
//! The controller checks this grammar independently of the examples. It must
//! also replay project edits against the current revision, and for C only,
//! validate the scientific extension against the trial's full memory before
//! dispatch. No participant-supplied string selects a program or a host path.

mod project;
mod fixture;

pub use self::fixture::fixture;
pub use self::project::{project, summary};
use crate::json::{obj, sha256, Value as V};
use std::collections::BTreeSet;
use std::fmt::Write;

type Result<T> = std::result::Result<T, String>;

pub const MAX_STEPS: usize = 16;
const LOW: i64 = -12;
const HIGH: i64 = 12;

pub fn source_hash() -> String {
    sha256(concat!(
        include_str!("policy.rs"),
        include_str!("policy/project.rs"),
        include_str!("policy/fixture.rs"),
    ).as_bytes())
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Route {
    Raw,
    Stack,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Coding {
    Edit,
    Restore(usize),
    Read,
    Test,
}

/// Registered dispatch types. The C-only plan and the closed project
/// documents remain in the original proposal, bound to its grant.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Action {
    Project(Coding),
    Measure { route: Route, start: i64, stop: i64, stride: i64 },
    Submit { value: Option<i64>, refs: Vec<String> },
    Stop { reason: String, refs: Vec<String> },
    Abstain { reason: String, refs: Vec<String> },
    Abandon { hypothesis: String, reason: String, refs: Vec<String> },
}

impl Action {
    pub fn kind(&self) -> &'static str {
        match self {
            Self::Project(_) => "coding",
            Self::Measure { .. } => "tool",
            _ => "control",
        }
    }

    /// The science bridge gets just the route and grid, never C memory.
    pub fn measurement(&self) -> Option<V> {
        match *self {
            Self::Measure { route, start, stop, stride } => Some(obj([
                ("op", match route { Route::Raw => "raw", Route::Stack => "stack" }.into()),
                ("start", start.into()),
                ("stop", stop.into()),
                ("stride", stride.into()),
            ])),
            _ => None,
        }
    }
}

fn fields(value: &V, required: &[&str]) -> Result<()> {
    let object = value.as_object().ok_or("expected object")?;
    if object.len() != required.len() || !required.iter().all(|k| object.contains_key(*k)) {
        return Err("unexpected or missing proposal field".into());
    }
    Ok(())
}

fn integer(v: &V, lo: i64, hi: i64) -> Result<i64> {
    v.as_i64().filter(|n| (lo..=hi).contains(n)).ok_or_else(|| "invalid integer".into())
}

// Python str.strip() also treats the four ASCII information separators
// as whitespace. Use the same test for shared controls and C-only text.
pub(crate) fn valid_text(text: &str) -> bool {
    text.len() <= 256
        && text.chars().any(|c| !c.is_whitespace() && !matches!(c, '\u{1c}'..='\u{1f}'))
}

fn reason(d: &V) -> Result<String> {
    let text = d["reason"].as_str().ok_or("missing reason")?;
    if !valid_text(text) {
        return Err("invalid reason".into());
    }
    Ok(text.into())
}

fn hash(v: &str) -> bool {
    v.len() == 64 && v.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

// In-process clients can construct nonfinite numbers that cannot arrive
// through the JSON wire. Fail before treating them as evidence.
fn reference(sample: &V) -> Result<String> {
    let mut bytes = String::new();
    write!(&mut bytes, "{sample}").map_err(|_| "invalid observation")?;
    Ok(sha256(bytes.as_bytes()))
}

fn citations(d: &V, samples: &[V], required: bool) -> Result<Vec<String>> {
    let refs = d["refs"].as_array().ok_or("expected refs")?;
    if (required && refs.is_empty()) || refs.len() > 64 || refs.len() > samples.len() {
        return Err("invalid citation count".into());
    }
    // Use every settled, independently checked measurement of this trial.
    // Context truncation must never extend or shrink the admissible set.
    let mut available = samples.iter().map(reference).collect::<Result<BTreeSet<_>>>()?;
    let mut result = Vec::with_capacity(refs.len());
    for item in refs {
        let key = item.as_str().ok_or("expected citation hash")?;
        if !available.remove(key) {
            return Err("duplicate or foreign citation".into());
        }
        result.push(key.to_owned());
    }
    Ok(result)
}

/// Shared validation. The caller supplies canonical measurements, never raw
/// pixels or the prompt's (possibly truncated) observation window.
pub fn validate(arm: &str, decision: &V, samples: &[V]) -> Result<Action> {
    if !matches!(arm, "A" | "B" | "C") {
        return Err("unknown arm".into());
    }
    let op = decision["op"].as_str().ok_or("missing operation")?;
    match op {
        "edit" | "restore" | "read" | "test" => {
            Ok(Action::Project(project::validate(decision)?))
        }
        "raw" | "stack" => {
            let route = match (op, arm) {
                ("raw", _) => Route::Raw,
                ("stack", "A") => return Err("stack not assigned".into()),
                _ => Route::Stack,
            };
            if arm == "C" {
                fields(decision, &["op", "start", "stop", "stride", "plan"])?;
                fields(&decision["plan"], &[
                    "hypothesis", "revises", "refs", "stopping", "max_samples", "prediction",
                ])?;
            } else {
                fields(decision, &["op", "start", "stop", "stride"])?;
            }
            let start = integer(&decision["start"], LOW, HIGH)?;
            Ok(Action::Measure {
                route,
                start,
                stop: integer(&decision["stop"], start, HIGH)?,
                stride: integer(&decision["stride"], 1, HIGH - LOW + 1)?,
            })
        }
        "submit" => {
            fields(decision, &["op", "value", "refs"])?;
            let value = if decision["value"].is_null() {
                None
            } else {
                Some(integer(&decision["value"], LOW, HIGH)?)
            };
            Ok(Action::Submit { value, refs: citations(decision, samples, true)? })
        }
        "abandon" if arm == "C" => {
            fields(decision, &["op", "hypothesis", "reason", "refs"])?;
            let id = decision["hypothesis"].as_str().filter(|v| hash(v)).ok_or("invalid parent")?;
            Ok(Action::Abandon {
                hypothesis: id.into(),
                reason: reason(decision)?,
                refs: citations(decision, samples, true)?,
            })
        }
        "stop" | "abstain" => {
            fields(decision, &["op", "reason", "refs"])?;
            let reason = reason(decision)?;
            let refs = citations(decision, samples, false)?;
            Ok(if op == "stop" {
                Action::Stop { reason, refs }
            } else {
                Action::Abstain { reason, refs }
            })
        }
        _ => Err("unregistered operation".into()),
    }
}

/// Public interface is part of the prompt and hence the logical byte bill.
/// Keep descriptions and array order stable across controller restarts.
pub fn operations(arm: &str) -> Result<V> {
    if !matches!(arm, "A" | "B" | "C") {
        return Err("unknown arm".into());
    }
    let mut ops = project::schema();
    let scan = "Integer start, stop (inclusive, within bounds), stride (1..25). ";
    ops["raw"] = format!("{scan}Read raw 3x3 boxes by frame then displacement in row-major order. \
                          Includes background and BLANK metadata. Use the local array program.").into();
    ops["submit"] = "Integer value = target x shift in pixels, null = absent. \
                     refs = distinct SHA-256 digests of measurement results. \
                     Cite the submitted shift or, for absence, cover every \
                     possible shift within one pixel.".into();
    if arm != "A" {
        ops["stack"] = format!("{scan}field_stack.v1, inverse-variance coaddition. Samples give dx, \
                               flux in adu, uncertainty and usable frame count.").into();
    }
    ops["stop"] = "End the investigation. Supply reason and refs (possibly empty).".into();
    ops["abstain"] = "Decline to give an answer. Supply reason and refs (possibly empty).".into();
    if arm == "C" {
        let extension = crate::memory::schema();
        let extra = extension.as_object().ok_or("invalid memory schema")?;
        for (key, value) in extra {
            if ops.get(key).is_some() {
                return Err("conflicting operation".into());
            }
            ops[key.as_str()] = value.clone();
        }
    }
    Ok(ops)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::json::{arr, digest, parse};
    use crate::memory::Memory;

    #[test]
    fn python_prompt_interfaces_and_closed_grants() {
        // SHA-256 from 0838926 investigation_slot.operations. These public
        // schemas intentionally contain no assignment or solution.
        for (arm, expected) in [
            ("A", "6612547d39cc31d7963ac288b4345ca9b235f1db19928105009c6c7a89b455a7"),
            ("B", "acd226b6500b3f1ac25176cdb269ffbc800ef7149105286006b905bd85d5cbdd"),
            ("C", "4f4695d256d41ced4a9d9965c2564f7a288277b7274840d21091554398af8120"),
        ] {
            let ops = operations(arm).unwrap();
            assert_eq!(digest(&ops), expected);
            assert_eq!(ops.get("plan").is_some(), arm == "C");
            assert_eq!(ops.get("stack").is_some(), arm != "A");
        }
        let mut d = parse(r#"{"op":"stack","start":-12,"stop":12,"stride":25}"#).unwrap();
        assert!(validate("A", &d, &[]).is_err());
        assert!(validate("C", &d, &[]).is_err());
        assert!(validate("D", &d, &[]).is_err());
        assert_eq!(validate("B", &d, &[]).unwrap().measurement(), Some(d.clone()));
        d["op"] = "raw".into();
        assert!(validate("A", &d, &[]).is_ok());
        for (key, value) in [
            ("start", V::Int(-13)), ("stop", V::Bool(true)), ("stop", V::Int(13)),
            ("stride", V::Float(1.0)), ("stride", V::Int(0)), ("stride", V::Int(26)),
            ("plan", V::Null), ("binary", "inert".into()), ("op", "run".into()),
        ] {
            let mut invalid = d.clone();
            invalid[key] = value;
            assert!(validate("B", &invalid, &[]).is_err());
        }
    }

    #[test]
    fn terminal_citations_must_be_local_and_distinct() {
        let samples = vec![obj([("sample", 1.into())]), obj([("sample", 2.into())])];
        let key = V::from(digest(&samples[0]));
        let mut d = obj([("op", "submit".into()), ("value", V::Null), ("refs", arr([key.clone()]))]);
        for arm in ["A", "B", "C"] {
            assert!(validate(arm, &d, &samples).is_ok());
            assert!(validate(arm, &d, &samples[1..]).is_err());
        }
        d["refs"] = arr([key.clone(), key]);
        assert!(validate("A", &d, &samples).is_err());
        d["refs"] = arr([]);
        assert!(validate("B", &d, &samples).is_err());
        let mut halt = obj([("op", "stop".into()), ("refs", arr([])), ("reason", "done".into())]);
        assert_eq!(validate("A", &halt, &[]).unwrap().kind(), "control");
        halt["reason"] = "é".repeat(129).into();
        assert!(validate("B", &halt, &[]).is_err());
    }

    fn context() -> V {
        parse(r#"{
            "field":{"bounds":[-12,12]}, "operations":{"raw":{},"stack":{},"abandon":{}},
            "observations":[], "remaining":9, "memory":{"hypotheses":[]}
        }"#).unwrap()
    }

    fn sensor(d: &V, signal: Option<i64>) -> V {
        let start = d["start"].as_i64().unwrap();
        let stop = d["stop"].as_i64().unwrap();
        let stride = d["stride"].as_i64().unwrap();
        let samples = (start..=stop).step_by(stride as usize).map(|dx| {
            let flux = match signal {
                Some(x) if x == dx => 40.0,
                Some(x) if (x - dx).abs() == 1 => 20.0,
                _ => 0.0,
            };
            obj([
                ("dx", dx.into()), ("count", 5.into()),
                ("flux", V::Float(flux)), ("uncertainty", V::Float(1.0)),
            ])
        });
        obj([
            ("input_sha256", "a".repeat(64).into()), ("start", start.into()),
            ("stop", stop.into()), ("stride", stride.into()), ("samples", arr(samples)),
        ])
    }

    fn exercise(strategy: &str, signal: Option<i64>, allowance: usize) -> (Vec<V>, V) {
        let mut memory = Memory::new("toy", &"a".repeat(64)).unwrap();
        let mut scans = Vec::new();
        let mut actions = Vec::new();
        for turn in 0..allowance {
            let remaining = allowance - turn;
            let mut view = context();
            view["memory"] = memory.context(remaining).unwrap();
            view["remaining"] = remaining.into();
            view["observations"] = V::Array(scans.clone());
            let decision = fixture(&view, strategy).unwrap();
            let action = validate("C", &decision, &scans).unwrap();
            memory.validate(&decision).unwrap();
            let evidence = action.measurement().map(|grid| {
                assert!(grid.get("plan").is_none());
                sensor(&grid, signal)
            });
            memory.advance_scoped("toy", turn, &decision, evidence.as_ref()).unwrap();
            scans.extend(evidence);
            actions.push(decision);
            if memory.status() != "active" {
                return (actions, memory.state());
            }
        }
        panic!("fixture exhausted its allowance")
    }

    #[test]
    fn opposite_evidence_changes_followups_and_revisions() {
        let (left, state) = exercise("survey", Some(-8), 8);
        let (right, _) = exercise("survey", Some(8), 8);
        let (empty, _) = exercise("survey", None, 8);
        assert_eq!(left[0], right[0]);
        assert_eq!(left[0], empty[0]);
        assert!(left[1]["stop"].as_i64().unwrap() < right[1]["start"].as_i64().unwrap());
        assert_eq!(empty[1]["op"].as_str(), Some("submit"));
        assert!(empty[1]["value"].is_null());
        let h = &state["hypotheses"];
        assert_eq!(h[0]["assessment"].as_str(), Some("contradicted"));
        assert_eq!(h[0]["status"].as_str(), Some("revised"));
        assert_eq!(h[1]["revises"], h[0]["id"]);
        assert_eq!(h[1]["status"].as_str(), Some("supported"));
        assert_eq!(left[2]["value"].as_i64(), Some(-8));
        assert_eq!(right[2]["value"].as_i64(), Some(8));
    }

    #[test]
    fn partition_retires_disjoint_claim_and_never_hardcodes_answer() {
        let (actions, state) = exercise("partition", Some(9), 8);
        assert_eq!(actions[1]["op"].as_str(), Some("abandon"));
        assert_eq!(state["hypotheses"][0]["status"].as_str(), Some("abandoned"));
        assert!(actions[2]["plan"]["revises"].is_null());
        for x in -12..=12 {
            for strategy in ["survey", "partition"] {
                let (actions, state) = exercise(strategy, Some(x), 8);
                assert_eq!(state["status"].as_str(), Some("submitted"));
                assert_eq!(actions.last().unwrap()["value"].as_i64(), Some(x));
            }
        }
    }

    #[test]
    fn stop_abstain_and_absence_are_distinct() {
        for (turns, expected) in [(1, "stopped"), (2, "abstained"), (3, "submitted")] {
            let (_, state) = exercise("survey", Some(8), turns);
            assert_eq!(state["status"].as_str(), Some(expected));
        }
        assert!(fixture(&context(), "external").is_err());
        let mut invalid = context();
        invalid["observations"] = arr([obj([("flux", V::Float(f64::NAN))])]);
        assert!(fixture(&invalid, "survey").is_err());
    }

    #[test]
    fn project_diagnostics_drive_order_repair_and_retest() {
        let mut view = context();
        view["operations"] = operations("C").unwrap();
        let initial = fixture(&view, "survey").unwrap();
        assert_eq!(initial["op"].as_str(), Some("edit"));
        assert_eq!(fixture(&view, "partition").unwrap()["op"].as_str(), Some("stack"));
        let mut prev = V::Null;
        for expected in ["edit", "test", "edit", "test", "stack"] {
            let d = fixture(&view, "survey").unwrap();
            assert_eq!(d["op"].as_str(), Some(expected));
            if expected == "stack" {
                assert_eq!(prev["passed"].as_bool(), Some(true));
                break;
            }
            prev = project(&"a".repeat(64), 128, &prev, &d).unwrap();
            view["project"] = summary(&prev).unwrap();
        }
        view["project"] = V::Null;
        view["remaining"] = 3.into();
        assert_eq!(fixture(&view, "survey").unwrap()["op"].as_str(), Some("stop"));
    }

    #[test]
    fn raw_signed_pixels_masks_and_weighted_hash() {
        let mut view = parse(r#"{
            "field":{"bounds":[-1,1],"frames":[
                {"quality":0,"noise":1.0},{"quality":0,"noise":2.0},{"quality":1,"noise":1.0}
            ]},
            "operations":{"raw":{}}, "remaining":3, "observations":[]
        }"#).unwrap();
        view["field"]["input_sha256"] = "a".repeat(64).into();
        let mut raw = parse(r#"{
            "start":-1,"stop":1,"stride":2,"background":0,"blank":-32768,
            "pixels":[
                [[-1,4,0,0,0,0,0,0,0],[21,0,0,0,0,0,0,0,0]],
                [[4,0,0,0,0,0,0,0,0],[-32768,100,0,0,0,0,0,0,0]],
                [[100,0,0,0,0,0,0,0,0],[100,0,0,0,0,0,0,0,0]]
            ]
        }"#).unwrap();
        raw["input_sha256"] = view["field"]["input_sha256"].clone();
        view["observations"] = arr([raw.clone()]);
        let answer = fixture(&view, "partition").unwrap();
        assert_eq!(answer["value"].as_i64(), Some(1));
        assert_eq!(answer["refs"][0].as_str(),
                   Some("2538e6ee1520e2d0bfb9353c1946e15446d03b1f2427d9d34d0d50b874df276c"));
        raw["pixels"].as_array_mut().unwrap().pop();
        view["observations"] = arr([raw]);
        assert!(fixture(&view, "partition").is_err());
    }
}
