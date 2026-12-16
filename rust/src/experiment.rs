//! Assignment, external observation and blinded evaluation for the offline pilot.
//! No participant runtime is required to freeze a schedule or analyze verdicts.
//! The scorer gets only a canonical submission and replayed measurements.

use crate::json::{arr, digest, obj, Value as V};
use std::cmp::Ordering;
use std::collections::{BTreeMap, BTreeSet};

const ORDERS: [&str; 6] = ["ABC", "ACB", "BAC", "BCA", "CAB", "CBA"];
const FAULTS: [&str; 13] = [
    "retry", "retry", "retry", "abstain", "unknown", "alias", "malformed",
    "fallback", "missing_result", "missing_replay", "", "", "crash",
];
const METRICS: [&str; 7] = [
    "cost", "cpu_seconds", "data_bytes", "gpu_seconds", "memory_bytes", "tokens", "wall_seconds",
];
const CONTRASTS: [(&str, &str, &str, &str); 3] = [
    ("C-B", "C", "B", "primary"),
    ("B-A", "B", "A", "secondary"),
    ("C-A", "C", "A", "secondary"),
];
const ALPHA: f64 = 0.05;
const MARGIN: f64 = 0.05;

// Library callers can supply non-finite floats that the wire parser rejects.
// Avoid the infallible Display conversion on untrusted commitments.
fn checked_digest(value: &V) -> Result<String, String> {
    use std::fmt::Write;
    let mut bytes = String::new();
    write!(&mut bytes, "{value}").map_err(|_| "invalid JSON in observer commitment")?;
    Ok(crate::json::sha256(bytes.as_bytes()))
}

fn text(value: &V) -> Result<&str, String> {
    value.as_str().filter(|s| !s.is_empty()).ok_or_else(|| "expected nonempty string".into())
}

fn hash(value: &V) -> Result<&str, String> {
    let s = text(value)?;
    if s.len() != 64 || s.bytes().all(|b| b == b'0')
        || !s.bytes().all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
    {
        return Err("invalid or placeholder digest".into());
    }
    Ok(s)
}

fn array(value: &V) -> Result<&[V], String> {
    value.as_array().map(|xs| &xs[..]).ok_or_else(|| "expected list".into())
}

/// Bind each independently generated delivery to three private sessions. Sorting
/// on the canonical [seed, [arm, arm, arm]] digest matches executor.schedule.
pub fn schedule(seed: u32, adverse: bool, nonce: &str, scenes: &[V]) -> Result<Vec<V>, String> {
    if scenes.len() != 6 || nonce.len() != 32 || !nonce.bytes().all(|b| b.is_ascii_alphanumeric()) {
        return Err("invalid offline campaign parameters".into());
    }
    let mut orders = ORDERS;
    orders.sort_by_cached_key(|order| {
        let arms = arr(order.chars().map(|c| V::from(c.to_string())));
        digest(&arr([seed.into(), arms]))
    });
    let mut jobs = Vec::with_capacity(18);
    for (block, order) in orders.iter().enumerate() {
        let input = hash(&scenes[block]["input_sha256"])?;
        let truth = &scenes[block]["truth"];
        if hash(&truth["input_sha256"])? != input {
            return Err("hidden key belongs to another input".into());
        }
        let truth_pin = checked_digest(truth)?;
        for arm in order.chars() {
            let i = jobs.len();
            let session = digest(&arr([nonce.into(), i.into()]));
            let fault = FAULTS.get(i).filter(|s| adverse && !s.is_empty());
            jobs.push(obj([
                ("index", i.into()), ("block", block.into()), ("arm", arm.to_string().into()),
                ("session", session.into()), ("tools", (arm != 'A').into()),
                ("input_sha256", input.into()), ("truth_sha256", truth_pin.clone().into()),
                ("scenario", fault.map_or(V::Null, |s| (*s).into())),
            ]));
        }
    }
    Ok(jobs)
}

fn metric(name: &str, value: &V) -> Result<Option<V>, String> {
    match value {
        V::Null => Ok(None),
        V::Int(n) if *n >= 0 => Ok(Some(value.clone())),
        V::Float(n) if (name == "cost" || name.ends_with("_seconds"))
            && n.is_finite() && *n >= 0.0 => {
            // The observer compares JSON decimal values. Large binary floats
            // are integral but may differ from their printed decimal integer.
            if *n >= (1u64 << 53) as f64 {
                if let Ok(integer) = n.to_string().parse::<i64>() {
                    return Ok(Some(V::Int(integer)));
                }
            }
            Ok(Some(value.clone()))
        }
        _ => Err(format!("invalid measurement for {name}")),
    }
}

fn check_limits(limits: &V) -> Result<(), String> {
    if limits.as_object().map(|m| m.len()) != Some(METRICS.len()) {
        return Err("seven common limits required".into());
    }
    for key in METRICS {
        let cap = metric(key, &limits[key])?.ok_or("missing common limit")?;
        if cap.as_f64() == Some(0.0) && !matches!(key, "gpu_seconds" | "cost") {
            return Err(format!("zero ceiling for {key}"));
        }
    }
    Ok(())
}

fn same_policy(item: &V, limits: &V) -> bool {
    item.get("rerun").map_or(true, |v| v == &V::Bool(false))
        && item.get("limits").map_or(true, |v| v == limits)
        && item.get("tools").is_none_or(|v| v == &V::Bool(item["arm"].as_str() != Some("A")))
}

