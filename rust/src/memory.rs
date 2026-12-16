//! Private C projection reconstructed from one trial's settled receipts.
//!
//! The controller verifies the grant and independently reconstructs canonical
//! evidence before folding it here. Content hashes in decisions have the same
//! meaning as in the Python protocol. They are only resolved against the local
//! history, including evidence that no longer fits in the planner context.
//! The trial and turn travel outside the participant-visible JSON.

use crate::json::{arr, digest, obj, parse, Value as V};
use std::collections::{BTreeMap, BTreeSet};
use std::fmt::{self, Write};

const MAX_MEMORY: usize = 5120;
const MAX_SAMPLES: i64 = 128;

/// Measure actual wire bytes, including Unicode escapes, without allocating
/// a second copy of a raw observation. Fail closed on invalid native values.
fn encoded_size(value: &V) -> Result<usize, String> {
    struct Size(usize);
    impl Write for Size {
        fn write_str(&mut self, s: &str) -> fmt::Result {
            self.0 = self.0.checked_add(s.len()).ok_or(fmt::Error)?;
            Ok(())
        }
    }
    let mut size = Size(0);
    write!(&mut size, "{value}").map_err(|_| "invalid context JSON")?;
    Ok(size.0)
}

pub fn schema() -> V {
    parse(r#"{
        "plan": {
            "required_on": ["raw", "stack"],
            "hypothesis": "Nonempty text up to 256 UTF-8 bytes",
            "prediction": {
                "metric": ["flux", "uncertainty", "snr", "count"],
                "statistic": ["min", "max", "mean"],
                "interval": "Inclusive finite [lower, upper]"
            },
            "max_samples": [1, 128],
            "refs": "List of distinct prior measurement hashes",
            "revises": "Prior hypothesis ID or null. Cite its measurement to revise",
            "stopping": ["continue", "match", "contradiction", "always"]
        },
        "abandon": {
            "hypothesis": "Active hypothesis ID",
            "reason": "Nonempty text",
            "refs": "Cite the associated measurement"
        }
    }"#).expect("fixed C registry")
}

fn fields(value: &V, names: &[&str]) -> Result<(), String> {
    let map = value.as_object().ok_or("expected an object")?;
    if map.len() != names.len() || names.iter().any(|name| !map.contains_key(*name)) {
        return Err("unexpected fields in scientific decision or evidence".into());
    }
    Ok(())
}

fn text(value: &V) -> Result<(), String> {
    match value.as_str() {
        Some(s) if crate::policy::valid_text(s) => Ok(()),
        _ => Err("invalid hypothesis or reason".into()),
    }
}

fn finite(value: f64) -> Result<f64, String> {
    if value.abs() <= 1e100 {
        Ok(value)
    } else {
        Err("expected bounded finite number".into())
    }
}

fn number(value: &V) -> Result<f64, String> {
    finite(value.as_f64().ok_or("expected a number")?)
}

#[derive(Debug)]
enum Metric {
    Flux,
    Uncertainty,
    Snr,
    Count,
}

#[derive(Debug)]
enum Statistic {
    Min,
    Max,
    Mean,
}

#[derive(Debug)]
enum Stop {
    Continue,
    Match,
    Contradiction,
    Always,
}

impl Stop {
    fn triggered(&self, matched: bool) -> bool {
        match self {
            Self::Continue => false,
            Self::Match => matched,
            Self::Contradiction => !matched,
            Self::Always => true,
        }
    }
}

#[derive(Debug)]
struct Test {
    start: i64,
    stride: i64,
    samples: usize,
    metric: Metric,
    statistic: Statistic,
    low: V,
    high: V,
    stop: Stop,
}

