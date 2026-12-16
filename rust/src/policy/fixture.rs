//! The disposable fake CLI's two policies. Their only inputs are the named
//! strategy and the public turn context. Neither owns grants or scoring keys.
use super::{hash, integer, reference, Result, MAX_STEPS};
use crate::json::{arr, obj, Value as V};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Strategy {
    Survey,
    Partition,
}

fn repair(project: &V) -> Result<Option<V>> {
    if project.is_null() {
        let files = obj([
            ("calibration.json", obj([("offset", 0.into()), ("gain", 1.into())])),
            ("selection.json", obj([("minimum", (-100).into()), ("maximum", 100.into())])),
        ]);
        return Ok(Some(obj([("op", "edit".into()), ("files", files)])));
    }
    match project.get("passed") {
        Some(V::Bool(true)) => Ok(None),
        Some(V::Null) => Ok(Some(obj([("op", "test".into())]))),
        Some(V::Bool(false)) => {
            let mut files = project["files"].clone();
            for problem in project["diagnostics"].as_array().ok_or("missing diagnostics")? {
                let name = problem["file"].as_str().ok_or("invalid diagnostic file")?;
                let key = problem["field"].as_str().ok_or("invalid diagnostic field")?;
                let value = files.as_object_mut().and_then(|f| f.get_mut(name))
                    .and_then(V::as_object_mut).and_then(|doc| doc.get_mut(key))
                    .ok_or("unknown diagnostic target")?;
                *value = problem["expected"].clone();
            }
            let edit = obj([("op", "edit".into()), ("files", files)]);
            super::project::validate(&edit)?;
            Ok(Some(edit))
        }
        _ => Err("invalid project status".into()),
    }
}

fn hypotheses(context: &V) -> Result<&[V]> {
    context["memory"]["hypotheses"].as_array().map(Vec::as_slice)
        .ok_or_else(|| "missing hypotheses".into())
}

fn measure(
    context: &V, scans: &[V], start: i64, stop: i64, stride: i64,
    claim: &str, interval: [i64; 2],
) -> Result<V> {
    let op = if context["operations"].get("stack").is_some() { "stack" } else { "raw" };
    let mut decision = obj([
        ("op", op.into()), ("start", start.into()), ("stop", stop.into()), ("stride", stride.into()),
    ]);
    if context.get("memory").is_some() {
        let previous = hypotheses(context)?.first();
        let revises = previous
            .filter(|h| h["status"].as_str() == Some("contradicted"))
            .map(|h| h["id"].clone()).unwrap_or(V::Null);
        let prediction = obj([
            ("metric", "snr".into()),
            ("statistic", "max".into()),
            ("interval", arr(interval.map(V::Int))),
        ]);
        decision["plan"] = obj([
            ("hypothesis", claim.into()),
            ("revises", revises),
            ("refs", arr(scans.last().map(reference).transpose()?.map(V::String))),
            ("prediction", prediction),
            ("max_samples", (1 + (stop - start) / stride).into()),
            ("stopping", "continue".into()),
        ]);
    }
    Ok(decision)
}

// Python round(x, 8) rounds the exact binary value at the decimal position.
// Scaling first in binary can change a tie, hence the decimal round trip.
fn round8(value: f64) -> Result<f64> {
    format!("{value:.8}").parse::<f64>().map_err(|_| "invalid reduction".into())
}

