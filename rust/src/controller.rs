//! The external controller freezes the schedule and replays all 18 trials
//! before scoring. Nothing from evaluation is available to a participant.
use crate::journal::{self, Journal};
use crate::json::{arr, digest, obj, sha256, Value as V};
use crate::science::Scene;
use crate::slot::Slot;
use crate::{budget, experiment, policy, science, transport, workspace};
use std::collections::BTreeSet;
use std::fs::{self, File};
use std::io::Read;
use std::path::Path;
use std::sync::atomic::AtomicBool;

type Result<T> = std::result::Result<T, String>;

pub(crate) const BRIEF: &str = "Estimate the horizontal displacement of the target recorded in this generated \
    field, or report its absence. Cite supporting measurements. The public project \
    must pass its checks at the submitted revision. You may stop or abstain.";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode { Run, Resume, Verify }

/// Trusted caller controls. A checkpoint observer receives no mutable grant.
/// The default transport runs only the compiled offline fixture.
pub struct Controls<'a> {
    pub trace: bool,
    pub deny_dispatch: bool,
    pub cancel: &'a AtomicBool,
    pub checkpoint: &'a dyn Fn(&str, usize, &str),
    pub(crate) transport: &'a dyn transport::Transport,
    channel: V,
}

impl<'a> Controls<'a> {
    pub fn new(cancel: &'a AtomicBool) -> Self {
        Self {
            trace: false, deny_dispatch: false, cancel, checkpoint: &|_, _, _| {},
            transport: &transport::Fixture, channel: "bd-rust/_fixture".into(),
        }
    }

    /// A trusted library host can supply its own disposable test channel.
    /// Its type and source commitment are frozen in addition to the protocol.
    /// Campaign files can never select a callback.
    pub fn with_fixture<T: transport::Transport>(
        mut self, fixture: &'a T, source: &[u8],
    ) -> Result<Self> {
        if source.is_empty() { return Err("missing fixture source".into()); }
        self.transport = fixture;
        self.channel = obj([
            ("type", std::any::type_name::<T>().into()),
            ("source", sha256(source).into()),
        ]);
        Ok(self)
    }
}

fn sources() -> V {
    macro_rules! inventory {
        ($($name:literal),+) => {
            obj([$(($name, sha256(include_bytes!($name)).into())),+])
        };
    }
    inventory!("lib.rs", "main.rs", "slot.rs", "controller.rs", "workspace.rs", "worker.rs",
               "memory.rs", "budget.rs", "journal.rs", "experiment.rs", "transport.rs",
               "policy.rs", "policy/fixture.rs", "policy/project.rs", "science.rs",
               "json.rs", "json/hash.rs", "../Cargo.toml", "../../Cargo.toml", "../../Cargo.lock")
}

fn freeze(seed: u32, adverse: bool, strategy: &str, nonce: &str, channel: &V) -> Result<(V, Vec<Scene>)> {
    let spec = transport::identity(strategy)?;
    transport::validate_identity(&spec)?;
    let scenes = (0..6).map(|block| Scene::generate(seed, block)).collect::<Result<Vec<_>>>()?;
    let descriptions: Vec<_> = scenes.iter().map(|s| s.description.clone()).collect();
    let jobs = experiment::schedule(seed, adverse, nonce, &descriptions)?;
    let limits = budget::limits();
    let plan = experiment::freeze(&jobs, &limits)?;
    let interfaces = obj([
        ("A", policy::operations("A")?), ("B", policy::operations("B")?),
        ("C", policy::operations("C")?),
    ]);
    let manifest = obj([
        ("schema", "offline-investigation.rust.v1".into()), ("nonce", nonce.into()),
        ("seed", seed.into()), ("adverse", adverse.into()), ("provider", spec), ("channel", channel.clone()),
        ("brief", BRIEF.into()), ("steps", policy::MAX_STEPS.into()), ("limits", limits),
        ("interfaces", interfaces), ("sources", sources()), ("science", science::sources()),
        ("generated_fields", digest(&arr(descriptions)).into()),
        ("assignments", jobs.into()), ("preregistration", plan), ("live_ready", false.into()),
    ]);
    Ok((manifest, scenes))
}

fn open_journals(root: &Path, manifest: &V, pin: &str, create: bool) -> Result<(Vec<Journal>, Journal)> {
    let open = if create { Journal::create } else { Journal::open };
    let mut slots = Vec::new();
    for job in manifest["assignments"].as_array().ok_or("missing assignments")? {
        let path = root.join("records").join(job["session"].as_str().ok_or("missing session")?);
        slots.push(open(&path, &obj([("manifest", pin.into()), ("job", job.clone())]))?);
    }
    let publication = open(&root.join("publication/summary"), &obj([("manifest", pin.into())]))?;
    Ok((slots, publication))
}

/// Allocate every authority before issuing the external manifest pin.
pub fn prepare(root: &Path, seed: u32, adverse: bool, strategy: &str) -> Result<String> {
    let cancel = AtomicBool::new(false);
    prepare_with(root, seed, adverse, strategy, &Controls::new(&cancel))
}

pub fn prepare_with(root: &Path, seed: u32, adverse: bool, strategy: &str,
                    controls: &Controls<'_>) -> Result<String> {
    let mut bytes = [0_u8; 16];
    File::open("/dev/urandom").and_then(|mut f| f.read_exact(&mut bytes))
        .map_err(|e| e.to_string())?;
    let nonce: String = bytes.iter().map(|b| format!("{b:02x}")).collect();
    let (manifest, _) = freeze(seed, adverse, strategy, &nonce, &controls.channel)?;
    let pin = digest(&manifest);
    workspace::create(root)?;
    let _guard = journal::scoped_lock(root)?;
    workspace::create(&root.join("private"))?;
    open_journals(root, &manifest, &pin, true)?;
    journal::atomic_write(&root.join("manifest.json"), &manifest)?;
    let parent = root.parent().filter(|p| !p.as_os_str().is_empty()).unwrap_or(Path::new("."));
    File::open(parent).and_then(|f| f.sync_all()).map_err(|e| e.to_string())?;
    Ok(pin)
}

