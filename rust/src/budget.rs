//! Serial resource ledger for one assignment. The journal owns durable dispatch
//! authority. Rebuild this projection in order from its requests and receipts.
//! One open grant blocks all other work, including retries after a lost reply.
//!
//! Times use integral nanoseconds. Cost is an integer in the offline fixture's
//! price units. RSS is a high-water mark. Data counts logical fixture payloads,
//! including planner pipes, excluding journal traffic and integrity checks.
use crate::json::{obj, sha256, Value as V};
use std::collections::BTreeMap;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Instant;

type Check<T> = Result<T, String>;

const NAMES: [&str; 7] = [
    "tokens", "cost", "data_bytes", "memory_bytes",
    "wall_seconds", "cpu_seconds", "gpu_seconds",
];
const TOKENS: usize = 0;
const COST: usize = 1;
const DATA: usize = 2;
const PEAK: usize = 3;
const WALL: usize = 4;
const CPU: usize = 5;
const GPU: usize = 6;
const NS: i64 = 1_000_000_000;
const TURN_TOKENS: i64 = (32_768 + 4_096) / 64;
const TURN_COST: i64 = 1 + (TURN_TOKENS + 255) / 256;
const TURN_BYTES: i64 = 65_536;
const MAX_STEPS: usize = 16;

#[derive(Clone, Copy, Default, Debug, PartialEq, Eq)]
struct Resources([i64; 7]);

const LIMITS: Resources = Resources([
    10_000, 100, 1 << 28, 1 << 30, 120 * NS, 120 * NS, 0,
]);

pub fn limits() -> V {
    LIMITS.json()
}

fn fields(value: &V, keys: &[&str]) -> Check<()> {
    if value.as_object().map(|m| m.len()) != Some(keys.len())
        || keys.iter().any(|key| value.get(key).is_none())
    {
        return Err(format!("expected exactly {keys:?}"));
    }
    Ok(())
}

fn count(value: &V) -> Check<i64> {
    match value {
        V::Int(n) if *n >= 0 => Ok(*n),
        _ => Err("expected a nonnegative integer".into()),
    }
}

// Direct callers can construct a nonfinite Value even though parse rejects it.
// Check formatting before hashing, including fields outside our projection.
fn commitment(value: &V) -> Check<String> {
    use std::fmt::Write;
    let mut encoded = String::new();
    write!(&mut encoded, "{value}").map_err(|_| "invalid JSON counter or payload")?;
    Ok(sha256(encoded.as_bytes()))
}

// Reject noncanonical sub-nanosecond inputs instead of rounding down a charge.
// This bound keeps JSON second values in the exact round-trip range.
fn nanos(value: &V) -> Check<i64> {
    let n = match value {
        V::Int(s) if *s >= 0 => s.checked_mul(NS),
        V::Float(s) if s.is_finite() && *s >= 0.0 => {
            let n = (s * NS as f64).round() as i64;
            if n as f64 / NS as f64 != *s {
                return Err("duration is not an integral number of nanoseconds".into());
            }
            Some(n)
        }
        _ => None,
    };
    n.filter(|n| *n <= 1 << 50).ok_or_else(|| "invalid or oversized duration".into())
}

fn add(a: i64, b: i64) -> Check<i64> {
    a.checked_add(b).ok_or_else(|| "resource counter overflow".into())
}

impl Resources {
    fn read(v: &V) -> Check<Self> {
        fields(v, &NAMES)?;
        let mut result = Self::default();
        for (i, &name) in NAMES.iter().enumerate() {
            result.0[i] = if i >= WALL { nanos(&v[name])? } else { count(&v[name])? };
        }
        Ok(result)
    }

    fn json(self) -> V {
        obj(std::array::from_fn::<_, 7, _>(|i| {
            let n = self.0[i];
            let value = if i < WALL {
                V::Int(n)
            } else if n % NS == 0 {
                V::Int(n / NS)
            } else {
                V::Float(n as f64 / NS as f64)
            };
            (NAMES[i], value)
        }))
    }

    fn total(mut self, delta: Self) -> Check<Self> {
        for (i, x) in self.0.iter_mut().enumerate() {
            *x = if i == PEAK { (*x).max(delta.0[i]) } else { add(*x, delta.0[i])? };
            if i >= WALL && *x > 1 << 50 {
                return Err("duration overflow".into());
            }
        }
        Ok(self)
    }

    fn exceeds(self, limit: Self) -> bool {
        self.0.iter().zip(limit.0).any(|(&x, cap)| x > cap)
    }