fn assignments(jobs: &[V], limits: &V) -> Result<V, String> {
    if jobs.is_empty() || jobs.len() % 18 != 0 {
        return Err("incomplete six-order cycle".into());
    }
    let mut sessions = BTreeSet::new();
    let mut schedule = Vec::with_capacity(jobs.len());
    for (i, job) in jobs.iter().enumerate() {
        let arm = text(&job["arm"])?;
        let block = i / 3;
        let input = hash(&job["input_sha256"])?;
        if job["index"] != V::from(i) || job["block"] != V::from(block)
            || !matches!(arm, "A" | "B" | "C")
            || !sessions.insert(hash(&job["session"])?)
            || input != hash(&jobs[block * 3]["input_sha256"])?
            || job.get("truth_sha256").map(hash).transpose()?
                != jobs[block * 3].get("truth_sha256").map(hash).transpose()?
            || !same_policy(job, limits)
        {
            return Err("invalid allocation, shared session, rerun or unequal grant".into());
        }
        schedule.push(obj([
            ("index", i.into()), ("block", block.into()), ("arm", arm.into()),
            ("session", job["session"].clone()), ("input_sha256", input.into()),
        ]));
    }
    for cycle in schedule.chunks_exact(18) {
        let mut orders = BTreeSet::new();
        for triple in cycle.chunks_exact(3) {
            let mut order = String::new();
            for job in triple {
                order.push_str(text(&job["arm"])?);
            }
            if !ORDERS.contains(&order.as_str()) || !orders.insert(order) {
                return Err("unbalanced cycle".into());
            }
        }
    }
    Ok(schedule.into())
}

/// The controller embeds this value in its pinned manifest before first grant.
pub fn freeze(jobs: &[V], limits: &V) -> Result<V, String> {
    check_limits(limits)?;
    Ok(obj([
        ("schema", "paired-pilot.v1".into()),
        ("assignments", assignments(jobs, limits)?),
        ("limits", limits.clone()),
        ("contrasts", obj(CONTRASTS.map(|(label, _, _, role)| (label, role.into())))),
        ("alpha", ALPHA.into()),
        ("interval", "two-sided weighted Hoeffding by input_sha256".into()),
        ("criterion", "primary lower bound strictly above margin".into()),
        ("margin", MARGIN.into()),
        ("endpoint", "unassisted verified completion with replay within all caps".into()),
        ("missing", "failure in assigned denominator".into()),
        ("censor", "last observed wall time".into()),
        ("reruns", "none; same-session resume with cumulative charges only".into()),
        ("pilot_only", true.into()),
        ("power_design", arr(DESIGNS.map(|d| d.design()))),
    ]))
}

/// Immutable exterior view of one replayed slot. `delivered` is the last settled
/// receipt's cumulative wall time, excluding subsequent sealing overhead.
pub struct Observation<'a> {
    pub job: &'a V,
    pub outcome: &'a V,
    pub history: &'a [V],
    pub samples: &'a [V],
    pub memory: &'a V,
    pub accounting: &'a V,
    pub records: &'a [V],
    pub delivered: &'a V,
}

fn counts<'a>(items: impl IntoIterator<Item = &'a str>) -> V {
    let mut totals = BTreeMap::<String, usize>::new();
    for name in items {
        *totals.entry(name.to_owned()).or_default() += 1;
    }
    V::Object(totals.into_iter().map(|(k, n)| (k, n.into())).collect())
}

fn projection(arm: &str, memory: &V) -> Result<V, String> {
    if arm != "C" {
        if !memory.is_null() {
            return Err("private harness state outside C".into());
        }
        return Ok(V::Null);
    }
    let hypotheses = if memory.is_null() { &[][..] } else { array(&memory["hypotheses"])? };
    let field = |name: &str| -> Result<V, String> {
        let values = hypotheses.iter().map(|h| text(&h[name])).collect::<Result<Vec<_>, _>>()?;
        Ok(counts(values))
    };
    Ok(obj([
        ("hypotheses", hypotheses.len().into()),
        ("assessments", field("assessment")?), ("status", field("status")?),
    ]))
}

fn calibration(history: &[V]) -> Result<(bool, V), String> {
    let mut current = None;
    let mut passed = false;
    let mut tests = Vec::new();
    for event in history {
        let result = &event["result"];
        match text(&event["op"])? {
            "edit" | "restore" => {
                current = Some(hash(&result["digest"])?);
                passed = false;
            }
            "test" => {
                let ok = result["passed"].as_bool().ok_or("invalid project test")?;
                tests.push(ok.into());
                passed = ok && current == Some(hash(&result["digest"])?);
            }
            _ => {}
        }
    }
    Ok((passed, V::Array(tests)))
}

fn closed(value: &V, keys: &[&str]) -> bool {
    value.as_object().is_some_and(|m| m.len() == keys.len() && keys.iter().all(|k| m.contains_key(*k)))
}

// Recheck the blind boundary even after the controller has replayed receipts.
// No route, metadata, project, fault label or memory is forwarded to the scorer.
fn canonical(samples: &[V], submission: &V) -> Result<(), String> {
    if !closed(submission, &["op", "value", "refs"])
        || submission["op"].as_str() != Some("submit")
        || !matches!(submission["value"], V::Null | V::Int(-12..=12))
    {
        return Err("noncanonical submission".into());
    }
    let refs = array(&submission["refs"])?;
    if !(1..=64).contains(&refs.len()) || samples.len() > 64 {
        return Err("invalid evidence length".into());
    }
    let mut seen = BTreeSet::new();
    for citation in refs {
        if !seen.insert(hash(citation)?) {
            return Err("duplicate citation".into());
        }
    }
    for record in samples {
        if !closed(record, &["input_sha256", "start", "stop", "stride", "samples"])
            || record["start"].as_i64().is_none() || record["stop"].as_i64().is_none()
            || record["stride"].as_i64().is_none()
        {
            return Err("noncanonical measurement".into());
        }
        hash(&record["input_sha256"])?;
        let points = array(&record["samples"])?;
        if points.len() > 25 || points.iter().any(|p| {
            !closed(p, &["dx", "flux", "uncertainty", "count"])
                || p["dx"].as_i64().is_none() || p["count"].as_u64().is_none()
                || p["flux"].as_f64().is_none() || p["uncertainty"].as_f64().is_none()
        }) {
            return Err("noncanonical measurement samples".into());
        }
    }
    Ok(())
}

fn assess(
    status: &str,
    submission: &V,
    samples: Option<&[V]>,
    calibrated: bool,
    score: impl FnOnce(&[V], &V) -> Result<V, String>,
) -> Result<(V, V), String> {
    if status != "submitted" {
        return Ok((status.into(), V::Null));
    }
    if submission.is_null() {
        return Ok(("missing_result".into(), V::Null));
    }
    let Some(observations) = samples else {
        return Ok(("missing_replay".into(), V::Null));
    };
    canonical(observations, submission)?;
    let verdict = score(observations, submission)?;
    let reason = if verdict["passed"] != V::Bool(true) || verdict["replay_success"] != V::Bool(true) {
        "failed_checks".into()
    } else if !calibrated {
        "failed_calibration".into()
    } else {
        V::Null
    };
    Ok((reason, verdict))
}