impl Test {
    fn parse(decision: &V) -> Result<Self, String> {
        fields(decision, &["op", "start", "stop", "stride", "plan"])?;
        let plan = &decision["plan"];
        fields(plan, &["hypothesis", "prediction", "max_samples", "refs", "revises", "stopping"])?;
        text(&plan["hypothesis"])?;
        let start = decision["start"].as_i64().ok_or("expected integer start")?;
        let end = decision["stop"].as_i64().ok_or("expected integer stop")?;
        let stride = decision["stride"].as_i64().ok_or("expected integer stride")?;
        let limit = plan["max_samples"].as_i64().ok_or("expected sample bound")?;
        if start > end || stride <= 0 || !(1..=MAX_SAMPLES).contains(&limit) {
            return Err("invalid measurement range or sample bound".into());
        }
        // Widen before subtracting even when the domain has tighter bounds.
        let count = 1 + (i128::from(end) - i128::from(start)) / i128::from(stride);
        if count > i128::from(limit) {
            return Err("measurement outside its declared reservation".into());
        }

        let prediction = &plan["prediction"];
        fields(prediction, &["metric", "statistic", "interval"])?;
        let metric = match prediction["metric"].as_str() {
            Some("flux") => Metric::Flux,
            Some("uncertainty") => Metric::Uncertainty,
            Some("snr") => Metric::Snr,
            Some("count") => Metric::Count,
            _ => return Err("unknown metric".into()),
        };
        let statistic = match prediction["statistic"].as_str() {
            Some("min") => Statistic::Min,
            Some("max") => Statistic::Max,
            Some("mean") => Statistic::Mean,
            _ => return Err("unknown statistic".into()),
        };
        let interval = prediction["interval"].as_array().ok_or("missing interval")?;
        if interval.len() != 2 {
            return Err("expected two interval bounds".into());
        }
        number(&interval[0])?;
        number(&interval[1])?;
        let (low, high) = (interval[0].clone(), interval[1].clone());
        if low.numeric_cmp(&high).ok_or("invalid interval")?.is_gt() {
            return Err("reversed interval".into());
        }
        let stop = match plan["stopping"].as_str() {
            Some("continue") => Stop::Continue,
            Some("match") => Stop::Match,
            Some("contradiction") => Stop::Contradiction,
            Some("always") => Stop::Always,
            _ => return Err("unknown stopping condition".into()),
        };
        Ok(Self { start, stride, samples: count as usize, metric, statistic, low, high, stop })
    }

    fn assess(&self, input: &str, decision: &V, evidence: &V) -> Result<(V, bool), String> {
        fields(evidence, &["input_sha256", "start", "stop", "stride", "samples"])?;
        if evidence["input_sha256"].as_str() != Some(input)
            || ["start", "stop", "stride"].iter().any(|k| evidence[*k] != decision[*k])
        {
            return Err("measurement from a different input or range".into());
        }
        let rows = evidence["samples"].as_array().ok_or("missing measurement")?;
        if rows.len() != self.samples {
            return Err("incomplete measurement".into());
        }
        // Python sums integers exactly until the first float. At most 128
        // signed 64-bit samples fit in an i128 without overflow.
        let mut integer_sum = Some(0i128);
        let mut sum = 0.0;
        let mut best: Option<V> = None;
        for (index, row) in rows.iter().enumerate() {
            fields(row, &["dx", "flux", "uncertainty", "count"])?;
            let dx = i128::from(self.start) + index as i128 * i128::from(self.stride);
            number(&row["flux"])?;
            let uncertainty = number(&row["uncertainty"])?;
            if row["dx"].as_i64().map(i128::from) != Some(dx)
                || row["count"].as_i64().unwrap_or(0) <= 0 || uncertainty <= 0.0
            {
                return Err("invalid measurement".into());
            }
            let snr = finite(row["flux"].numeric_ratio(&row["uncertainty"])
                .ok_or("invalid signal-to-noise ratio")?)?;
            // Preserve the original numeric JSON type for min and max.
            let value = match self.metric {
                Metric::Flux => row["flux"].clone(),
                Metric::Uncertainty => row["uncertainty"].clone(),
                Metric::Count => row["count"].clone(),
                Metric::Snr => V::Float(snr),
            };
            if matches!(self.statistic, Statistic::Mean) {
                if let (Some(total), V::Int(i)) = (&mut integer_sum, &value) {
                    *total += i128::from(*i);
                } else {
                    if let Some(total) = integer_sum.take() {
                        sum = total as f64;
                    }
                    sum += number(&value)?;
                }
            } else {
                let replace = match &best {
                    None => true,
                    Some(previous) => {
                        let order = value.numeric_cmp(previous).ok_or("invalid statistic")?;
                        if matches!(self.statistic, Statistic::Min) { order.is_lt() }
                        else { order.is_gt() }
                    }
                };
                if replace {
                    best = Some(value);
                }
            }
        }
        let measured = match self.statistic {
            Statistic::Mean => V::Float(match integer_sum {
                Some(n) => crate::json::integer_ratio(n, self.samples as i64),
                None => sum / self.samples as f64,
            }),
            _ => best.ok_or("missing measurement")?,
        };
        let matched = self.low.numeric_cmp(&measured).ok_or("invalid statistic")?.is_le()
            && measured.numeric_cmp(&self.high).ok_or("invalid statistic")?.is_le();
        Ok((measured, matched))
    }
}