    fn logical(mut self, kind: &str, result: &V, raw_len: usize) -> Check<Self> {
        let size = i64::try_from(raw_len).map_err(|_| "input too large")?;
        self.0[DATA] = match kind {
            "provider" | "retry" => {
                self.0[TOKENS] = count(&result["tokens"])?;
                self.0[COST] = count(&result["cost"])?;
                count(&result["bytes"])?
            }
            "setup" if count(&result["data_bytes"])? == size => size,
            "coding" => count(&result["data_bytes"])?,
            "tool" => size,
            "control" => 0,
            _ => return Err("unknown operation or wrong setup byte count".into()),
        };
        Ok(self)
    }
}

#[derive(Debug, Default, Clone, Copy)]
struct Tokens {
    input: i64,
    output: i64,
    cached: i64,
    reasoning: i64,
}

impl Tokens {
    fn bill(usage: &V, charge: Resources) -> Check<Self> {
        fields(usage, &["input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens"])?;
        let t = Self {
            input: count(&usage["input_tokens"])?,
            output: count(&usage["output_tokens"])?,
            cached: count(&usage["cached_tokens"])?,
            reasoning: count(&usage["reasoning_tokens"])?,
        };
        let total = add(t.input, t.output)?;
        if t.input == 0 || t.output == 0 || t.cached > t.input || t.reasoning > t.output
            || total != charge.0[TOKENS] || charge.0[COST] != 1 + add(total, 255)? / 256
        {
            return Err("unverified token subsets, total or tariff".into());
        }
        Ok(t)
    }

    fn total(self, other: Self) -> Check<Self> {
        Ok(Self {
            input: add(self.input, other.input)?,
            output: add(self.output, other.output)?,
            cached: add(self.cached, other.cached)?,
            reasoning: add(self.reasoning, other.reasoning)?,
        })
    }

    fn json(self) -> V {
        obj([
            ("input_tokens", self.input.into()),
            ("output_tokens", self.output.into()),
            ("cached_tokens", self.cached.into()),
            ("reasoning_tokens", self.reasoning.into()),
        ])
    }
}

fn planner(kind: &str) -> bool {
    matches!(kind, "provider" | "retry")
}

#[derive(Debug)]
struct Grant {
    action: String,
    kind: String,
    payload_pin: String,
    hold: Resources,
    raw_len: usize,
    claimed: bool,
}

/// External, serial accounting. No arm can borrow another arm's state.
/// The caller checks the frozen action ID, session and transport scope before
/// settling a receipt. This projection separately verifies the resulting bill.
#[derive(Debug)]
pub struct Budget {
    limits: Resources,
    spent: Resources,
    usage: Tokens,
    open: Option<Grant>,
    retry: Option<(String, String)>,
    receipts: BTreeMap<String, String>,
    attempts: usize,
    claims: usize,
    exhausted: bool,
    closed: bool,
    sealed: bool,
}

impl Default for Budget {
    fn default() -> Self {
        Self {
            limits: LIMITS, spent: Resources::default(), usage: Tokens::default(),
            open: None, retry: None, receipts: BTreeMap::new(), attempts: 0, claims: 0,
            exhausted: false, closed: false, sealed: false,
        }
    }
}

impl Budget {
    pub fn new(limits: &V) -> Check<Self> {
        let caps = Resources::read(limits)?;
        for (i, &cap) in caps.0.iter().enumerate() {
            if cap == 0 && i != GPU && i != COST {
                return Err(format!("missing positive limit for {}", NAMES[i]));
            }
        }
        if caps.0[GPU] != 0 {
            return Err("CPU-only fixtures require a zero GPU ceiling".into());
        }
        Ok(Self { limits: caps, ..Self::default() })
    }

    fn available(&self) -> Check<Resources> {
        if self.open.is_some() || self.closed || self.sealed || self.exhausted {
            return Err("paused or closed assignment".into());
        }
        let mut left = self.limits;
        for (i, cap) in left.0.iter_mut().enumerate() {
            if i != PEAK {
                *cap -= self.spent.0[i];
            }
        }
        Ok(left)
    }

    pub fn remaining(&self) -> Check<V> {
        Ok(self.available()?.json())
    }

    // Equality permits a completed receipt but leaves no dispatch headroom.
    // Peak memory is a maximum, so the remaining vector alone cannot tell.
    fn host_available(&self) -> bool {
        [WALL, CPU, PEAK].iter().all(|&i| self.spent.0[i] < self.limits.0[i])
    }

    pub fn turns_left(&self, steps: usize) -> usize {
        match self.available() {
            Ok(Resources(r)) if self.host_available() => MAX_STEPS.saturating_sub(steps)
                .min((r[TOKENS] / TURN_TOKENS) as usize)
                .min((r[COST] / TURN_COST) as usize)
                .min((r[DATA] / TURN_BYTES) as usize),
            _ => 0,
        }
    }