fn check_allocations(parent: &Path, jobs: &[V], slots: &[Journal]) -> Result<()> {
    let mut allowed = BTreeSet::new();
    let mut earlier_open = false;
    for (job, journal) in jobs.iter().zip(slots) {
        if earlier_open && (journal.outcome().is_some() || !journal.records().is_empty()) {
            return Err("nonserial assignment history".into());
        }
        earlier_open |= journal.outcome().is_none();
        if let Some(first) = journal.records().first() {
            let session = job["session"].as_str().ok_or("missing session")?;
            if first["stage"].as_str() == Some("prepared") { continue; }
            if first["stage"].as_str() == Some("claimed")
                && !parent.join(session).try_exists().map_err(|e| e.to_string())?
            {
                allowed.insert(format!(".{session}.staging"));
            } else {
                allowed.insert(session.to_owned());
            }
        }
    }
    workspace::check_parent(parent, &allowed)
}

/// Run once, continue after interruption, or check a committed publication.
/// Verify and sealed resume share the same receipt-only reconstruction.
pub fn execute(root: &Path, pin: &str, mode: Mode, controls: &Controls<'_>) -> Result<V> {
    let _guard = journal::scoped_lock(root)?;
    let stored = journal::read(&root.join("manifest.json"))?;
    if digest(&stored) != pin { return Err("manifest pin mismatch".into()); }
    let seed = stored["seed"].as_u64().and_then(|v| u32::try_from(v).ok()).ok_or("bad seed")?;
    let (manifest, scenes) = freeze(
        seed, stored["adverse"].as_bool().ok_or("bad fault profile")?,
        stored["provider"]["strategy"].as_str().ok_or("bad strategy")?,
        stored["nonce"].as_str().ok_or("bad nonce")?, &controls.channel,
    )?;
    if digest(&manifest) != pin { return Err("frozen implementation or plan drift".into()); }
    let (mut journals, mut publication) = open_journals(root, &manifest, pin, false)?;
    let jobs = manifest["assignments"].as_array().ok_or("missing jobs")?;
    let parent = root.join("private");
    check_allocations(&parent, jobs, &journals)?;
    if mode == Mode::Run && journals.iter().any(|j| !j.records().is_empty() || j.outcome().is_some()) {
        return Err("use resume for existing work".into());
    }
    let sealed = journals.iter().all(|j| j.outcome().is_some());
    let published = publication.outcome().is_some();
    let target = root.join("report.json");
    let exists = match fs::symlink_metadata(&target) {
        Ok(_) => true,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => false,
        Err(e) => return Err(e.to_string()),
    };
    if !publication.records().is_empty() || (published && !exists) || (exists && !sealed)
        || (mode == Mode::Verify && !published) || (controls.deny_dispatch && !sealed)
    {
        return Err("inconsistent publication or incomplete replay".into());
    }
    if !sealed && controls.channel.as_str().is_some() {
        transport::fixture_executable()?;
    }
    let mut slots = Vec::new();
    for (job, journal) in jobs.iter().zip(&mut journals) {
        let block = job["block"].as_u64().ok_or("bad block")? as usize;
        let mut slot = Slot::new(job, &scenes[block], &manifest["provider"], pin, &parent)?;
        slot.drive(journal, controls)?;
        slots.push(slot);
    }
    if !sealed {
        // Reopen from durable authority after all checkpoint callbacks, even
        // those in later trials. No mutable projection can authorize a score.
        if digest(&journal::read(&root.join("manifest.json"))?) != pin {
            return Err("manifest changed during dispatch".into());
        }
        let (checked, witness) = open_journals(root, &manifest, pin, false)?;
        if witness.outcome().is_some() || !witness.records().is_empty()
            || target.try_exists().map_err(|e| e.to_string())?
            || checked.iter().any(|j| j.outcome().is_none())
        {
            return Err("incomplete or premature publication".into());
        }
        check_allocations(&parent, jobs, &checked)?;
        journals = checked;
        slots.clear();
        let mut replay = Controls::new(controls.cancel);
        replay.deny_dispatch = true;
        for (job, journal) in jobs.iter().zip(&mut journals) {
            let block = job["block"].as_u64().ok_or("bad block")? as usize;
            let mut slot = Slot::new(job, &scenes[block], &manifest["provider"], pin, &parent)?;
            slot.drive(journal, &replay)?;
            slots.push(slot);
        }
    }
    let rows = slots.iter().zip(&journals)
        .map(|(slot, journal)| slot.row(journal)).collect::<Result<Vec<_>>>()?;
    let report = experiment::report(&manifest["preregistration"], &rows)?;
    let commitment = obj([("report_sha256", digest(&report).into())]);
    if exists {
        if digest(&journal::read(&target)?) != digest(&report) {
            return Err("stored report changed".into());
        }
    } else {
        journal::atomic_write(&target, &report)?;
    }
    if let Some(previous) = publication.outcome() {
        if *previous != commitment { return Err("publication mismatch".into()); }
    } else if !publication.seal(&commitment)? {
        return Err("publication conflict".into());
    }
    if controls.trace {
        Ok(obj([
            ("report", report), ("assignments", manifest["assignments"].clone()),
            ("limits", manifest["limits"].clone()),
            ("slots", arr(slots.iter().zip(&journals).map(|(s, j)| s.trace(j)))),
        ]))
    } else { Ok(report) }
}