enum Change {
    Measure(Test, Option<usize>),
    Abandon(usize),
    Terminal(&'static str),
    Project,
}

fn retired(item: &V) -> bool {
    matches!(item["status"].as_str(), Some("revised" | "abandoned"))
}

#[derive(Clone, Debug)]
pub struct Memory {
    session: String,
    input: String,
    turn: usize,
    status: &'static str,
    hypotheses: Vec<V>,
    reason: Option<V>,
    refs: Option<V>,
}

impl Memory {
    pub fn new(session: &str, input_sha256: &str) -> Result<Self, String> {
        if session.trim().is_empty() || input_sha256.len() != 64
            || !input_sha256.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
        {
            return Err("missing trial or invalid input identity".into());
        }
        Ok(Self {
            session: session.to_owned(),
            input: input_sha256.to_owned(),
            turn: 0,
            status: "active",
            hypotheses: Vec::new(),
            reason: None,
            refs: None,
        })
    }

    fn prior(&self, id: &V, refs: &V) -> Result<Option<usize>, String> {
        let refs = refs.as_array().ok_or("expected citations")?;
        let mut seen = BTreeSet::new();
        for citation in refs {
            let key = citation.as_str().ok_or("expected citation digest")?;
            if !seen.insert(key) || !self.hypotheses.iter().any(|h| h["ref"] == *citation) {
                return Err("duplicate or foreign evidence".into());
            }
        }
        if id.is_null() {
            return Ok(None);
        }
        let index = self.hypotheses.iter().position(|h| h["id"] == *id)
            .ok_or("unknown hypothesis")?;
        let item = &self.hypotheses[index];
        if retired(item) || !refs.contains(&item["ref"]) {
            return Err("retired or uncited hypothesis".into());
        }
        Ok(Some(index))
    }

    fn change(&self, decision: &V) -> Result<Change, String> {
        if self.status != "active" {
            return Err("no decisions after termination".into());
        }
        let op = decision["op"].as_str().ok_or("missing operation")?;
        match op {
            "raw" | "stack" => {
                let test = Test::parse(decision)?;
                let plan = &decision["plan"];
                Ok(Change::Measure(test, self.prior(&plan["revises"], &plan["refs"])?))
            }
            "abandon" => {
                fields(decision, &["op", "hypothesis", "reason", "refs"])?;
                text(&decision["reason"])?;
                let prior = self.prior(&decision["hypothesis"], &decision["refs"])?;
                Ok(Change::Abandon(prior.ok_or("expected hypothesis ID")?))
            }
            "stop" | "abstain" => {
                fields(decision, &["op", "reason", "refs"])?;
                text(&decision["reason"])?;
                self.prior(&V::Null, &decision["refs"])?;
                Ok(Change::Terminal(if op == "stop" { "stopped" } else { "abstained" }))
            }
            "submit" => {
                fields(decision, &["op", "value", "refs"])?;
                self.prior(&V::Null, &decision["refs"])?;
                if decision["refs"].as_array().ok_or("missing refs")?.is_empty() {
                    return Err("submission requires measurement evidence".into());
                }
                Ok(Change::Terminal("submitted"))
            }
            "read" | "test" | "edit" | "restore" if decision.get("plan").is_none() => {
                Ok(Change::Project)
            }
            _ => Err("unknown C action".into()),
        }
    }

    /// Additional C validation. Ordinary action and capability checks still apply.
    pub fn validate(&self, decision: &V) -> Result<(), String> {
        self.change(decision).map(|_| ())
    }