/// Participant-side arithmetic over the public signed raw boxes. A has no
/// access to the registered stack or the verifier's canonical sample table.
fn reduce(field: &V, observation: &V) -> Result<V> {
    let Some(pixels) = observation.get("pixels") else {
        return Ok(observation.clone());
    };
    let frames = field["frames"].as_array().ok_or("missing frames")?;
    let pixels = pixels.as_array().ok_or("missing pixels")?;
    let input = observation["input_sha256"].as_str().ok_or("missing raw identity")?;
    if !hash(input) || field["input_sha256"].as_str() != Some(input)
        || frames.len() != pixels.len() || !(1..=10).contains(&frames.len())
    {
        return Err("invalid raw observations".into());
    }
    let start = integer(&observation["start"], super::LOW, super::HIGH)?;
    let stop = integer(&observation["stop"], start, super::HIGH)?;
    let stride = integer(&observation["stride"], 1, super::HIGH - super::LOW + 1)?;
    let size = (1 + (stop - start) / stride) as usize;
    let background = integer(&observation["background"], -32768, 32767)?;
    let blank = integer(&observation["blank"], -32768, 32767)?;
    let mut samples = Vec::with_capacity(size);
    for index in 0..size {
        let (mut weight, mut total, mut count) = (0i64, 0i64, 0i64);
        for (frame, boxes) in frames.iter().zip(pixels) {
            let boxes = boxes.as_array().ok_or("missing boxes")?;
            if boxes.len() != size {
                return Err("incomplete boxes".into());
            }
            let values = boxes[index].as_array().ok_or("invalid box")?;
            if values.len() != 9 {
                return Err("invalid raw aperture".into());
            }
            if integer(&frame["quality"], 0, 1)? != 0 {
                continue;
            }
            let mut signal = 0;
            let mut masked = false;
            for pixel in values {
                let value = integer(pixel, -32768, 32767)?;
                masked |= value == blank;
                signal += value - background;
            }
            if masked {
                continue;
            }
            let noise = frame["noise"].as_f64().ok_or("invalid noise")?;
            if ![1.0, 2.0, 3.0].contains(&noise) {
                return Err("invalid noise".into());
            }
            let factor = 36 / (noise as i64).pow(2);
            weight += factor;
            total += signal * factor;
            count += 1;
        }
        if weight == 0 {
            return Err("no usable exposure".into());
        }
        samples.push(obj([
            ("dx", (start + index as i64 * stride).into()),
            ("count", count.into()),
            ("flux", (round8(total as f64 / weight as f64)? + 0.0).into()),
            ("uncertainty", round8(18.0 / (weight as f64).sqrt())?.into()),
        ]));
    }
    Ok(obj([
        ("input_sha256", input.into()), ("start", start.into()), ("stop", stop.into()),
        ("stride", stride.into()), ("samples", samples.into()),
    ]))
}

struct Sample {
    dx: i64,
    flux: V,
    snr: f64,
}

struct Survey {
    samples: Vec<Sample>,
    radius: i64,
}

impl Survey {
    fn observed(scans: &[V], lo: i64, hi: i64) -> Result<Self> {
        // Ordered replacement matches insertion-order tie breaks when a
        // follow-up overlaps an older coarse scan.
        let mut samples: Vec<Sample> = Vec::new();
        let mut radius = 1;
        for scan in scans {
            radius = radius.max(integer(&scan["stride"], 1, 128)?);
            let rows = scan["samples"].as_array().ok_or("missing measurement")?;
            if !(1..=128).contains(&rows.len()) {
                return Err("invalid sample count".into());
            }
            for row in rows {
                let dx = integer(&row["dx"], lo, hi)?;
                let flux = &row["flux"];
                let uncertainty = row["uncertainty"].as_f64().ok_or("invalid uncertainty")?;
                let snr = flux.numeric_ratio(&row["uncertainty"]).ok_or("invalid signal")?;
                if uncertainty <= 0.0 {
                    return Err("invalid signal".into());
                }
                let sample = Sample { dx, flux: flux.clone(), snr };
                if let Some(prior) = samples.iter_mut().find(|s| s.dx == dx) {
                    *prior = sample;
                } else {
                    samples.push(sample);
                }
            }
        }
        Ok(Self { samples, radius })
    }

    fn peak(&self) -> Result<&Sample> {
        // Unequal masks change the precision of neighbors. Among credible
        // positions select the largest flux, retaining the first tied sample.
        let mut best = self.samples.first().ok_or("empty measurement")?;
        for sample in &self.samples {
            let replace = if best.snr >= 6.0 {
                sample.snr >= 6.0
                    && sample.flux.numeric_cmp(&best.flux).ok_or("invalid flux")?.is_gt()
            } else {
                sample.snr > best.snr
            };
            if replace {
                best = sample;
            }
        }
        Ok(best)
    }
}

fn finish(op: &str, refs: Vec<V>, reason: &str) -> V {
    obj([("op", op.into()), ("refs", refs.into()), ("reason", reason.into())])
}