    fn reservation(&self, kind: &str, raw_len: usize) -> Check<Resources> {
        let mut hold = self.available()?;
        if (kind == "retry") != self.retry.is_some() {
            return Err("retry requires exactly one preceding billed transient".into());
        }
        let logical = match kind {
            "provider" | "retry" => [TURN_TOKENS, TURN_COST, TURN_BYTES],
            "setup" | "coding" | "tool" => {
                let size = i64::try_from(raw_len).map_err(|_| "input too large")?;
                [0, 0, add(size, 65_536)?]
            }
            "control" => [0, 0, 0],
            _ => return Err("unknown reservation kind".into()),
        };
        hold.0[..3].copy_from_slice(&logical);
        if !self.host_available() || self.spent.total(hold)?.exceeds(self.limits) {
            return Err("budget_exhausted".into());
        }
        Ok(hold)
    }

    pub fn hold(&self, kind: &str, raw_len: usize) -> Check<V> {
        Ok(self.reservation(kind, raw_len)?.json())
    }

    pub fn reserve(&mut self, request: &V, raw_len: usize) -> Check<()> {
        fields(request, &["action", "kind", "payload", "retry_of", "hold"])?;
        let action = request["action"].as_str().ok_or("invalid action")?;
        let kind = request["kind"].as_str().ok_or("invalid kind")?;
        let hold = self.reservation(kind, raw_len)?;
        if action.trim().is_empty() || self.receipts.contains_key(action)
            || request["payload"].as_object().is_none() || Resources::read(&request["hold"])? != hold
        {
            return Err("duplicate action or changed reservation".into());
        }
        let payload_pin = commitment(&request["payload"])?;
        if let Some((previous, pin)) = &self.retry {
            if request["retry_of"].as_str() != Some(previous.as_str()) || *pin != payload_pin {
                return Err("retry changed the context or original grant".into());
            }
        } else if !request["retry_of"].is_null() {
            return Err("unexpected retry link".into());
        }
        self.open = Some(Grant {
            action: action.into(), kind: kind.into(), payload_pin, hold, raw_len, claimed: false,
        });
        Ok(())
    }

    /// Call only after the journal records the claim. Unknown usage keeps the
    /// full grant outstanding. No timeout can turn it back into a fresh grant.
    pub fn claim(&mut self, action: &str) -> Check<()> {
        let grant = self.open.as_mut().ok_or("missing reservation")?;
        if self.closed || self.sealed || grant.action != action || grant.claimed {
            return Err("invalid or repeated claim".into());
        }
        grant.claimed = true;
        self.claims += 1;
        if planner(&grant.kind) {
            self.attempts += 1;
        }
        Ok(())
    }

    /// A cancellation before claim consumes no attempt. After claim only a
    /// verified receipt can clear the hold, and no new work may start.
    pub fn cancel(&mut self, action: &str) -> Check<()> {
        let grant = self.open.as_ref().ok_or("missing reservation")?;
        if self.sealed || grant.action != action {
            return Err("wrong cancellation scope".into());
        }
        if !grant.claimed {
            self.open = None;
        }
        self.closed = true;
        Ok(())
    }

    /// Repeated identical receipts are idempotent. No mutation occurs until
    /// every counter and its link to the claim have passed validation.
    pub fn settle(&mut self, receipt: &V) -> Check<()> {
        fields(receipt, &["action", "result", "usage"])?;
        let action = receipt["action"].as_str().ok_or("missing action")?;
        let pin = commitment(receipt)?;
        if let Some(known) = self.receipts.get(action) {
            return if known == &pin { Ok(()) } else { Err("changed receipt".into()) };
        }
        let grant = self.open.as_ref().ok_or("receipt without a reservation")?;
        if self.sealed || !grant.claimed || grant.action != action {
            return Err("receipt without a matching claim".into());
        }
        let result = &receipt["result"];
        let charge = Resources::read(&receipt["usage"])?;
        let expected = Resources::default().logical(&grant.kind, result, grant.raw_len)?;
        if charge.0[..3] != expected.0[..3] || charge.0[PEAK] == 0 {
            return Err("inconsistent payload charges or missing peak".into());
        }
        let mut retry = None;
        let mut stop = false;
        let mut usage = self.usage;
        if planner(&grant.kind) {
            let transport = &result["transport"];
            let link = self.retry.as_ref().map(|(id, _)| V::from(id.clone())).unwrap_or(V::Null);
            if result["action_id"] != receipt["action"] || transport.get("retry_of") != Some(&link) {
                return Err("wrong turn scope".into());
            }
            usage = usage.total(Tokens::bill(&transport["usage"], charge)?)?;
            match result["status"].as_str() {
                Some("ok") => {}
                Some("transient") if grant.kind == "provider" => {
                    retry = Some((action.into(), grant.payload_pin.clone()));
                }
                Some("transient") => stop = true,
                _ => return Err("invalid turn status".into()),
            }
        }
        let total = self.spent.total(charge)?;
        self.exhausted = charge.exceeds(grant.hold) || total.exceeds(self.limits);
        self.spent = total;
        self.closed |= stop;
        self.usage = usage;
        self.retry = retry;
        self.receipts.insert(action.into(), pin);
        self.open = None;
        Ok(())
    }