    /// Fold an already scoped decision. No mutation occurs on validation failure.
    fn advance(&mut self, decision: &V, evidence: Option<&V>) -> Result<(), String> {
        let change = self.change(decision)?;
        if !matches!(&change, Change::Measure(..)) && evidence.is_some() {
            return Err("unexpected evidence".into());
        }
        match change {
            Change::Measure(test, prior) => {
                let evidence = evidence.ok_or("missing measurement")?;
                let (value, matched) = test.assess(&self.input, decision, evidence)?;
                let reference = V::from(digest(evidence));
                let id = digest(&arr([
                    V::from(self.hypotheses.len()), decision.clone(), reference.clone(),
                ]));
                let assessment = if matched { "supported" } else { "contradicted" };
                let mut item = decision["plan"].clone();
                item["ref"] = reference.clone();
                item["id"] = V::from(id);
                item["measured"] = value;
                item["assessment"] = V::from(assessment);
                item["status"] = V::from(assessment);
                if let Some(index) = prior {
                    self.hypotheses[index]["status"] = V::from("revised");
                }
                self.hypotheses.push(item);
                if test.stop.triggered(matched) {
                    self.status = "stopped";
                    self.reason = Some(decision["plan"]["stopping"].clone());
                    self.refs = Some(arr([reference]));
                }
            }
            Change::Abandon(index) => {
                let prior = &mut self.hypotheses[index];
                prior["status"] = V::from("abandoned");
                prior["reason"] = decision["reason"].clone();
                prior["retirement_refs"] = decision["refs"].clone();
            }
            Change::Terminal(status) => {
                self.status = status;
                self.reason = decision.get("reason").cloned();
                self.refs = Some(decision["refs"].clone());
            }
            Change::Project => {}
        }
        self.turn += 1;
        Ok(())
    }

    /// Check the owning journal session and number of prior settled decisions.
    pub fn advance_scoped(
        &mut self, session: &str, turn: usize, decision: &V, evidence: Option<&V>,
    ) -> Result<(), String> {
        if session != self.session || turn != self.turn {
            return Err("stale or foreign decision".into());
        }
        self.advance(decision, evidence)
    }

    pub fn status(&self) -> &str {
        self.status
    }

    /// Full reconstructible projection. Only the bounded context goes to C.
    pub fn state(&self) -> V {
        if self.turn == 0 {
            return V::Null;
        }
        let mut state = obj([
            ("status", V::from(self.status)),
            ("hypotheses", V::Array(self.hypotheses.clone())),
        ]);
        if !self.hypotheses.is_empty() {
            state["input_sha256"] = V::from(self.input.clone());
        }
        if let Some(reason) = &self.reason {
            state["reason"] = reason.clone();
        }
        if let Some(refs) = &self.refs {
            state["refs"] = refs.clone();
        }
        state
    }

    pub fn projection(&self) -> V {
        let counts = |key: &str| {
            let mut counts = BTreeMap::<String, i64>::new();
            for item in &self.hypotheses {
                let label = item[key].as_str().expect("internal status or assessment");
                *counts.entry(label.to_owned()).or_default() += 1;
            }
            V::Object(counts.into_iter().map(|(k, n)| (k, V::Int(n))).collect())
        };
        obj([
            ("hypotheses", V::from(self.hypotheses.len())),
            ("assessments", counts("assessment")),
            ("status", counts("status")),
        ])
    }