// Count claims, not reservations. A killed worker with no trusted bill has a
// real attempt but no receipt. Subset token counters must never be added twice.
fn audit_claims(records: &[V], accounting: &V, measured: &V, pending: bool) -> Result<usize, String> {
    const COUNTERS: [&str; 4] = ["input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens"];
    let (mut claims, mut attempts, mut receipts, mut retries) = (0usize, 0usize, 0usize, 0usize);
    let mut usage = [0u64; 4];
    let mut cost = 0u64;
    let mut outstanding = V::Null;
    for (i, record) in records.iter().enumerate() {
        let stage = text(&record["stage"])?;
        if stage != "settled" && i + 1 != records.len() {
            return Err("nonterminal unresolved action".into());
        }
        if stage == "prepared" {
            continue;
        }
        let request = &record["request"];
        let kind = text(&request["kind"])?;
        claims += 1;
        if stage != "settled" {
            if !matches!(stage, "claimed" | "recorded") {
                return Err("unknown journal stage".into());
            }
            outstanding = obj(["action", "kind", "hold"].map(|key| (key, request[key].clone())));
        }
        if matches!(kind, "provider" | "retry") {
            attempts += 1;
            retries += (kind == "retry") as usize;
            if stage == "settled" {
                receipts += 1;
                let result = &record["receipt"]["result"];
                let bill = &result["transport"]["usage"];
                let mut turn = [0u64; 4];
                for (count, name) in turn.iter_mut().zip(COUNTERS) {
                    *count = bill[name].as_u64().ok_or("missing token counter")?;
                }
                // Later turns must not mask an impossible subset on this bill.
                if turn[2] > turn[0] || turn[3] > turn[1] {
                    return Err("invalid per-turn token subset".into());
                }
                for (sum, count) in usage.iter_mut().zip(turn) {
                    *sum = sum.checked_add(count).ok_or("token overflow")?;
                }
                cost = cost.checked_add(result["cost"].as_u64().ok_or("missing turn price")?)
                    .ok_or("cost overflow")?;
            }
        }
    }
    let total = usage[0].checked_add(usage[1]).ok_or("token overflow")?;
    let known = |key: &str| if pending { V::Null } else { measured[key].clone() };
    if accounting["claims"] != V::from(claims) || accounting["attempts"] != V::from(attempts)
        || accounting["receipts"] != V::from(receipts) || accounting["outstanding"] != outstanding
        || pending == outstanding.is_null() || usage[2] > usage[0] || usage[3] > usage[1]
        || COUNTERS.iter().zip(usage).any(|(name, n)| accounting["observed_usage"][*name].as_u64() != Some(n))
        || measured["tokens"].as_u64() != Some(total) || measured["cost"].as_u64() != Some(cost)
        || accounting["total_tokens"] != known("tokens")
        || accounting["total_cost"] != known("cost")
    {
        return Err("journal and observed charges disagree".into());
    }
    Ok(retries)
}

/// Score first, then join the opaque verdict to the assignment and observer.
/// The controller suppresses one side of a delivery for the two omission cases.
pub fn row(
    view: Observation<'_>,
    score: impl FnOnce(&[V], &V) -> Result<V, String>,
) -> Result<V, String> {
    let Observation { job, outcome, history, samples, memory, accounting, records, delivered } = view;
    let status = text(&outcome["status"])?;
    let scenario = job["scenario"].as_str();
    let submission = if scenario == Some("missing_result") { &V::Null } else { &outcome["submission"] };
    let observations = (scenario != Some("missing_replay")).then_some(samples);
    let (calibrated, tests) = calibration(history)?;
    let pending = status == "pending";
    let measured = &outcome["observed"];
    let retries = audit_claims(records, accounting, measured, pending)?;
    let projection = projection(text(&job["arm"])?, memory)?;
    let mut probes = Vec::new();
    for observation in samples {
        if observation["input_sha256"] != job["input_sha256"] {
            return Err("measurement bound to another assignment".into());
        }
        for sample in array(&observation["samples"])? {
            probes.push(sample["dx"].clone());
        }
    }
    let evidence = checked_digest(&arr([arr(records.iter().cloned()), outcome.clone()]))?;
    let (reason, verdict) = assess(status, submission, observations, calibrated, score)?;
    let success = reason.is_null();
    Ok(obj([
        ("success", success.into()), ("verdict", verdict), ("reason", reason),
        ("index", job["index"].clone()), ("block", job["block"].clone()),
        ("arm", job["arm"].clone()), ("session", job["session"].clone()),
        ("input_sha256", job["input_sha256"].clone()), ("interventions", 0.into()),
        ("observed", measured.clone()), ("pending", pending.into()),
        ("tests", tests), ("probes", probes.into()),
        ("time_to_valid", if success { delivered.clone() } else { V::Null }),
        ("censored_at", if success { V::Null } else { measured["wall_seconds"].clone() }),
        ("actions", accounting["claims"].clone()), ("retries", retries.into()),
        ("evidence", evidence.into()), ("steps", history.len().into()),
        ("measurements", samples.len().into()), ("accounting", accounting.clone()),
        ("projection", projection),
        ("verified_answer", if success { submission.clone() } else { V::Null }),
    ]))
}