/// One fake turn. Both policies observe the same API. Project diagnostics,
/// actual data, prior hypotheses and remaining allowance drive their choices.
pub fn fixture(context: &V, strategy: &str) -> Result<V> {
    let strategy = match strategy {
        "survey" => Strategy::Survey,
        "partition" => Strategy::Partition,
        _ => return Err("unknown offline strategy".into()),
    };
    let field = &context["field"];
    let ops = context["operations"].as_object().ok_or("missing operations")?;
    let observations = context["observations"].as_array().ok_or("missing observations")?;
    if observations.len() > MAX_STEPS {
        return Err("oversized history".into());
    }
    let scans = observations.iter().map(|s| reduce(field, s)).collect::<Result<Vec<_>>>()?;
    let mut refs = Vec::new();
    for scan in &scans {
        let citation = V::from(reference(scan)?);
        if !refs.contains(&citation) {
            refs.push(citation);
        }
    }
    let allowance = integer(&context["remaining"], 0, MAX_STEPS as i64)?;
    if allowance < 2 && scans.is_empty() {
        return Ok(finish("stop", refs, "No room to measure and report"));
    }
    let check_project = strategy == Strategy::Survey || !scans.is_empty() || !ops.contains_key("raw");
    if check_project && ops.contains_key("edit") && ops.contains_key("test") {
        if let Some(action) = repair(&context["project"])? {
            let needed = 2 + (action["op"].as_str() == Some("edit")) as i64 + scans.is_empty() as i64;
            if allowance < needed {
                return Ok(finish("stop", refs, "Insufficient turns for project verification"));
            }
            return Ok(action);
        }
    }

    let bounds = field["bounds"].as_array().ok_or("missing bounds")?;
    if bounds.len() != 2 {
        return Err("invalid bounds".into());
    }
    let lo = integer(&bounds[0], -1_000_000, 1_000_000)?;
    let hi = integer(&bounds[1], lo, lo + 127)?;
    if scans.is_empty() {
        return if strategy == Strategy::Survey {
            let mut step = ((hi - lo) / 5).clamp(1, 3);
            if (hi - lo) % step == 2 {
                step -= 1;
            }
            measure(context, &scans, lo, hi, step, "The field is consistent with noise", [-6, 6])
        } else {
            measure(context, &scans, lo, (lo + hi).div_euclid(2), 1,
                    "The lower half contains a positive peak", [6, 10000])
        };
    }

    let survey = Survey::observed(&scans, lo, hi)?;
    let peak = survey.peak()?;
    let value = if peak.snr >= 6.0 { V::Int(peak.dx) } else { V::Null };
    let submit = || obj([("op", "submit".into()), ("value", value), ("refs", refs.clone().into())]);
    let (start, stop, claim) = match strategy {
        Strategy::Partition => {
            let edge = survey.samples.iter().map(|s| s.dx).max().ok_or("empty scan")?;
            if edge == hi || (peak.snr >= 6.0 && peak.dx < edge) {
                return Ok(submit());
            }
            if ops.contains_key("abandon") && allowance >= 3 {
                for item in hypotheses(context)? {
                    if item["status"].as_str() == Some("contradicted") && refs.contains(&item["ref"]) {
                        return Ok(obj([
                            ("op", "abandon".into()), ("hypothesis", item["id"].clone()),
                            ("refs", arr([item["ref"].clone()])),
                            ("reason", "No significant peak in the tested partition".into()),
                        ]));
                    }
                }
            }
            (edge + 1, hi, "A peak may lie above the partition")
        }
        Strategy::Survey => {
            let mut neighborhood = (peak.dx - 1).max(lo)..=(peak.dx + 1).min(hi);
            if peak.snr < 5.0 || neighborhood.all(|x| survey.samples.iter().any(|s| s.dx == x)) {
                return Ok(submit());
            }
            ((peak.dx - survey.radius).max(lo), (peak.dx + survey.radius).min(hi),
             "A localized peak explains the excess")
        }
    };
    if allowance < 2 {
        return Ok(finish("abstain", refs, "Insufficient turns for a resolving measurement"));
    }
    measure(context, &scans, start, stop, 1, claim, [6, 10000])
}