    pub fn context(&self, remaining: usize) -> Result<V, String> {
        if remaining > 1usize << 31 {
            return Err("invalid remaining turns".into());
        }
        let mut view = obj([
            ("status", V::from(self.status)),
            ("remaining", V::from(remaining)),
            ("hypotheses", V::Array(Vec::new())),
        ]);
        let mut available = MAX_MEMORY.checked_sub(encoded_size(&view)?)
            .ok_or("insufficient context")?;
        let mut selected = Vec::new();
        for is_retired in [false, true] {
            for item in self.hypotheses.iter().rev().filter(|h| retired(h) == is_retired) {
                let bytes = encoded_size(item)? + (!selected.is_empty()) as usize;
                if bytes <= available {
                    selected.push(item.clone());
                    available -= bytes;
                }
            }
        }
        view["hypotheses"] = V::Array(selected);
        Ok(view)
    }
}

/// Common A/B/C recency rule. Include a contiguous suffix of complete
/// observations in chronological order. Never skip a newer one to fit an older one.
pub fn bounded_view(mut base: V, observations: &[V], max_bytes: usize) -> Result<V, String> {
    if base.as_object().is_none() {
        return Err("invalid prompt".into());
    }
    base["observations"] = V::Array(Vec::new());
    let mut available = max_bytes.checked_sub(encoded_size(&base)?)
        .ok_or("insufficient context")?;
    let mut selected = Vec::new();
    for row in observations.iter().rev() {
        let bytes = encoded_size(row)? + (!selected.is_empty()) as usize;
        if bytes > available {
            break;
        }
        selected.push(row.clone());
        available -= bytes;
    }
    selected.reverse();
    base["observations"] = V::Array(selected);
    Ok(base)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fresh(session: &str) -> Memory {
        Memory::new(session, &"a".repeat(64)).unwrap()
    }

    fn decision() -> V {
        parse(r#"{
            "op":"stack", "start":-1, "stop":1, "stride":2,
            "plan":{
                "hypothesis":"Centered excess",
                "prediction":{"metric":"snr","statistic":"max","interval":[6,9]},
                "max_samples":2,"refs":[],"revises":null,"stopping":"continue"
            }
        }"#).unwrap()
    }

    fn evidence() -> V {
        let mut value = parse(r#"{
            "start":-1, "stop":1, "stride":2,
            "samples":[
                {"dx":-1,"flux":-0.25,"uncertainty":0.5,"count":3},
                {"dx":1,"flux":2,"uncertainty":1,"count":2}
            ]
        }"#).unwrap();
        value["input_sha256"] = V::from("a".repeat(64));
        value
    }

    fn abandon(item: &V) -> V {
        obj([
            ("op", V::from("abandon")),
            ("hypothesis", item["id"].clone()),
            ("refs", arr([item["ref"].clone()])),
            ("reason", V::from("No longer informative")),
        ])
    }

    #[test]
    fn canonical_oracle_digests_and_initial_state() {
        let mut m = fresh("trial");
        assert_eq!(m.state(), V::Null);
        assert_eq!(m.projection(), parse(r#"{"hypotheses":0,"assessments":{},"status":{}}"#).unwrap());
        m.advance(&decision(), Some(&evidence())).unwrap();
        // Generated with ledger.digest and autonomy.advance at 0838926
        // on exactly the two invented inputs defined above.
        assert_eq!(digest(&schema()), "4535c7a50bf9380bcec09ee6bcd51bc8e1a001f669d87395d8723eb5dcffd296");
        assert_eq!(digest(&m.state()), "b5e6b979ada36c0be048feee2478b458beba44c492f6a4396939d0636b3fa241");
    }

    #[test]
    fn revision_abandonment_and_terminal_citations_preserve_history() {
        let mut m = fresh("trial");
        let mut d = decision();
        let e = evidence();
        m.advance(&d, Some(&e)).unwrap();
        let first = m.state()["hypotheses"][0].clone();
        d["plan"]["hypothesis"] = V::from("A weaker excess");
        d["plan"]["prediction"]["interval"] = arr([V::Int(2), V::Int(3)]);
        d["plan"]["revises"] = first["id"].clone();
        assert!(m.validate(&d).is_err());
        d["plan"]["refs"] = arr([first["ref"].clone()]);
        m.advance(&d, Some(&e)).unwrap();
        let state = m.state();
        let second = &state["hypotheses"][1];
        assert_ne!(second["id"], first["id"]);
        assert_eq!(second["revises"], first["id"]);
        assert_eq!(state["hypotheses"][0]["status"], V::from("revised"));
        assert_eq!(state["hypotheses"][0]["assessment"], V::from("contradicted"));
        assert_eq!(second["status"], V::from("supported"));
        assert!(m.validate(&d).is_err());
        assert!(m.validate(&abandon(&first)).is_err());
        let retire = abandon(second);
        m.advance(&retire, None).unwrap();
        assert!(m.validate(&retire).is_err());
        assert_eq!(m.projection(), parse(r#"{
            "hypotheses":2,"status":{"revised":1,"abandoned":1},
            "assessments":{"contradicted":1,"supported":1}
        }"#).unwrap());
        let submit = obj([
            ("op", V::from("submit")), ("value", V::Null), ("refs", retire["refs"].clone()),
        ]);
        m.advance(&submit, None).unwrap();
        assert_eq!(m.status(), "submitted");
        assert!(m.advance(&submit, None).is_err());
    }

    #[test]
    fn trial_turn_and_input_are_checked_before_mutation() {
        let (mut left, mut right) = (fresh("left"), fresh("right"));
        let (d, e) = (decision(), evidence());
        left.advance_scoped("left", 0, &d, Some(&e)).unwrap();
        let before = left.state();
        let prior = &before["hypotheses"][0];
        assert!(right.advance_scoped("left", 0, &d, Some(&e)).is_err());
        assert!(left.advance_scoped("left", 0, &d, Some(&e)).is_err());
        assert!(right.validate(&abandon(prior)).is_err());
        let mut duplicate = abandon(prior);
        duplicate["refs"] = arr([prior["ref"].clone(), prior["ref"].clone()]);
        assert!(left.validate(&duplicate).is_err());
        let mut foreign = e.clone();
        foreign["input_sha256"] = V::from("b".repeat(64));
        assert!(right.advance(&d, Some(&foreign)).is_err());
        assert!(left.advance(&d, Some(&foreign)).is_err());
        assert_eq!(left.state(), before);
        assert_eq!(right.state(), V::Null);
        assert!(Memory::new(" ", &"a".repeat(64)).is_err());
        assert!(Memory::new("ok", &"G".repeat(64)).is_err());
    }

    #[test]
    fn predicates_and_stopping_conditions() {
        for (metric, low, high, mean) in [
            ("flux", -0.25, 2.0, 0.875),
            ("snr", -0.5, 2.0, 0.75),
            ("count", 2.0, 3.0, 2.5),
            ("uncertainty", 0.5, 1.0, 0.75),
        ] {
            for (stat, expected) in [("min", low), ("max", high), ("mean", mean)] {
                for rule in ["always", "match", "contradiction", "continue"] {
                    for matched in [true, false] {
                        let mut m = fresh("t");
                        let mut d = decision();
                        d["plan"]["stopping"] = V::from(rule);
                        let p = &mut d["plan"]["prediction"];
                        p["metric"] = V::from(metric);
                        p["statistic"] = V::from(stat);
                        let bound = if matched { expected } else { 100.0 };
                        p["interval"] = arr([V::Float(bound), V::Float(bound)]);
                        m.advance(&d, Some(&evidence())).unwrap();
                        let stopped = rule == "always" || (rule == "match" && matched)
                            || (rule == "contradiction" && !matched);
                        assert_eq!(m.status() == "stopped", stopped);
                        assert_eq!(m.state()["hypotheses"][0]["measured"].as_f64(), Some(expected));
                        assert_eq!(m.validate(&d).is_err(), stopped);
                    }
                }
            }
        }
    }

    #[test]
    fn closed_grammar_rejects_invalid_values_and_overspending() {
        let m = fresh("t");
        for (key, value) in [
            ("hypothesis", V::from(" ")),
            ("hypothesis", V::from("é".repeat(129))),
            ("max_samples", V::Bool(true)),
            ("max_samples", V::Int(1)),
            ("max_samples", V::Int(129)),
            ("stopping", V::from("exit")),
            ("refs", arr([V::from("foreign")])),
            ("revises", V::from("unknown")),
            ("shell", V::from("inert")),
        ] {
            let mut d = decision();
            d["plan"][key] = value;
            assert!(m.validate(&d).is_err());
        }
        for (key, value) in [
            ("metric", V::from("answer")),
            ("statistic", V::from("unknown")),
            ("interval", arr([V::Int(3), V::Int(2)])),
            ("interval", arr([V::Bool(false), V::Int(2)])),
            ("interval", arr([V::Int(3), V::Float(f64::INFINITY)])),
        ] {
            let mut d = decision();
            d["plan"]["prediction"][key] = value;
            assert!(m.validate(&d).is_err());
        }
        let mut d = decision();
        d["start"] = V::Int(i64::MIN);
        d["stop"] = V::Int(i64::MAX);
        assert!(m.validate(&d).is_err());
        d["stride"] = V::Int(0);
        assert!(m.validate(&d).is_err());
        assert!(m.validate(&parse(r#"{"op":"submit","value":null,"refs":[]}"#).unwrap()).is_err());
    }

    #[test]
    fn no_partial_evidence_or_implicit_coercion() {
        let mut m = fresh("t");
        for (key, value) in [
            ("count", V::Bool(true)), ("count", V::Int(0)), ("dx", V::Int(1)),
            ("uncertainty", V::Float(0.0)), ("flux", V::Float(f64::NAN)),
            ("flux", V::from("0")), ("extra", V::Null),
        ] {
            let mut e = evidence();
            let rows = e["samples"].as_array_mut().unwrap();
            rows[0][key] = value;
            assert!(m.advance(&decision(), Some(&e)).is_err());
        }
        let mut e = evidence();
        e["samples"].as_array_mut().unwrap().pop();
        assert!(m.advance(&decision(), Some(&e)).is_err());
        assert!(m.advance(&decision(), None).is_err());
        assert_eq!(m.state(), V::Null);
    }

    #[test]
    fn context_prioritizes_active_whole_records_and_keeps_omitted_refs() {
        let mut m = fresh("t");
        let d = decision();
        let e = evidence();
        m.advance(&d, Some(&e)).unwrap();
        let first = m.state()["hypotheses"][0].clone();
        for i in 1..15 {
            let mut next = e.clone();
            next["samples"].as_array_mut().unwrap()[1]["flux"] = V::Int(10 + i);
            m.advance(&d, Some(&next)).unwrap();
        }
        let last = m.state()["hypotheses"][14].clone();
        m.advance(&abandon(&last), None).unwrap();
        let view = m.context(4).unwrap();
        assert_eq!(view, m.context(4).unwrap());
        assert!(view.to_string().len() <= MAX_MEMORY);
        let items = view["hypotheses"].as_array().unwrap();
        assert_eq!(items[0], m.state()["hypotheses"][13]);
        assert!(!items.contains(&first));
        assert!(!items.contains(&last));
        assert!(m.validate(&abandon(&first)).is_ok());
        assert!(m.context((1usize << 31) + 1).is_err());
    }

    #[test]
    fn full_prompt_recency_uses_actual_encoded_bytes() {
        let base = obj([("brief", V::from("brief"))]);
        let rows = vec![V::from("a"), V::from("é".repeat(12)), V::from("b")];
        let view = |limit| bounded_view(base.clone(), &rows, limit);
        let full = view(usize::MAX).unwrap();
        let size = full.to_string().len();
        assert_eq!(view(size).unwrap(), full);
        assert_eq!(view(size - 1).unwrap()["observations"], V::Array(rows[1..].to_vec()));
        assert_eq!(view(size - 10).unwrap()["observations"], arr([rows[2].clone()]));
        assert!(view(0).is_err());
        assert!(bounded_view(base.clone(), &[V::Float(f64::NAN)], size).is_err());
    }

    #[test]
    fn scoped_replay_twice_produces_identical_views_and_assessments() {
        let mut m = fresh("trial");
        let d = decision();
        let e = evidence();
        m.advance_scoped("trial", 0, &d, Some(&e)).unwrap();
        let retire = abandon(&m.state()["hypotheses"][0]);
        m.advance_scoped("trial", 1, &retire, None).unwrap();
        let stop = obj([
            ("op", V::from("abstain")),
            ("refs", retire["refs"].clone()),
            ("reason", V::from("Too few measurements")),
        ]);
        m.advance_scoped("trial", 2, &stop, None).unwrap();
        assert_eq!(m.status(), "abstained");
        let wire = arr([arr([d, e]), arr([retire, V::Null]), arr([stop, V::Null])]).to_string();
        for _ in 0..2 {
            let mut replay = fresh("trial");
            let rows = parse(&wire).unwrap();
            for (turn, row) in rows.as_array().unwrap().iter().enumerate() {
                let observed = if row[1].is_null() { None } else { Some(&row[1]) };
                replay.advance_scoped("trial", turn, &row[0], observed).unwrap();
            }
            assert_eq!(replay.state(), m.state());
            assert_eq!(replay.context(0), m.context(0));
            assert_eq!(replay.projection(), m.projection());
        }
    }
}