    /// Charge a final disjoint interval exactly once, even for pending work.
    pub fn overhead(&mut self, usage: &V) -> Check<()> {
        let delta = Resources::read(usage)?;
        if self.sealed || delta.0[..3] != [0, 0, 0] || delta.0[PEAK] == 0 {
            return Err("invalid or repeated overhead".into());
        }
        self.spent = self.spent.total(delta)?;
        self.exhausted |= self.spent.exceeds(self.limits);
        self.sealed = true;
        Ok(())
    }

    pub fn exhausted(&self) -> bool {
        self.exhausted
    }

    pub fn pending(&self) -> bool {
        self.open.as_ref().map(|g| g.claimed).unwrap_or(false)
    }

    pub fn observed(&self) -> V {
        self.spent.json()
    }

    pub fn accounting(&self) -> V {
        let outstanding = match &self.open {
            Some(g) if g.claimed => obj([
                ("kind", g.kind.clone().into()), ("action", g.action.clone().into()),
                ("hold", g.hold.json()),
            ]),
            _ => V::Null,
        };
        let total = |i: usize| if self.pending() { V::Null } else { V::Int(self.spent.0[i]) };
        let turns = match &self.open {
            Some(g) if g.claimed && planner(&g.kind) => self.attempts - 1,
            _ => self.attempts,
        };
        obj([
            ("claims", self.claims.into()),
            ("attempts", self.attempts.into()),
            ("receipts", turns.into()),
            ("observed_usage", self.usage.json()),
            ("outstanding", outstanding),
            ("total_tokens", total(TOKENS)),
            ("total_cost", total(COST)),
        ])
    }
}

#[derive(Debug, Clone, Copy)]
struct Sample {
    wall: Instant,
    parent_us: i64,
    child_us: i64,
    rss: i64,
}

impl Sample {
    fn delta(self, start: Self) -> Check<Resources> {
        let wall = self.wall.checked_duration_since(start.wall).ok_or("wall clock regression")?;
        if self.parent_us < start.parent_us || self.child_us < start.child_us || self.rss <= 0 {
            return Err("missing RSS or CPU clock regression".into());
        }
        let cpu = add(self.parent_us - start.parent_us, self.child_us - start.child_us)?;
        let measured = Resources([
            0, 0, 0, self.rss,
            i64::try_from(wall.as_nanos()).map_err(|_| "wall time overflow")?,
            cpu.checked_mul(1_000).ok_or("CPU time overflow")?, 0,
        ]);
        Resources::default().total(measured)
    }
}

// Narrow FFI for the LP64 getrusage ABI. The fixture controller runs serially
// and reaps each child before sampling. CPU excludes still-running children.
// Parent and child peaks may come from earlier slots and are added conservatively.
#[cfg(all(target_pointer_width = "64", any(target_os = "macos", target_os = "linux")))]
fn sample() -> Check<Sample> {
    #[repr(C)]
    #[derive(Default)]
    struct Timeval {
        seconds: i64,
        #[cfg(target_os = "macos")]
        micros: i32,
        #[cfg(target_os = "linux")]
        micros: i64,
    }

    impl Timeval {
        fn us(&self) -> Check<i64> {
            if self.seconds < 0 || !(0..1_000_000).contains(&self.micros) {
                return Err("invalid getrusage timestamp".into());
            }
            add(self.seconds.checked_mul(1_000_000).ok_or("CPU overflow")?, self.micros as i64)
        }
    }

    #[repr(C)]
    #[derive(Default)]
    struct Rusage {
        user: Timeval,
        system: Timeval,
        maxrss: i64,
        remaining: [i64; 13],
    }

    extern "C" {
        fn getrusage(who: i32, usage: *mut Rusage) -> i32;
    }

    fn read(who: i32) -> Check<(i64, i64)> {
        let mut value = Rusage::default();
        // SAFETY: Rusage matches the target C structure. This call writes to
        // a unique, aligned local object and does not retain the pointer.
        if unsafe { getrusage(who, &mut value) } != 0 {
            return Err(std::io::Error::last_os_error().to_string());
        }
        let unit = if cfg!(target_os = "linux") { 1024 } else { 1 };
        if value.maxrss < 0 {
            return Err("invalid peak RSS".into());
        }
        Ok((
            add(value.user.us()?, value.system.us()?)?,
            value.maxrss.checked_mul(unit).ok_or("peak RSS overflow")?,
        ))
    }

    let (parent_us, parent_peak) = read(0)?;
    let (child_us, child_peak) = read(-1)?;
    if parent_peak == 0 {
        return Err("unavailable RSS".into());
    }
    Ok(Sample {
        wall: Instant::now(), parent_us, child_us, rss: add(parent_peak, child_peak)?,
    })
}