/// Derive the endpoint from the verdict and all seven observed counters. A
/// claimed success alone can never create a valid paired observation.
fn trial(job: &V, result: Option<&V>, limits: &V) -> Result<V, String> {
    let missing_row = obj([
        ("reason", "missing_row".into()), ("success", false.into()), ("pending", false.into()),
    ]);
    let row = result.unwrap_or(&missing_row);
    if result.is_some() && (row["block"] != job["block"] || row["arm"] != job["arm"]
        || ["index", "input_sha256"].iter().any(|k| row.get(k).is_some_and(|v| v != &job[*k]))
        || !same_policy(row, limits))
    {
        return Err("assignment drift or rerun".into());
    }
    let pending = row["pending"].as_bool().ok_or("missing pending flag")?;
    let claimed = row["success"].as_bool().ok_or("missing success flag")?;
    let verdict = &row["verdict"];
    let assisted = &row["interventions"];
    let counters = &row["observed"];
    if !verdict.is_null() && verdict.as_object().is_none()
        || !assisted.is_null() && assisted.as_u64().is_none()
        || !counters.is_null() && !counters.as_object().is_some_and(|m| {
            m.keys().all(|key| METRICS.contains(&key.as_str()))
        })
    {
        return Err("invalid observer record".into());
    }
    let mut missing = Vec::new();
    let mut exceeded = Vec::new();
    for key in METRICS {
        let cap = metric(key, &limits[key])?.ok_or("missing limit")?;
        let Some(value) = metric(key, &counters[key])? else {
            missing.push(V::from(key));
            continue;
        };
        if value.numeric_cmp(&cap) == Some(Ordering::Greater) {
            exceeded.push(V::from(key));
        }
    }
    let wall = metric("wall_seconds", &counters["wall_seconds"])?;
    let first = metric("wall_seconds", &row["time_to_valid"])?;
    let censor = metric("wall_seconds", &row["censored_at"])?;
    if first.as_ref().zip(wall.as_ref()).is_some_and(|(t, w)| t.numeric_cmp(w) == Some(Ordering::Greater))
        || censor.is_some_and(|t| first.is_some()
            || wall.as_ref().is_none_or(|w| t.numeric_cmp(w) != Some(Ordering::Equal)))
    {
        return Err("invalid event or censoring time".into());
    }
    let reason = if !row["reason"].is_null() {
        let label = text(&row["reason"])?;
        if (label == "pending") != pending {
            return Err("inconsistent pending flag".into());
        }
        label.into()
    } else if pending {
        "pending".into()
    } else if assisted.is_null() {
        "unknown_interventions".into()
    } else if assisted != &V::Int(0) {
        "assisted".into()
    } else if !exceeded.is_empty() {
        "over_limit".into()
    } else if !missing.is_empty() {
        "missing_metric".into()
    } else if verdict.is_null() {
        "missing_result".into()
    } else if verdict["replay_success"] != V::Bool(true) {
        "unverified_replay".into()
    } else if !claimed || verdict["passed"] != V::Bool(true) {
        "failed_checks".into()
    } else if first.is_none() {
        "missing_event_time".into()
    } else {
        V::Null
    };
    let success = reason.is_null();
    Ok(obj([
        ("block", job["block"].clone()), ("arm", job["arm"].clone()),
        ("success", success.into()), ("reason", reason), ("pending", pending.into()),
        ("unscored", verdict.is_null().into()), ("interventions", assisted.clone()),
        ("missing_metrics", missing.into()), ("exceeded", exceeded.into()),
        ("cost", counters["cost"].clone()),
        ("time_to_valid", if success { row["time_to_valid"].clone() } else { V::Null }),
        ("censored_at", if success { V::Null } else { counters["wall_seconds"].clone() }),
    ]))
}

fn radius(squared_weights: f64) -> f64 {
    (2.0 * (2.0 / ALPHA).ln() * squared_weights).sqrt()
}

// The oracle uses integer endpoints when a bound clips the interval.
fn interval(center: f64, half_width: f64, floor: i64) -> V {
    let low = center - half_width;
    let high = center + half_width;
    arr([
        if low <= floor as f64 { V::Int(floor) } else { V::Float(low) },
        if high >= 1.0 { V::Int(1) } else { V::Float(high) },
    ])
}

// MT19937 with a single 32-bit seed word, matching Random(seed).random()
// for the frozen planning simulations. No external RNG or pilot data.
struct PlanningRng {
    state: [u32; 624],
    index: usize,
}

impl PlanningRng {
    fn new(seed: u32) -> Self {
        let mut state = [0u32; 624];
        state[0] = 19650218;
        for i in 1..624 {
            let x = state[i - 1];
            state[i] = (x ^ (x >> 30)).wrapping_mul(1812433253).wrapping_add(i as u32);
        }
        let mut i = 1;
        for (rounds, factor) in [(624, 1664525), (623, 1566083941)] {
            for _ in 0..rounds {
                let x = state[i - 1];
                let mixed = state[i] ^ (x ^ (x >> 30)).wrapping_mul(factor);
                state[i] = if rounds == 624 {
                    mixed.wrapping_add(seed)
                } else {
                    mixed.wrapping_sub(i as u32)
                };
                i += 1;
                if i == 624 {
                    state[0] = state[623];
                    i = 1;
                }
            }
        }
        state[0] = 1 << 31;
        Self { state, index: 624 }
    }

    fn word(&mut self) -> u32 {
        if self.index == 624 {
            for i in 0..624 {
                let x = (self.state[i] & 0x8000_0000) | (self.state[(i + 1) % 624] & 0x7fff_ffff);
                self.state[i] = self.state[(i + 397) % 624] ^ (x >> 1)
                    ^ if x & 1 == 1 { 0x9908_b0df } else { 0 };
            }
            self.index = 0;
        }
        let mut x = self.state[self.index];
        self.index += 1;
        x ^= x >> 11;
        x ^= (x << 7) & 0x9d2c_5680;
        x ^= (x << 15) & 0xefc6_0000;
        x ^ (x >> 18)
    }

    fn uniform(&mut self) -> f64 {
        let high = (self.word() >> 5) as u64;
        let low = (self.word() >> 6) as u64;
        ((high << 26) + low) as f64 / ((1u64 << 53) as f64)
    }
}

#[derive(Clone, Copy)]
struct Design {
    seed: u32,
    blocks: usize,
    win: f64,
    loss: f64,
}

const DRAWS: usize = 1000;
const DESIGNS: [Design; 3] = [
    Design { seed: 101, blocks: 6, win: 0.30, loss: 0.05 },
    Design { seed: 202, blocks: 300, win: 0.30, loss: 0.05 },
    Design { seed: 202, blocks: 300, win: 0.15, loss: 0.15 },
];

impl Design {
    fn design(self) -> V {
        obj([
            ("seed", self.seed.into()), ("blocks", self.blocks.into()), ("draws", DRAWS.into()),
            ("win", self.win.into()), ("loss", self.loss.into()),
        ])
    }

