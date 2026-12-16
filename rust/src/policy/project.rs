//! Pure replay of the shared two-document coding fixture. Each invocation is
//! scoped to one private receipt chain rooted at a generated input digest.

use super::{fields, hash, integer, Coding, Result};
use crate::json::{arr, digest, obj, Value as V};

const MAX_REVISIONS: usize = 32;
const CAL: &str = "calibration.json";
const SEL: &str = "selection.json";
const CHECKS: [(&str, &str, i64); 4] = [
    (CAL, "offset", 10),
    (CAL, "gain", 1),
    (SEL, "minimum", 0),
    (SEL, "maximum", 20),
];

fn closed<const N: usize>(properties: [(&str, V); N]) -> V {
    let required = arr(properties.iter().map(|(name, _)| V::from(*name)));
    obj([
        ("type", "object".into()),
        ("additionalProperties", false.into()),
        ("properties", obj(properties)),
        ("required", required),
    ])
}

fn range(min: i64, max: i64) -> V {
    obj([
        ("type", "integer".into()),
        ("minimum", min.into()),
        ("maximum", max.into()),
    ])
}

pub(super) fn schema() -> V {
    let op = |name: &str| obj([("const", name.into())]);
    let files = obj([
        (CAL, closed([("offset", range(-1000, 1000)), ("gain", range(1, 1000))])),
        (SEL, closed([("minimum", range(-1000, 1000)), ("maximum", range(-1000, 1000))])),
    ]);
    let edit = obj([
        ("type", "object".into()),
        ("properties", files),
        ("minProperties", 1.into()),
        ("additionalProperties", false.into()),
        ("description", "Replace complete files. Include both initially. minimum <= maximum.".into()),
    ]);
    obj([
        ("edit", closed([("op", op("edit")), ("files", edit)])),
        ("restore", closed([("op", op("restore")), ("revision", range(1, MAX_REVISIONS as i64))])),
        ("read", closed([("op", op("read"))])),
        ("test", closed([("op", op("test"))])),
    ])
}

pub(super) fn validate(d: &V) -> Result<Coding> {
    match d["op"].as_str().ok_or("missing coding operation")? {
        "edit" => {
            fields(d, &["op", "files"])?;
            let files = d["files"].as_object().ok_or("expected project documents")?;
            if files.is_empty() {
                return Err("empty edit".into());
            }
            for (name, data) in files {
                match name.as_str() {
                    CAL => {
                        fields(data, &["offset", "gain"])?;
                        integer(&data["offset"], -1000, 1000)?;
                        integer(&data["gain"], 1, 1000)?;
                    }
                    SEL => {
                        fields(data, &["minimum", "maximum"])?;
                        let low = integer(&data["minimum"], -1000, 1000)?;
                        integer(&data["maximum"], low, 1000)?;
                    }
                    _ => return Err("unknown document".into()),
                }
            }
            Ok(Coding::Edit)
        }
        "restore" => {
            fields(d, &["op", "revision"])?;
            Ok(Coding::Restore(integer(&d["revision"], 1, MAX_REVISIONS as i64)? as usize))
        }
        "read" => {
            fields(d, &["op"])?;
            Ok(Coding::Read)
        }
        "test" => {
            fields(d, &["op"])?;
            Ok(Coding::Test)
        }
        _ => Err("unsupported coding operation".into()),
    }
}

#[derive(Default)]
struct Chain {
    snapshots: Vec<V>,
    changes: Vec<V>,
}