#[cfg(not(all(target_pointer_width = "64", any(target_os = "macos", target_os = "linux"))))]
fn sample() -> Check<Sample> {
    Err("unknown getrusage ABI or RSS units".into())
}

/// One monotonic controller interval. Use a fresh interval after writing a
/// receipt's usage. Samples alone cannot enforce kernel quotas or recover time
/// lost on abrupt process exit. No child is launched by this meter.
#[derive(Debug)]
pub struct Meter {
    start: Sample,
    stopped: AtomicBool,
    sampled: AtomicBool,
}

impl Meter {
    pub fn start() -> Check<Self> {
        Ok(Self {
            start: sample()?,
            stopped: AtomicBool::new(false),
            sampled: AtomicBool::new(false),
        })
    }

    fn finish(&self, charge: Resources) -> Check<V> {
        if self.sampled.swap(true, Ordering::AcqRel) {
            return Err("meter interval already charged".into());
        }
        Ok(charge.json())
    }

    pub fn usage(&self, kind: &str, result: &V, raw_len: usize) -> Check<V> {
        self.finish(sample()?.delta(self.start)?.logical(kind, result, raw_len)?)
    }

    pub fn overhead(&self) -> Check<V> {
        self.finish(sample()?.delta(self.start)?)
    }

    pub fn cancel(&self) {
        self.stopped.store(true, Ordering::Release);
    }

    fn closed(&self) -> bool {
        self.stopped.load(Ordering::Acquire) || self.sampled.load(Ordering::Acquire)
    }

    pub(crate) fn deadline(&self, hold: &V) -> Check<Instant> {
        if self.closed() {
            return Err("meter interval closed".into());
        }
        let ns = Resources::read(hold)?.0[WALL] as u64;
        self.start.wall.checked_add(std::time::Duration::from_nanos(ns))
            .ok_or_else(|| "unrepresentable deadline".into())
    }