    fn simulate(self) -> V {
        let mut rng = PlanningRng::new(self.seed);
        let r = radius(1.0 / self.blocks as f64);
        let mut hits = 0;
        for _ in 0..DRAWS {
            let mut net = 0;
            for _ in 0..self.blocks {
                let u = rng.uniform();
                net += if u < self.win { 1 } else if u < self.win + self.loss { -1 } else { 0 };
            }
            if net as f64 / self.blocks as f64 - r > MARGIN {
                hits += 1;
            }
        }
        let power = hits as f64 / DRAWS as f64;
        let error = ((2.0 / ALPHA).ln() / (2.0 * DRAWS as f64)).sqrt();
        let mut result = self.design();
        result["hits"] = hits.into();
        result["power"] = power.into();
        result["mc_interval"] = interval(power, error, 0);
        result
    }
}

// The fixture tariff is integral. For independent statistical inputs preserve
// decimal charges as a scaled integer until reporting ratios.
fn observed_cost(group: &[&V]) -> Result<(V, i128, u32), String> {
    let mut any = false;
    let mut fractional = false;
    let mut subtotal = 0i128;
    let mut places = 0u32;
    for row in group {
        if row["cost"].is_null() {
            continue;
        }
        any = true;
        fractional |= matches!(row["cost"], V::Float(_));
        let value = match &row["cost"] {
            V::Float(x) => x.to_string(),
            V::Int(x) => x.to_string(),
            _ => return Err("invalid price".into()),
        };
        let scale = value.split_once('.').map_or(0, |(_, suffix)| suffix.len() as u32);
        let units: i128 = value.replace('.', "").parse().map_err(|_| "invalid charge")?;
        let align = |amount: i128, n: u32| -> Result<i128, String> {
            amount.checked_mul(10i128.checked_pow(n).ok_or("price precision overflow")?)
                .ok_or_else(|| "price overflow".into())
        };
        let digits = places.max(scale);
        subtotal = align(subtotal, digits - places)?.checked_add(align(units, digits - scale)?)
            .ok_or("price overflow")?;
        places = digits;
    }
    let reported = if !any {
        V::Null
    } else if fractional {
        V::Float(cost_ratio(subtotal, places, 1))
    } else {
        V::Int(i64::try_from(subtotal).map_err(|_| "cost overflow")?)
    };
    Ok((reported, subtotal, places))
}

// Divide before rounding the scaled sum. In particular, six 0.1 charges
// yield 0.1 per assignment even though binary64 0.6 / 6 rounds down.
fn cost_ratio(units: i128, places: u32, count: usize) -> f64 {
    if let Some(denom) = 10i64.checked_pow(places).and_then(|d| d.checked_mul(count as i64)) {
        return crate::json::integer_ratio(units, denom);
    }
    // An unusually fine decimal scale can overflow the integer denominator.
    // Expand the quotient before applying that scale. Its denominator is at
    // most usize::MAX, so 256 places suffice even at a binary64 midpoint.
    let divisor = count as i128;
    let mut decimal = format!("{}.", units / divisor);
    let mut remainder = units % divisor;
    for _ in 0..256 {
        remainder *= 10;
        decimal.push(char::from(b'0' + (remainder / divisor) as u8));
        remainder %= divisor;
        if remainder == 0 { break; }
    }
    format!("{decimal}e-{places}").parse().expect("formatted decimal")
}

fn arm(group: &[&V]) -> Result<(V, V), String> {
    let count = |test: fn(&V) -> bool| group.iter().filter(|r| test(r)).count();
    let successes = count(|r| r["success"] == V::Bool(true));
    let unknown = count(|r| r["pending"] == V::Bool(true) || r["cost"].is_null());
    let (subtotal, units, places) = observed_cost(group)?;
    let total = if unknown > 0 { V::Null } else { subtotal.clone() };
    let ratio = |n| if unknown > 0 || n == 0 { V::Null }
        else { V::Float(cost_ratio(units, places, n)) };
    let failures = counts(group.iter().filter_map(|r| r["reason"].as_str()));
    let missing = obj(METRICS.map(|name| {
        let occurrences = group.iter().filter(|row| {
            row["missing_metrics"].as_array().is_some_and(|values| values.contains(&V::from(name)))
        }).count();
        (name, occurrences.into())
    }));
    let mut summary = obj([
        ("assigned", group.len().into()), ("successes", successes.into()),
        ("unscored", count(|r| r["unscored"] == V::Bool(true)).into()),
        ("pending", count(|r| r["pending"] == V::Bool(true)).into()),
        ("observed_cost", subtotal), ("total_cost", total.clone()),
        ("cost_per_success", ratio(successes)),
    ]);
    let mut details = summary.clone();
    summary["missing_results"] = count(|r| r["reason"].as_str() == Some("missing_result")).into();
    summary["missing_replays"] = count(|r| r["reason"].as_str() == Some("missing_replay")).into();
    details["success_rate"] = (successes as f64 / group.len() as f64).into();
    details["failures"] = failures;
    details["censored"] = (group.len() - successes).into();
    details["unknown_censor_times"] = count(|r| {
        r["success"] == V::Bool(false) && r["censored_at"].is_null()
    }).into();
    details["unknown_interventions"] = count(|r| r["interventions"].is_null()).into();
    details["missing_metrics"] = missing;
    details["unknown_costs"] = unknown.into();
    details["cost_per_assigned"] = ratio(group.len());
    Ok((summary, details))
}

fn contrast(left: &[&V], right: &[&V], role: &str, r: f64) -> (V, V) {
    let mut missing = 0;
    let success = |row: &V| (row["success"] == V::Bool(true)) as i32;
    let differences: Vec<i32> = left.iter().zip(right).map(|(a, b)| {
        if a["unscored"] == V::Bool(true) || b["unscored"] == V::Bool(true) {
            missing += 1;
        }
        success(a) - success(b)
    }).collect();
    let n = differences.len() as f64;
    let mean = differences.iter().sum::<i32>() as f64 / n;
    let residual = differences.iter().map(|d| (*d as f64 - mean).powi(2)).sum::<f64>();
    let count = |value: i32| differences.iter().filter(|d| **d == value).count();
    let mut summary = obj([
        ("assigned_pairs", differences.len().into()),
        ("differences", arr(differences.iter().copied().map(V::from))),
        ("mean", mean.into()), ("missing_pairs", missing.into()),
    ]);
    let mut details = summary.clone();
    summary["standard_error"] = ((residual / (n - 1.0)).sqrt() / n.sqrt()).into();
    details["role"] = role.into();
    details["left_only"] = count(1).into();
    details["right_only"] = count(-1).into();
    details["ties"] = count(0).into();
    let lower = (mean - r).max(-1.0);
    details["interval"] = interval(mean, r, -1);
    details["threshold_met"] = if role == "primary" { (lower > MARGIN).into() } else { V::Null };
    (summary, details)
}