impl Chain {
    fn append(&mut self, input: &str, change: &V) -> Result<()> {
        let revision = self.snapshots.len() + 1;
        if revision > MAX_REVISIONS {
            return Err("revision limit reached".into());
        }
        let previous = self.snapshots.last();
        let files = match validate(change)? {
            Coding::Edit => {
                let mut tree = previous.map(|s| s["files"].clone()).unwrap_or_else(|| obj([]));
                for (name, data) in change["files"].as_object().ok_or("missing edits")? {
                    tree[name.as_str()] = data.clone();
                }
                fields(&tree, &[CAL, SEL])?;
                tree
            }
            Coding::Restore(n) => {
                self.snapshots.get(n - 1).ok_or("unknown revision")?["files"].clone()
            }
            _ => return Err("non-write in project history".into()),
        };
        let parent = previous.map(|s| s["digest"].clone()).unwrap_or_else(|| input.into());
        let key = digest(&arr([
            "project-v1".into(), revision.into(), parent, change.clone(), files.clone(),
        ]));
        self.snapshots.push(obj([
            ("revision", revision.into()),
            ("digest", key.into()),
            ("files", files),
        ]));
        self.changes.push(change.clone());
        Ok(())
    }

    fn receipt(&self, bytes: i64, op: &str) -> Result<V> {
        let mut receipt = self.snapshots.last().ok_or("no project revision yet")?.clone();
        let tree = &receipt["files"];
        let size = (tree[CAL].to_string().len() + tree[SEL].to_string().len() + 2) as i64;
        let mut diagnostics = Vec::new();
        let mut passed = V::Null;
        let count = match op {
            "test" => {
                // Fixed arithmetic checks only. The participant can choose integer
                // parameters, never functions, programs, paths or fixture targets.
                for (name, field, expected) in CHECKS {
                    let actual = &tree[name][field];
                    if actual.as_i64() != Some(expected) {
                        diagnostics.push(obj([
                            ("file", name.into()),
                            ("field", field.into()),
                            ("expected", expected.into()),
                            ("actual", actual.clone()),
                        ]));
                    }
                }
                passed = diagnostics.is_empty().into();
                size + bytes
            }
            "edit" | "restore" => {
                let latest = self.changes.last().ok_or("missing project write")?;
                if latest["op"].as_str() != Some(op) {
                    return Err("wrong last operation".into());
                }
                if op == "restore" { 2 * size } else { size }
            }
            "read" => size,
            _ => return Err("unknown project receipt".into()),
        };
        receipt["op"] = op.into();
        receipt["history"] = self.changes.clone().into();
        receipt["data_bytes"] = count.into();
        receipt["diagnostics"] = diagnostics.into();
        receipt["passed"] = passed;
        Ok(receipt)
    }
}

/// Rebuild a private snapshot chain and compute one deterministic transition.
/// An edit or restore always invalidates any previous passing test.
pub fn project(input_sha256: &str, bytes: i64, previous: &V, decision: &V) -> Result<V> {
    if !hash(input_sha256) || !(1..=67_108_864).contains(&bytes) {
        return Err("invalid generated input".into());
    }
    let mut chain = Chain::default();
    if !previous.is_null() {
        let history = previous["history"].as_array().ok_or("missing project history")?;
        for change in history {
            chain.append(input_sha256, change)?;
        }
        let op = previous["op"].as_str().ok_or("missing project operation")?;
        if &chain.receipt(bytes, op)? != previous {
            return Err("inconsistent project receipt".into());
        }
    }
    if matches!(validate(decision)?, Coding::Edit | Coding::Restore(_)) {
        chain.append(input_sha256, decision)?;
    }
    chain.receipt(bytes, decision["op"].as_str().ok_or("missing project operation")?)
}