    /// Sticky cancellation for synchronous calls or worker polling loops.
    /// A missing measurement or a completed interval blocks dispatch.
    pub fn expired(&self, hold: &V) -> bool {
        if self.closed() {
            return true;
        }
        let check = || -> Check<bool> {
            let cap = Resources::read(hold)?;
            let used = sample()?.delta(self.start)?;
            Ok([WALL, CPU, PEAK].iter().any(|&i| used.0[i] >= cap.0[i]))
        };
        if check().unwrap_or(true) {
            self.cancel();
            return true;
        }
        false
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const RAW: usize = 73;

    fn request(b: &Budget, action: &str, kind: &str, retry_of: V) -> V {
        obj([
            ("action", action.into()), ("kind", kind.into()), ("retry_of", retry_of),
            ("payload", obj([("turn", 0.into())])), ("hold", b.hold(kind, RAW).unwrap()),
        ])
    }

    fn grant(b: &mut Budget, action: &str, kind: &str, retry: V) -> V {
        let req = request(b, action, kind, retry);
        b.reserve(&req, RAW).unwrap();
        b.claim(action).unwrap();
        req
    }

    fn interval() -> Resources {
        Resources([0, 0, 0, 101, 7, 3_000, 0])
    }

    fn receipt(req: &V, result: V) -> V {
        let usage = interval().logical(req["kind"].as_str().unwrap(), &result, RAW).unwrap();
        obj([
            ("action", req["action"].clone()), ("result", result),
            ("usage", usage.json()),
        ])
    }

    fn reply(req: &V, status: &str) -> V {
        receipt(req, obj([
            ("action_id", req["action"].clone()), ("status", status.into()),
            ("tokens", 15.into()), ("cost", 2.into()), ("bytes", 812.into()),
            ("transport", obj([
                ("retry_of", req["retry_of"].clone()),
                ("usage", Tokens { input: 10, output: 5, cached: 8, reasoning: 3 }.json()),
            ])),
        ]))
    }

    #[test]
    fn seven_closed_counters_and_exact_time_boundaries() {
        assert_eq!(Budget::new(&limits()).unwrap().remaining().unwrap(), limits());
        for (i, name) in NAMES.iter().enumerate() {
            let mut v = limits();
            v.as_object_mut().unwrap().remove(*name);
            assert!(Budget::new(&v).is_err());
            for invalid in [V::Null, V::Int(-1), V::Bool(true), V::Float(f64::INFINITY),
                            V::Float(f64::NAN), V::Float(1e-19)] {
                v[*name] = invalid;
                assert!(Budget::new(&v).is_err());
            }
            let mut excess = LIMITS;
            excess.0[i] += 1;
            assert!(excess.exceeds(LIMITS));
            assert_eq!(Resources::read(&excess.json()).unwrap(), excess);
        }
        let mut v = limits();
        v["tokens"] = 1.0.into();
        assert!(Budget::new(&v).is_err());
        let mut v = limits();
        v["extra"] = 0.into();
        assert!(Budget::new(&v).is_err());
        let mut v = limits();
        v["gpu_seconds"] = 1.into();
        assert!(Budget::new(&v).is_err());
        for ns in [0, 1, 120 * NS, 120 * NS - 1, (1 << 50) - 1] {
            let mut a = interval();
            a.0[WALL] = ns;
            let saved = crate::json::parse(&a.json().to_string()).unwrap();
            assert_eq!(Resources::read(&saved).unwrap(), a);
        }
        assert!(add(i64::MAX, 1).is_err());
    }

    #[test]
    fn turn_and_byte_caps_checked_before_dispatch() {
        let b = Budget::default();
        let hold = b.hold("provider", RAW).unwrap();
        for strategy in ["survey", "partition"] {
            let spec = crate::transport::identity(strategy).unwrap();
            assert_eq!(hold["tokens"], spec["tokens"]);
            assert_eq!(hold["cost"], spec["cost"]);
            assert_eq!(hold["data_bytes"], spec["bytes"]);
        }
        assert_eq!(b.turns_left(0), 16);
        assert_eq!(b.turns_left(15), 1);
        assert_eq!(b.turns_left(17), 0);
        assert_eq!(b.hold("control", RAW).unwrap()["data_bytes"], V::Int(0));
        for kind in ["tool", "setup", "coding"] {
            assert_eq!(b.hold(kind, RAW).unwrap()["data_bytes"], V::from(65_536 + RAW));
        }
        assert!(b.hold("shell", RAW).is_err());
        for (name, value) in [("cost", 0), ("tokens", 575), ("data_bytes", 65_535)] {
            let mut caps = limits();
            caps[name] = value.into();
            let b = Budget::new(&caps).unwrap();
            assert_eq!(b.turns_left(0), 0);
            assert!(b.hold("provider", RAW).is_err());
        }
        let mut caps = limits();
        caps["cost"] = 4.into();
        let mut b = Budget::new(&caps).unwrap();
        assert_eq!(b.turns_left(0), 1);
        let req = grant(&mut b, "p", "provider", V::Null);
        b.settle(&reply(&req, "ok")).unwrap();
        assert_eq!(b.turns_left(1), 0);
        assert!(b.hold("provider", RAW).is_err());
        assert!(b.hold("control", RAW).is_ok());
    }

    #[test]
    fn unknown_hold_is_not_an_unbilled_success_or_an_automatic_retry() {
        let mut b = Budget::default();
        let mut req = request(&b, "p", "provider", V::Null);
        req["hold"]["tokens"] = 575.into();
        assert!(b.reserve(&req, RAW).is_err());
        let req = grant(&mut b, "p", "provider", V::Null);
        assert!(b.claim("p").is_err());
        assert!(b.reserve(&req, RAW).is_err());
        assert!(b.hold("retry", RAW).is_err());
        assert!(b.hold("provider", RAW).is_err());
        assert!(b.remaining().is_err());
        let good = reply(&req, "ok");
        for field in NAMES {
            let mut bad = good.clone();
            bad["usage"].as_object_mut().unwrap().remove(field);
            assert!(b.settle(&bad).is_err());
        }
        for (key, value) in [("reasoning_tokens", 6), ("cached_tokens", 11), ("input_tokens", 9)] {
            let mut bad = good.clone();
            bad["result"]["transport"]["usage"][key] = value.into();
            assert!(b.settle(&bad).is_err());
        }
        for (key, value) in [("tokens", 26), ("cost", 0)] {
            let mut bad = good.clone();
            bad["usage"][key] = value.into();
            bad["result"][key] = value.into();
            assert!(b.settle(&bad).is_err());
        }
        let mut bad = good;
        bad["usage"]["wall_seconds"] = V::Float(f64::NAN);
        assert!(b.settle(&bad).is_err());
        assert!(b.pending());
        b.overhead(&interval().json()).unwrap();
        let a = b.accounting();
        assert!(a["total_cost"].is_null() && a["total_tokens"].is_null());
        assert_eq!(a["outstanding"]["hold"], req["hold"]);
        assert_eq!(a["attempts"], V::Int(1));
        assert_eq!(a["receipts"], V::Int(0));
    }

    #[test]
    fn one_retry_same_context_independent_bill_and_idempotent_receipts() {
        for status in ["ok", "transient"] {
            let mut b = Budget::default();
            assert!(b.hold("retry", RAW).is_err());
            let first = grant(&mut b, "original", "provider", V::Null);
            let transient = reply(&first, "transient");
            b.settle(&transient).unwrap();
            assert!(b.hold("provider", RAW).is_err());
            let mut retry = request(&b, "retry", "retry", "other".into());
            assert!(b.reserve(&retry, RAW).is_err());
            retry["retry_of"] = "original".into();
            retry["payload"]["turn"] = 1.into();
            assert!(b.reserve(&retry, RAW).is_err());
            let second = grant(&mut b, "retry", "retry", "original".into());
            b.settle(&transient).unwrap();
            assert!(b.pending());
            let response = reply(&second, status);
            b.settle(&response).unwrap();
            b.settle(&response).unwrap();
            let mut changed = response;
            changed["usage"]["memory_bytes"] = 123.into();
            assert!(b.settle(&changed).is_err());
            assert!(!b.pending());
            assert!(b.hold("retry", RAW).is_err());
            assert_eq!(b.hold("provider", RAW).is_ok(), status == "ok");
            let a = b.accounting();
            assert_eq!(a["attempts"], V::Int(2));
            assert_eq!(a["receipts"], V::Int(2));
            assert_eq!(a["observed_usage"]["cached_tokens"], V::Int(16));
            assert_eq!(a["observed_usage"]["reasoning_tokens"], V::Int(6));
            assert_eq!(a["total_tokens"], V::Int(30));
            assert_eq!(a["total_cost"], V::Int(4));
            assert_eq!(b.observed()["memory_bytes"], V::Int(101));
            assert_eq!(b.observed()["data_bytes"], V::Int(1624));
            if status == "ok" {
                assert!(b.reserve(&first, RAW).is_err());
            }
        }
    }

    #[test]
    fn cancellation_distinguishes_prepared_claimed_and_reconciled() {
        for claimed in [false, true] {
            let mut b = Budget::default();
            let req = request(&b, "p", "provider", V::Null);
            b.reserve(&req, RAW).unwrap();
            if claimed {
                b.claim("p").unwrap();
            }
            assert!(b.cancel("other").is_err());
            b.cancel("p").unwrap();
            assert_eq!(b.pending(), claimed);
            assert_eq!(b.accounting()["claims"], V::Int(if claimed { 1 } else { 0 }));
            assert!(b.claim("p").is_err());
            if claimed {
                b.settle(&reply(&req, "ok")).unwrap();
                assert_eq!(b.accounting()["total_cost"], V::Int(2));
            }
            assert!(b.hold("provider", RAW).is_err());
        }
    }

    #[test]
    fn interrupted_retry_keeps_earlier_bill_and_does_not_invent_totals() {
        for after_claim in [false, true] {
            let mut b = Budget::default();
            let first = grant(&mut b, "first", "provider", V::Null);
            b.settle(&reply(&first, "transient")).unwrap();
            let retry = request(&b, "again", "retry", "first".into());
            b.reserve(&retry, RAW).unwrap();
            if after_claim {
                b.claim("again").unwrap();
            }
            b.cancel("again").unwrap();
            b.overhead(&interval().json()).unwrap();
            let account = b.accounting();
            assert_eq!(account["attempts"], V::Int(if after_claim { 2 } else { 1 }));
            assert_eq!(account["receipts"], V::Int(1));
            assert_eq!(b.observed()["cost"], V::Int(2));
            assert_eq!(b.observed()["tokens"], V::Int(15));
            assert_eq!(account["total_cost"], if after_claim { V::Null } else { V::Int(2) });
            assert_eq!(account["outstanding"].is_null(), !after_claim);
            assert!(b.claim("again").is_err());
        }
    }

    #[test]
    fn measured_overrun_is_retained_and_blocks_new_work() {
        for i in [WALL, CPU, GPU, PEAK] {
            let mut b = Budget::default();
            let req = grant(&mut b, "read", "tool", V::Null);
            let mut answer = receipt(&req, obj([]));
            let mut charge = Resources::read(&answer["usage"]).unwrap();
            charge.0[i] = LIMITS.0[i] + 1;
            answer["usage"] = charge.json();
            b.settle(&answer).unwrap();
            assert_eq!(b.observed(), charge.json());
            assert!(b.exhausted());
            assert!(b.hold("control", RAW).is_err());
        }
        let mut b = Budget::default();
        let req = grant(&mut b, "edit", "coding", V::Null);
        let answer = receipt(&req, obj([("data_bytes", 65_537.into())]));
        b.settle(&answer).unwrap();
        assert!(!b.exhausted());
        b.overhead(&interval().json()).unwrap();
        assert!(b.overhead(&interval().json()).is_err());
        assert_eq!(b.observed()["data_bytes"], V::Int(65_537));

        // A known overrun of an individual reservation blocks further
        // dispatch even if it fits the aggregate campaign ceiling.
        let mut b = Budget::default();
        let req = grant(&mut b, "overspend", "provider", V::Null);
        let mut over = reply(&req, "ok");
        over["result"]["transport"]["usage"]["input_tokens"] = 1020.into();
        over["result"]["tokens"] = 1025.into();
        over["result"]["cost"] = 6.into();
        over["result"]["bytes"] = 65_537.into();
        over["usage"] = interval().logical("provider", &over["result"], RAW).unwrap().json();
        b.settle(&over).unwrap();
        assert!(b.exhausted());
        assert_eq!(b.accounting()["total_tokens"], V::Int(1025));
        assert_eq!(b.accounting()["total_cost"], V::Int(6));
        assert!(b.hold("provider", RAW).is_err());
    }

    #[test]
    fn clock_regressions_and_reaped_child_cpu() {
        let start = Sample { wall: Instant::now(), parent_us: 8, child_us: 3, rss: 11 };
        let mut end = Sample {
            wall: start.wall + std::time::Duration::from_nanos(333),
            parent_us: 15, child_us: 5, rss: 12,
        };
        assert_eq!(end.delta(start).unwrap(), Resources([0, 0, 0, 12, 333, 9000, 0]));
        assert!(start.delta(end).is_err());
        end.child_us = 2;
        assert!(end.delta(start).is_err());
        end.child_us = 6;
        end.parent_us = 7;
        assert!(end.delta(start).is_err());
    }

    #[test]
    #[cfg(all(target_pointer_width = "64", any(target_os = "macos", target_os = "linux")))]
    fn native_meter_includes_a_reaped_fixture_process() {
        // Exercise the host ABI, separately from the synthetic Sample arithmetic.
        let start = sample().unwrap();
        let output = std::process::Command::new(std::env::current_exe().unwrap())
            .env_clear()
            .current_dir(std::env::temp_dir())
            .args(["--exact", "budget::tests::clock_regressions_and_reaped_child_cpu"])
            .output().unwrap();
        let end = sample().unwrap();
        assert!(output.status.success());
        assert!(end.child_us > start.child_us);
        let delta = end.delta(start).unwrap();
        assert_eq!(delta.0[CPU], (end.parent_us - start.parent_us
            + end.child_us - start.child_us) * 1_000);
        assert!(delta.0[PEAK] > 0);
    }

    #[test]
    #[cfg(all(target_pointer_width = "64", any(target_os = "macos", target_os = "linux")))]
    fn local_meter_and_sticky_stop() {
        let meter = Meter::start().unwrap();
        let charge = meter.usage("setup", &obj([("data_bytes", RAW.into())]), RAW).unwrap();
        assert!(meter.deadline(&limits()).is_err());
        assert!(charge["memory_bytes"].as_i64().unwrap() > 0);
        assert_eq!(charge["gpu_seconds"], V::Int(0));
        assert_eq!(charge["data_bytes"], V::from(RAW));
        assert!(meter.overhead().is_err());
        assert!(meter.usage("control", &V::Null, 0).is_err());
        for name in ["cpu_seconds", "wall_seconds", "memory_bytes"] {
            let meter = Meter::start().unwrap();
            let mut tiny = limits();
            tiny[name] = 0.into();
            assert!(meter.expired(&tiny));
            assert!(meter.expired(&limits()));
        }
        meter.cancel();
        assert!(meter.expired(&limits()));
        let cancelled = Meter::start().unwrap();
        cancelled.cancel();
        assert!(cancelled.expired(&limits()));
        assert!(cancelled.deadline(&limits()).is_err());
        // A cancellation still has a final bill.
        assert!(cancelled.overhead().is_ok());
        assert!(cancelled.overhead().is_err());
    }
}