/// Join on the original session exactly once. Even absent rows stay in the
/// denominator, in block order, and unknown costs never become complete totals.
pub fn report(plan: &V, rows: &[V]) -> Result<V, String> {
    let jobs = array(&plan["assignments"])?;
    let limits = &plan["limits"];
    if &freeze(jobs, limits)? != plan {
        return Err("preregistration drift".into());
    }
    let mut by_id = BTreeMap::new();
    for row in rows {
        if by_id.insert(hash(&row["session"])?, row).is_some() {
            return Err("repeated session".into());
        }
    }
    let mut trials = Vec::with_capacity(jobs.len());
    let mut full = Vec::with_capacity(jobs.len());
    for job in jobs {
        let row = by_id.remove(hash(&job["session"])?);
        let derived = trial(job, row, limits)?;
        let mut detail = row.cloned().unwrap_or_else(|| job.clone());
        for key in ["success", "reason", "pending", "time_to_valid", "censored_at"] {
            detail[key] = derived[key].clone();
        }
        if derived["success"] == V::Bool(false) {
            detail["verified_answer"] = V::Null;
        }
        full.push(detail);
        trials.push(derived);
    }
    if !by_id.is_empty() {
        return Err("unassigned session".into());
    }
    let mut groups = BTreeMap::new();
    let (mut arms, mut stats_arms) = (obj([]), obj([]));
    for name in ["A", "B", "C"] {
        let group: Vec<_> = trials.iter().filter(|r| r["arm"].as_str() == Some(name)).collect();
        let (summary, details) = arm(&group)?;
        arms[name] = summary;
        stats_arms[name] = details;
        groups.insert(name, group);
    }
    let mut units = BTreeMap::new();
    for job in jobs.iter().step_by(3) {
        *units.entry(hash(&job["input_sha256"])?).or_insert(0usize) += 1;
    }
    let square_sum: f64 = units.values().map(|n| (*n as f64).powi(2)).sum();
    let r = radius(square_sum / (groups["A"].len() as f64).powi(2));
    let (mut contrasts, mut stats_contrasts) = (obj([]), obj([]));
    for (label, left, right, role) in CONTRASTS {
        let (summary, details) = contrast(&groups[left], &groups[right], role, r);
        contrasts[label] = summary;
        stats_contrasts[label] = details;
    }
    let statistics = obj([
        ("plan_sha256", digest(plan).into()), ("pilot_only", true.into()),
        ("distinct_inputs", units.len().into()), ("trials", trials.into()),
        ("arms", stats_arms), ("contrasts", stats_contrasts),
        ("power", arr(DESIGNS.map(Design::simulate))),
    ]);
    Ok(obj([
        ("trials", full.into()), ("arms", arms), ("contrasts", contrasts),
        ("statistics", statistics), ("live_ready", false.into()),
    ]))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn caps() -> V {
        obj([
            ("tokens", 10000.into()), ("cost", 100.into()), ("wall_seconds", 120.into()),
            ("cpu_seconds", 120.into()), ("gpu_seconds", 0.into()),
            ("memory_bytes", (1i64 << 30).into()), ("data_bytes", (1i64 << 28).into()),
        ])
    }

    fn jobs(seed: u32, adverse: bool) -> Vec<V> {
        let scenes: Vec<_> = (0..6).map(|i| {
            let input = V::from(digest(&V::from(i)));
            let truth = obj([("input_sha256", input.clone()), ("dx", V::Null), ("injected_flux", V::Null)]);
            obj([("input_sha256", input), ("truth", truth)])
        }).collect();
        schedule(seed, adverse, &"0".repeat(32), &scenes).unwrap()
    }

    fn verdict() -> V {
        obj([("passed", true.into()), ("replay_success", true.into())])
    }

    fn fixture() -> (V, Vec<V>) {
        let jobs = jobs(101, false);
        let plan = freeze(&jobs, &caps()).unwrap();
        let rows = jobs.into_iter().map(|mut job| {
            let mut used = caps();
            used["cost"] = 2.into();
            job["observed"] = used;
            job["pending"] = false.into();
            job["interventions"] = 0.into();
            job["time_to_valid"] = 3.into();
            job["verdict"] = verdict();
            job["success"] = true.into();
            job
        }).collect();
        (plan, rows)
    }

    #[test]
    fn canonical_python_schedule_and_frozen_design() {
        // Independent Python oracle on invented hashes digest(0)..digest(5).
        for (seed, order, pin) in [
            (101, "CABABCBCABACCBAACB", "5f994b05332beb9d861b9ccb305acecebc41cae055bde69646d9a264ef60fc98"),
            (202, "BCAACBCBABACABCCAB", "563310bacf310225236da7355f377166b1d6b7a8e6f5e256cc78f12ef56f7af3"),
        ] {
            let normal = jobs(seed, false);
            let adverse = jobs(seed, true);
            assert_eq!(digest(&freeze(&normal, &caps()).unwrap()), pin);
            assert_eq!(digest(&freeze(&adverse, &caps()).unwrap()), pin);
            assert_eq!(normal.len(), 18);
            for (i, arm) in order.chars().enumerate() {
                assert_eq!(normal[i]["arm"], V::from(arm.to_string()));
                assert_eq!(normal[i]["tools"], V::from(arm != 'A'));
                assert_eq!(normal[i]["scenario"], V::Null);
            }
            assert_eq!(adverse.iter().filter(|j| j["scenario"].as_str() == Some("retry")).count(), 3);
            assert_eq!(adverse[8]["scenario"], V::from("missing_result"));
            assert_eq!(adverse[9]["scenario"], V::from("missing_replay"));
            assert_eq!(adverse[12]["scenario"], V::from("crash"));
        }
    }

    #[test]
    fn rejects_shared_sessions_privilege_escalation_and_unbalanced_inputs() {
        let original = jobs(101, false);
        for (key, value) in [
            ("session", original[1]["session"].clone()),
            ("arm", original[1]["arm"].clone()),
            ("input_sha256", original[3]["input_sha256"].clone()),
            ("input_sha256", "0".repeat(64).into()),
            ("tools", false.into()), ("limits", obj([])), ("rerun", true.into()),
        ] {
            let mut changed = original.clone();
            changed[0][key] = value;
            assert!(freeze(&changed, &caps()).is_err(), "{key}");
        }
        assert!(freeze(&original[1..], &caps()).is_err());
        let mut invalid = caps();
        invalid["cost"] = V::Null;
        assert!(freeze(&original, &invalid).is_err());
        invalid["cost"] = 0.into();
        assert!(freeze(&original, &invalid).is_ok());
        invalid["wall_seconds"] = 0.into();
        assert!(freeze(&original, &invalid).is_err());
    }

    #[test]
    fn calibration_expires_on_edit_or_restore() {
        let event = |op: &str, n: i32| obj([
            ("op", op.into()),
            ("result", obj([("digest", digest(&V::from(n)).into()), ("passed", true.into())])),
        ]);
        let mut history = vec![event("edit", 1), event("test", 1)];
        assert!(calibration(&history).unwrap().0);
        for op in ["edit", "restore"] {
            history.push(event(op, 2));
            assert!(!calibration(&history).unwrap().0);
            history.push(event("test", 1));
            assert!(!calibration(&history).unwrap().0);
            history.push(event("test", 2));
            assert!(calibration(&history).unwrap().0);
        }
        assert!(projection("A", &obj([])).is_err());
        assert!(projection("B", &obj([])).is_err());
        assert_eq!(projection("C", &V::Null).unwrap()["hypotheses"], V::Int(0));
    }

    #[test]
    fn omission_and_metadata_never_reach_blind_scorer() {
        let mut submission = obj([
            ("op", "submit".into()), ("value", V::Null),
            ("refs", arr([digest(&V::Int(7)).into()])),
        ]);
        let never = |_: &[V], _: &V| -> Result<V, String> { panic!("unexpected scoring") };
        for (status, answer, observations, reason) in [
            ("abstained", &V::Null, None, "abstained"),
            ("submitted", &V::Null, Some(&[][..]), "missing_result"),
            ("submitted", &submission, None, "missing_replay"),
        ] {
            let result = assess(status, answer, observations, true, never).unwrap();
            assert_eq!(result, (V::from(reason), V::Null));
        }
        let (reason, _) = assess("submitted", &submission, Some(&[]), false, |_, _| Ok(verdict())).unwrap();
        assert_eq!(reason, V::from("failed_calibration"));
        let leaked = obj([("route", "stack".into())]);
        assert!(assess("submitted", &submission, Some(&[leaked]), true, never).is_err());
        submission["session"] = "secret".into();
        assert!(assess("submitted", &submission, Some(&[]), true, never).is_err());
    }

    #[test]
    fn claims_do_not_include_cancelled_reservations_or_double_count_subsets() {
        let usage = obj([
            ("input_tokens", 4.into()), ("output_tokens", 3.into()),
            ("cached_tokens", 2.into()), ("reasoning_tokens", 1.into()),
        ]);
        let bill = obj([("transport", obj([("usage", usage.clone())])), ("cost", 2.into())]);
        let turn = obj([
            ("stage", "settled".into()), ("request", obj([("kind", "provider".into())])),
            ("receipt", obj([("result", bill)])),
        ]);
        let hold = obj([("kind", "retry".into()), ("action", "retry1".into()), ("hold", caps())]);
        let mut records = vec![
            turn, obj([("stage", "prepared".into()), ("request", hold.clone())]),
        ];
        let mut account = obj([
            ("claims", 1.into()), ("attempts", 1.into()), ("receipts", 1.into()),
            ("observed_usage", usage), ("outstanding", V::Null),
            ("total_cost", 2.into()), ("total_tokens", 7.into()),
        ]);
        let observed = obj([("tokens", 7.into()), ("cost", 2.into())]);
        assert_eq!(audit_claims(&records, &account, &observed, false).unwrap(), 0);
        records[1]["stage"] = "claimed".into();
        assert!(audit_claims(&records, &account, &observed, true).is_err());
        account["claims"] = 2.into();
        account["attempts"] = 2.into();
        account["outstanding"] = hold;
        account["total_cost"] = V::Null;
        account["total_tokens"] = V::Null;
        assert_eq!(audit_claims(&records, &account, &observed, true).unwrap(), 1);
        account["observed_usage"]["cached_tokens"] = 3.into();
        assert!(audit_claims(&records, &account, &observed, true).is_err());
    }

    #[test]
    fn lost_claim_projects_partial_evidence_without_scoring() {
        let schedule = jobs(101, false);
        let job = &schedule[0];
        let request = obj([
            ("action", "lost".into()), ("kind", "setup".into()), ("hold", caps()),
        ]);
        let records = [obj([("stage", "claimed".into()), ("request", request.clone())])];
        let mut measured = caps();
        measured["cost"] = 0.into();
        measured["tokens"] = 0.into();
        let outcome = obj([("status", "pending".into()), ("observed", measured)]);
        let usage = obj(["input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens"]
            .map(|name| (name, 0.into())));
        let accounting = obj([
            ("claims", 1.into()), ("attempts", 0.into()), ("receipts", 0.into()),
            ("observed_usage", usage), ("outstanding", request),
            ("total_cost", V::Null), ("total_tokens", V::Null),
        ]);
        let observation = Observation {
            job, outcome: &outcome, history: &[], samples: &[], memory: &V::Null,
            accounting: &accounting, records: &records, delivered: &V::Null,
        };
        let trial = row(observation, |_, _| panic!("pending claim cannot be scored")).unwrap();
        assert_eq!(trial["projection"]["hypotheses"], V::Int(0));
        assert_eq!(trial["accounting"]["total_cost"], V::Null);
        assert_eq!(trial["time_to_valid"], V::Null);
        assert_eq!(trial["censored_at"], V::Int(120));
        assert_eq!(trial["reason"], V::from("pending"));
        assert_eq!(trial["actions"], V::Int(1));
        assert_eq!(trial["success"], V::Bool(false));
    }

    #[test]
    fn planned_random_stream_and_hits_match_seeded_reference() {
        assert_eq!(interval(0.0, 1.2, -1), arr([V::Int(-1), V::Int(1)]));
        assert_eq!(interval(0.0, 0.2, 0), arr([V::Int(0), V::Float(0.2)]));
        assert_eq!(PlanningRng::new(101).uniform(), 0.5811521325045647);
        assert_eq!(PlanningRng::new(202).uniform(), 0.7638815744633954);
        for (design, hits) in DESIGNS.into_iter().zip([0, 896, 0]) {
            assert_eq!(design.simulate()["hits"], V::Int(hits));
        }
    }

    #[test]
    fn pairs_hold_original_order_and_missing_costs_remain_unknown() {
        let (plan, mut rows) = fixture();
        // Seed 101: C,A,B then A,B,C. Lose the first C and the next B.
        rows[4]["pending"] = true.into();
        rows[4]["verdict"] = V::Null;
        rows.remove(0);
        rows.reverse();
        let out = report(&plan, &rows).unwrap();
        let stats = &out["statistics"];
        assert_eq!(array(&out["trials"]).unwrap().len(), 18);
        assert_eq!(stats["contrasts"]["C-B"]["role"], V::from("primary"));
        assert_eq!(stats["contrasts"]["C-B"]["differences"], arr([-1, 1, 0, 0, 0, 0].map(V::from)));
        assert_eq!(stats["contrasts"]["C-B"]["missing_pairs"], V::Int(2));
        assert_eq!(stats["contrasts"]["B-A"]["threshold_met"], V::Null);
        assert_eq!(stats["arms"]["C"]["failures"]["missing_row"], V::Int(1));
        assert_eq!(stats["arms"]["C"]["observed_cost"], V::Int(10));
        assert_eq!(stats["arms"]["B"]["observed_cost"], V::Int(12));
        for arm in ["B", "C"] {
            assert_eq!(stats["arms"][arm]["assigned"], V::Int(6));
            assert_eq!(stats["arms"][arm]["total_cost"], V::Null);
            assert_eq!(stats["arms"][arm]["cost_per_assigned"], V::Null);
            assert_eq!(stats["arms"][arm]["cost_per_success"], V::Null);
        }
        assert_eq!(stats["arms"]["A"]["total_cost"], V::Int(12));
        assert_eq!(stats["arms"]["A"]["cost_per_success"], V::Float(2.0));
        assert_eq!(out["live_ready"], V::Bool(false));
    }

    #[test]
    fn endpoint_requires_every_limit_replay_and_unassisted_delivery_time() {
        let (plan, mut rows) = fixture();
        for (i, key) in METRICS.iter().copied().enumerate() {
            let cap = plan["limits"][key].as_i64().unwrap();
            rows[i]["observed"][key] = (cap + 1).into();
        }
        rows[7]["observed"]["cost"] = V::Null;
        rows[8]["verdict"]["replay_success"] = V::Null;
        rows[9]["interventions"] = V::Null;
        rows[10]["interventions"] = 1.into();
        rows[11]["time_to_valid"] = V::Null;
        rows[12]["verdict"]["passed"] = V::Int(1);
        let out = report(&plan, &rows).unwrap();
        let trials = array(&out["statistics"]["trials"]).unwrap();
        for (i, key) in METRICS.iter().copied().enumerate() {
            assert_eq!(trials[i]["exceeded"], arr([key.into()]));
            assert_eq!(trials[i]["reason"], V::from("over_limit"));
        }
        for (t, reason) in trials[7..].iter().zip([
            "missing_metric", "unverified_replay", "unknown_interventions", "assisted",
            "missing_event_time", "failed_checks",
        ]) {
            assert_eq!(t["reason"], V::from(reason));
            assert_eq!(t["time_to_valid"], V::Null);
            assert_eq!(t["censored_at"], V::Int(120));
        }
        assert_eq!(trials.iter().filter(|r| r["success"] == V::Bool(true)).count(), 5);
    }

    #[test]
    fn no_substitutions_or_posthoc_plan_edits() {
        let (mut plan, mut rows) = fixture();
        rows.push(rows[0].clone());
        assert!(report(&plan, &rows).is_err());
        rows.pop();
        for (key, replacement) in [
            ("session", digest(&V::Null).into()), ("block", 4.into()),
            ("rerun", true.into()), ("limits", obj([])), ("pending", 1.into()),
            ("time_to_valid", 121.into()), ("censored_at", 120.into()),
        ] {
            let mut changed = rows.clone();
            changed[0][key] = replacement;
            assert!(report(&plan, &changed).is_err(), "{key}");
        }
        plan["contrasts"]["C-B"] = "secondary".into();
        assert!(report(&plan, &rows).is_err());
    }

    #[test]
    fn repeated_inputs_widen_intervals_and_decimal_costs_preserve_subtotals() {
        let (plan, mut rows) = fixture();
        for row in &mut rows {
            row["observed"]["cost"] = V::Float(0.1);
            if row["arm"].as_str() == Some("B") {
                row["success"] = V::Bool(false);
            }
        }
        let original = report(&plan, &rows).unwrap();
        assert_eq!(original["statistics"]["arms"]["B"]["observed_cost"], V::Float(0.6));
        assert_eq!(original["statistics"]["arms"]["B"]["cost_per_success"], V::Null);
        let input = rows[0]["input_sha256"].clone();
        for row in &mut rows {
            row["input_sha256"] = input.clone();
        }
        let clustered = report(&freeze(&rows, &caps()).unwrap(), &rows).unwrap();
        assert_eq!(clustered["statistics"]["distinct_inputs"], V::Int(1));
        let lower = |r: &V| r["statistics"]["contrasts"]["C-B"]["interval"][0].as_f64().unwrap();
        assert!(lower(&clustered) < lower(&original));
    }
}