/// A planner only sees the current revision of its own private project.
pub fn summary(receipt: &V) -> Result<V> {
    if receipt.is_null() {
        return Ok(V::Null);
    }
    fields(receipt, &[
        "revision", "digest", "files", "op", "history", "data_bytes", "diagnostics", "passed",
    ])?;
    let mut view = receipt.clone();
    view.as_object_mut().ok_or("invalid project receipt")?.remove("history");
    Ok(view)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::json::{parse, sha256};

    fn apply(previous: &V, change: &str) -> Result<V> {
        project(&sha256(b"field"), 5, previous, &parse(change)?)
    }

    const INITIAL: &str = r#"{"op":"edit","files":{"calibration.json":{"offset":0,"gain":1},"selection.json":{"minimum":-100,"maximum":100}}}"#;

    #[test]
    fn python_receipt_digests_and_byte_charges() {
        // Frozen 0838926 project.replay over b"field", with a partial edit,
        // a restore and an inspection. Array and diagnostic ordering matters.
        let mut previous = V::Null;
        for (change, bytes, expected) in [
            (INITIAL, 53, "9eb50dd7f2e9eccb5d883a53a17b2ddd1d77aa793a7645f43341409e482d356c"),
            (r#"{"op":"test"}"#, 58, "4f670b5abee69dcc1e4de0c011e76d670926b1f04ed5c5bf03ce775535f8dcfd"),
            (r#"{"op":"edit","files":{"calibration.json":{"offset":10,"gain":1}}}"#, 54,
             "ed6fc191121d4ddf4f2229c924d400b631f1e155683d86153a5b673cb9c9dfd6"),
            (r#"{"op":"restore","revision":1}"#, 106, "54634e0d3155178dd6989d9aa6514a7e35d450df13f87e8ad0290d0627ee91cb"),
            (r#"{"op":"read"}"#, 53, "717dd2889573255c7caacfbc1a583407d31d720c1ff2ff514cff3ce1cc6a8bff"),
        ] {
            previous = apply(&previous, change).unwrap();
            assert_eq!(previous["data_bytes"].as_i64(), Some(bytes));
            assert_eq!(digest(&previous), expected);
            assert!(summary(&previous).unwrap().get("history").is_none());
        }
    }

    #[test]
    fn replay_rejects_forgery_foreign_roots_and_illegal_transitions() {
        let mut first = apply(&V::Null, INITIAL).unwrap();
        assert!(apply(&V::Null, r#"{"op":"test"}"#).is_err());
        assert!(apply(&V::Null, r#"{"op":"edit","files":{"calibration.json":{"offset":0,"gain":1}}}"#).is_err());
        for change in [
            r#"{"op":"restore","revision":2}"#,
            r#"{"op":"restore","revision":true}"#,
            r#"{"op":"edit","files":{"selection.json":{"minimum":2,"maximum":1}}}"#,
            r#"{"op":"edit","files":{"calibration.json":{"offset":0,"gain":0}}}"#,
            r#"{"op":"edit","files":{"../outside":{}}}"#,
            r#"{"op":"test","program":"arbitrary"}"#,
        ] {
            assert!(apply(&first, change).is_err());
        }
        let test = obj([("op", "test".into())]);
        assert!(project(&sha256(b"other"), 5, &first, &test).is_err());
        first["passed"] = true.into();
        assert!(apply(&first, r#"{"op":"read"}"#).is_err());
    }

    #[test]
    fn all_diagnostic_masks_and_retest_after_restore() {
        for mask in 0..16 {
            let mut edit = parse(INITIAL).unwrap();
            for (bit, (name, field, expected)) in CHECKS.into_iter().enumerate() {
                edit["files"][name][field] = (expected + ((mask >> bit) & 1) as i64).into();
            }
            let first = project(&sha256(b"field"), 5, &V::Null, &edit).unwrap();
            let tested = apply(&first, r#"{"op":"test"}"#).unwrap();
            assert_eq!(tested["passed"].as_bool(), Some(mask == 0));
            for (bit, (name, field, _)) in CHECKS.into_iter().enumerate() {
                let seen = tested["diagnostics"].as_array().unwrap().iter().any(|d| {
                    d["file"].as_str() == Some(name) && d["field"].as_str() == Some(field)
                });
                assert_eq!(seen, mask & (1 << bit) != 0);
            }
            let restored = apply(&tested, r#"{"op":"restore","revision":1}"#).unwrap();
            assert!(restored["passed"].is_null());
            assert_ne!(restored["digest"], tested["digest"]);
            assert_eq!(restored["files"], tested["files"]);
        }
    }
}
