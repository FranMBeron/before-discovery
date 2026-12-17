//! Single-flight, controller-owned authority for one assignment or publication.
//!
//! Only a successful, fresh claim grants dispatch. The ledger rename commits a
//! transition. A separately synced intent permits repair of its exact predecessor
//! after a crash. In this local trust model replacing all three files together
//! still requires an external witness to detect. Locks coordinate trusted POSIX
//! writers and are released by the OS on process exit.

use crate::json::{digest, obj, parse, sha256, Value as V};
use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
use std::path::{absolute, Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

const MAX_BYTES: u64 = 16 * 1024 * 1024;
static NEXT_FILE: AtomicU64 = AtomicU64::new(0);

fn io_error(err: io::Error) -> String {
    format!("journal I/O: {err}")
}

fn parent(path: &Path) -> Result<&Path, String> {
    match path.parent() {
        None => Err("file name required".into()),
        Some(p) if p.as_os_str().is_empty() => Ok(Path::new(".")),
        Some(p) => Ok(p),
    }
}

fn open_checked(path: &Path, directory: bool) -> Result<File, String> {
    let before = fs::symlink_metadata(path).map_err(io_error)?;
    let suitable = if directory {
        before.is_dir()
    } else {
        before.is_file() && before.nlink() == 1
    };
    if !suitable {
        return Err("expected directory or unaliased regular file".into());
    }
    let file = File::open(path).map_err(io_error)?;
    let after = file.metadata().map_err(io_error)?;
    if before.dev() != after.dev() || before.ino() != after.ino()
        || (!directory && after.nlink() != 1)
    {
        return Err("journal path changed while opening".into());
    }
    Ok(file)
}

/// Hold the returned handle for the whole controller operation.
pub fn lock(root: &Path) -> Result<File, String> {
    let dir = open_checked(root, true)?;
    dir.try_lock().map_err(|e| format!("cannot lock controller directory: {e:?}"))?;
    Ok(dir)
}

// Closing only the parent's handle can leave the lock held by another
// thread's child between fork and exec. Release the shared description at
// the transaction boundary. A process exit still closes handles normally.
pub(crate) struct DirectoryGuard(File);

impl Drop for DirectoryGuard {
    fn drop(&mut self) {
        let _ = self.0.unlock();
    }
}

pub(crate) fn scoped_lock(root: &Path) -> Result<DirectoryGuard, String> {
    lock(root).map(DirectoryGuard)
}

fn exists(path: &Path) -> Result<bool, String> {
    match fs::symlink_metadata(path) {
        Ok(_) => Ok(true),
        Err(err) if err.kind() == io::ErrorKind::NotFound => Ok(false),
        Err(err) => Err(io_error(err)),
    }
}

fn temporary(dir: &Path) -> Result<(PathBuf, File), String> {
    for _ in 0..128 {
        let n = NEXT_FILE.fetch_add(1, Ordering::Relaxed);
        let name = dir.join(format!(".write-{}-{n}", std::process::id()));
        match OpenOptions::new().write(true).create_new(true).mode(0o600).open(&name) {
            Ok(f) => return Ok((name, f)),
            Err(err) if err.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(err) => return Err(io_error(err)),
        }
    }
    Err("too many temporary files".into())
}

fn publish(path: &Path, bytes: &[u8]) -> Result<(), String> {
    if bytes.len() as u64 > MAX_BYTES {
        return Err("checkpoint too large".into());
    }
    let dir = parent(path)?;
    let folder = open_checked(dir, true)?;
    if exists(path)? {
        open_checked(path, false)?;
    }
    let (tmp, mut file) = temporary(dir)?;
    #[cfg(test)]
    tests::interrupt_write(&mut file, bytes);
    let result = file.write_all(bytes)
        .and_then(|()| file.sync_all())
        .and_then(|()| fs::rename(&tmp, path));
    if let Err(err) = result {
        let _ = fs::remove_file(&tmp);
        return Err(io_error(err));
    }
    folder.sync_all().map_err(io_error)
}

fn bytes(path: &Path) -> Result<Vec<u8>, String> {
    open_checked(parent(path)?, true)?;
    let mut data = Vec::new();
    open_checked(path, false)?.take(MAX_BYTES + 1).read_to_end(&mut data).map_err(io_error)?;
    if data.len() as u64 > MAX_BYTES {
        return Err("checkpoint too large".into());
    }
    Ok(data)
}

fn decode(data: &[u8]) -> Result<V, String> {
    parse(std::str::from_utf8(data).map_err(|_| "invalid UTF-8 checkpoint")?)
}

pub fn read(path: &Path) -> Result<V, String> {
    decode(&bytes(path)?)
}

fn valid(value: &V, depth: usize) -> bool {
    if depth > 48 {
        return false;
    }
    match value {
        V::Float(f) => f.is_finite(),
        V::Array(a) => a.iter().all(|v| valid(v, depth + 1)),
        V::Object(m) => m.values().all(|v| valid(v, depth + 1)),
        _ => true,
    }
}

pub fn atomic_write(path: &Path, value: &V) -> Result<(), String> {
    if !valid(value, 0) {
        return Err("invalid checkpoint".into());
    }
    publish(path, value.to_string().as_bytes())
}

fn object(value: &V) -> Result<(), String> {
    if !matches!(value, V::Object(m) if !m.is_empty()) || !valid(value, 0) {
        return Err("nonempty JSON object required".into());
    }
    Ok(())
}

fn anchor(current: &str, target: Option<&str>) -> V {
    let mut value = obj([
        ("current", current.into()),
        ("target", target.map(V::from).unwrap_or(V::Null)),
    ]);
    let checksum = digest(&value);
    value["sha256"] = checksum.into();
    value
}

fn pin(value: &V) -> Result<&str, String> {
    value.as_str().filter(|s| s.len() == 64 && s.bytes().all(|b| {
        b.is_ascii_digit() || (b'a'..=b'f').contains(&b)
    })).ok_or_else(|| "invalid anchor digest".into())
}

enum Transition<'a> {
    Prepare(&'a V),
    Claim,
    Record(&'a V),
    Settle,
    Seal(&'a V),
}

#[derive(Clone, Default)]
struct State {
    records: Vec<V>,
    outcome: Option<V>,
}

impl State {
    fn encode(&self, binding: &V) -> V {
        obj([
            ("schema", "journal.v1".into()),
            ("binding", binding.clone()),
            ("records", V::Array(self.records.clone())),
            ("outcome", self.outcome.clone().unwrap_or(V::Null)),
        ])
    }

    // A valid journal can still be an invalid successor. Each committed
    // operation has one inverse, so verify the intent even if both copies
    // already contain the target and the old bytes are no longer present.
    fn predecessor(&self, binding: &V) -> Result<String, String> {
        let mut prior = self.clone();
        if prior.outcome.take().is_none() {
            let row = prior.records.last_mut().ok_or("initial state cannot be a target")?;
            match row["stage"].as_str() {
                Some("prepared") => { prior.records.pop(); }
                Some("claimed") => row["stage"] = "prepared".into(),
                Some("recorded") => {
                    row["receipt"] = V::Null;
                    row["stage"] = "claimed".into();
                }
                Some("settled") => row["stage"] = "recorded".into(),
                _ => return Err("invalid target stage".into()),
            }
        }
        Ok(digest(&prior.encode(binding)))
    }

    fn advance(&mut self, op: Transition<'_>) -> Result<bool, String> {
        use Transition::*;
        if let Seal(outcome) = op {
            object(outcome)?;
            if let Some(prior) = &self.outcome {
                return if digest(prior) == digest(outcome) {
                    Ok(false)
                } else {
                    Err("changed outcome".into())
                };
            }
            self.outcome = Some(outcome.clone());
            return Ok(true);
        }
        if self.outcome.is_some() {
            return Err("sealed journal".into());
        }
        if let Prepare(request) = op {
            object(request)?;
            for key in ["action", "kind"] {
                if request[key].as_str().unwrap_or("").trim().is_empty() {
                    return Err("missing action or kind".into());
                }
            }
            if request["payload"].as_object().is_none() {
                return Err("invalid payload".into());
            }
            if let Some(prior) = self.records.iter().find(|r| r["request"]["action"] == request["action"]) {
                return if digest(&prior["request"]) == digest(request) {
                    Ok(false)
                } else {
                    Err("changed reservation".into())
                };
            }
            if let Some(last) = self.records.last() {
                if last["stage"].as_str() != Some("settled") {
                    return Err("outstanding reservation".into());
                }
            }
            self.records.push(obj([
                ("request", request.clone()),
                ("stage", "prepared".into()),
                ("receipt", V::Null),
            ]));
            return Ok(true);
        }
        let row = self.records.last_mut().ok_or("missing reservation")?;
        let stage = row["stage"].as_str().ok_or("missing stage")?;
        match op {
            Claim => {
                if stage != "prepared" {
                    return Ok(false);
                }
                row["stage"] = "claimed".into();
            }
            Record(receipt) => {
                object(receipt)?;
                if receipt["action"] != row["request"]["action"] {
                    return Err("wrong receipt action".into());
                }
                if !row["receipt"].is_null() {
                    return if digest(&row["receipt"]) == digest(receipt) {
                        Ok(false)
                    } else {
                        Err("changed receipt".into())
                    };
                }
                if stage != "claimed" {
                    return Err("receipt without claim".into());
                }
                row["receipt"] = receipt.clone();
                row["stage"] = "recorded".into();
            }
            Settle => match stage {
                "settled" => return Ok(false),
                "recorded" => row["stage"] = "settled".into(),
                _ => return Err("settlement without receipt".into()),
            },
            _ => unreachable!("prepare and seal handled above"),
        }
        Ok(true)
    }

    // Reconstruct through the same closed transition grammar used on writes.
    // A matching checksum alone cannot authorize an impossible history.
    fn replay(binding: &V, value: &V, revision: &str) -> Result<Self, String> {
        use Transition::*;
        let mut state = Self::default();
        for row in value["records"].as_array().ok_or("missing records")? {
            if !state.advance(Prepare(&row["request"]))? {
                return Err("duplicate action".into());
            }
            let stage = row["stage"].as_str().ok_or("missing stage")?;
            if stage != "prepared" {
                state.advance(Claim)?;
            }
            if matches!(stage, "recorded" | "settled") {
                state.advance(Record(&row["receipt"]))?;
            }
            if stage == "settled" {
                state.advance(Settle)?;
            }
        }
        if !value["outcome"].is_null() {
            state.advance(Seal(&value["outcome"]))?;
        }
        if digest(&state.encode(binding)) != revision {
            return Err("wrong binding or invalid history".into());
        }
        Ok(state)
    }
}

struct Files {
    projection: PathBuf,
    head: PathBuf,
    anchor: PathBuf,
}

impl Files {
    fn new(path: &Path) -> Result<Self, String> {
        let name = path.file_name().ok_or("missing journal name")?;
        let mut ledger = name.to_os_string();
        ledger.push(".ledger");
        let folder = parent(path)?;
        Ok(Self {
            projection: path.to_path_buf(),
            head: folder.join(ledger),
            anchor: folder.join(".anchors").join(name),
        })
    }

    fn guard(&self, create: bool) -> Result<DirectoryGuard, String> {
        let folder = parent(&self.projection)?;
        let pins = parent(&self.anchor)?;
        for dir in [folder, pins] {
            if create && !exists(dir)? {
                DirBuilder::new().mode(0o700).create(dir).map_err(io_error)?;
                open_checked(parent(dir)?, true)?.sync_all().map_err(io_error)?;
            }
            open_checked(dir, true)?;
        }
        scoped_lock(pins)
    }

    fn recover(
        &self,
        binding: &V,
        cached: Option<(&str, &State)>,
    ) -> Result<(State, String), String> {
        let pins = read(&self.anchor)?;
        let current = pin(&pins["current"])?;
        let target = if pins["target"].is_null() { None } else { Some(pin(&pins["target"])?) };
        if pins != anchor(current, target) || target == Some(current) {
            return Err("invalid journal anchor".into());
        }
        let body = bytes(&self.head)?;
        let head = sha256(&body);
        let projection = bytes(&self.projection)?;
        let repair = projection != body;
        if (head != current && target != Some(head.as_str()))
            || (repair && sha256(&projection) != current)
        {
            return Err("journal rollback or altered evidence".into());
        }
        // A cached state was validated at open and has no public mutable view.
        // Hash the on-disk authority on every transition, replay only on open.
        let state = match cached {
            Some((revision, state)) if revision == head.as_str() => state.clone(),
            Some(_) => return Err("stale writer, reopen journal".into()),
            None => State::replay(binding, &decode(&body)?, &head)?,
        };
        if target == Some(head.as_str()) && state.predecessor(binding)? != current {
            return Err("journal intent does not describe one transition".into());
        }
        if repair {
            publish(&self.projection, &body)?;
        }
        if target.is_some() {
            // The previous process might have died after renaming a file and
            // before syncing its directory. Finish that barrier before clearing intent.
            open_checked(parent(&self.head)?, true)?.sync_all().map_err(io_error)?;
            atomic_write(&self.anchor, &anchor(&head, None))?;
        }
        Ok((state, head))
    }
}

pub struct Journal {
    files: Files,
    binding: V,
    state: State,
    revision: String,
    #[cfg(test)]
    fail_after: Option<u8>,
}

impl Journal {
    /// Create before exposing a campaign pin. Partial initialization has no
    /// authority. If interrupted here, prepare again under a fresh absent root.
    pub fn create(path: &Path, binding: &V) -> Result<Self, String> {
        Self::init(path, binding, true)
    }

    pub fn open(path: &Path, binding: &V) -> Result<Self, String> {
        Self::init(path, binding, false)
    }

    fn init(path: &Path, binding: &V, create: bool) -> Result<Self, String> {
        object(binding)?;
        let files = Files::new(&absolute(path).map_err(io_error)?)?;
        let _guard = files.guard(create)?;
        if create {
            for artifact in [&files.projection, &files.head, &files.anchor] {
                if exists(artifact)? {
                    return Err("journal already exists".into());
                }
            }
            let initial = State::default().encode(binding);
            atomic_write(&files.head, &initial)?;
            atomic_write(&files.projection, &initial)?;
            atomic_write(&files.anchor, &anchor(&digest(&initial), None))?;
        }
        let (state, revision) = files.recover(binding, None)?;
        Ok(Self {
            files, binding: binding.clone(), state, revision,
            #[cfg(test)]
            fail_after: None,
        })
    }

    pub fn records(&self) -> &[V] {
        &self.state.records
    }

    pub fn outcome(&self) -> Option<&V> {
        self.state.outcome.as_ref()
    }

    pub fn prepare(&mut self, request: &V) -> Result<bool, String> {
        self.update(Transition::Prepare(request))
    }

    /// Dispatch only upon Ok(true). A committed claim survives lost acknowledgement.
    pub fn claim(&mut self) -> Result<bool, String> {
        self.update(Transition::Claim)
    }

    pub fn record(&mut self, receipt: &V) -> Result<bool, String> {
        self.update(Transition::Record(receipt))
    }

    pub fn settle(&mut self) -> Result<bool, String> {
        self.update(Transition::Settle)
    }

    pub fn seal(&mut self, outcome: &V) -> Result<bool, String> {
        self.update(Transition::Seal(outcome))
    }

    fn update(&mut self, op: Transition<'_>) -> Result<bool, String> {
        let _guard = self.files.guard(false)?;
        let (mut next, _) = self.files.recover(&self.binding, Some((&self.revision, &self.state)))?;
        if !next.advance(op)? {
            return Ok(false);
        }
        let encoded = next.encode(&self.binding);
        if !valid(&encoded, 0) {
            return Err("invalid checkpoint".into());
        }
        let body = encoded.to_string();
        if body.len() as u64 > MAX_BYTES {
            return Err("checkpoint too large".into());
        }
        let revision = sha256(body.as_bytes());
        let intent = anchor(&self.revision, Some(&revision)).to_string();
        let committed = anchor(&revision, None).to_string();
        let writes = [
            (&self.files.anchor, &intent),
            (&self.files.head, &body),
            (&self.files.projection, &body),
            (&self.files.anchor, &committed),
        ];
        for (_index, (path, data)) in writes.into_iter().enumerate() {
            publish(path, data.as_bytes())?;
            #[cfg(test)]
            if self.fail_after == Some(_index as u8 + 1) {
                return Err("simulated controller loss".into());
            }
        }
        self.state = next;
        self.revision = revision;
        Ok(true)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;
    use std::process::Command;

    thread_local! {
        static TORN_WRITE: std::cell::Cell<u8> = const { std::cell::Cell::new(0) };
    }

    // Only armed inside the isolated process of the durability test. Die
    // with both the journal lock and a half-written temporary file open.
    pub(super) fn interrupt_write(file: &mut File, body: &[u8]) {
        TORN_WRITE.with(|remaining| match remaining.get() {
            0 => {}
            1 => {
                file.write_all(&body[..body.len() / 2]).unwrap();
                std::process::exit(76);
            }
            n => remaining.set(n - 1),
        });
    }

    struct Temp(PathBuf);

    impl Temp {
        fn new() -> Self {
            let id = NEXT_FILE.fetch_add(1, Ordering::Relaxed);
            let path = std::env::temp_dir().join(format!("bd-journal-{}-{id}", std::process::id()));
            DirBuilder::new().mode(0o700).create(&path).unwrap();
            Self(path)
        }

        fn path(&self) -> PathBuf {
            self.0.join("records").join("trial")
        }

        fn create(&self) -> Journal {
            Journal::create(&self.path(), &binding()).unwrap()
        }

        fn open(&self) -> Journal {
            Journal::open(&self.path(), &binding()).unwrap()
        }
    }

    impl Drop for Temp {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn binding() -> V {
        obj([("session", "trial".into()), ("manifest", "frozen".into())])
    }

    fn request(action: &str) -> V {
        obj([
            ("action", action.into()),
            ("kind", "provider".into()),
            ("payload", obj([("budget", 25.into())])),
        ])
    }

    fn receipt() -> V {
        obj([("action", "one".into()), ("tokens", 15.into())])
    }

    fn outcome() -> V {
        obj([("status", "done".into())])
    }

    fn step(journal: &mut Journal, n: u8) -> Result<bool, String> {
        match n {
            0 => journal.prepare(&request("one")),
            1 => journal.claim(),
            2 => journal.record(&receipt()),
            3 => journal.settle(),
            4 => journal.seal(&outcome()),
            _ => unreachable!(),
        }
    }

    #[test]
    fn duplicate_descriptor_does_not_extend_an_ended_transaction() {
        let dir = Temp::new();
        let files = Files::new(&dir.path()).unwrap();
        let transaction = files.guard(true).unwrap();
        // Model the open file description shared with a concurrently
        // spawning child before its close-on-exec descriptors disappear.
        let inherited = transaction.0.try_clone().unwrap();
        assert!(files.guard(false).is_err());
        drop(transaction);
        let next = files.guard(false).unwrap();
        drop(inherited);
        assert!(files.guard(false).is_err());
        drop(next);
        assert!(files.guard(false).is_ok());
    }

    #[test]
    fn single_flight_stale_writer_and_exactly_once_settlement() {
        let temp = Temp::new();
        let mut j = temp.create();
        let mut stale = temp.open();
        assert!(j.prepare(&request("one")).unwrap());
        assert!(stale.prepare(&request("one")).is_err());
        assert!(!temp.open().prepare(&request("one")).unwrap());
        let mut changed = request("one");
        changed["kind"] = "tool".into();
        assert!(j.prepare(&changed).is_err());
        assert!(j.claim().unwrap());
        for _ in 0..2 {
            let mut reopened = temp.open();
            assert!(!reopened.claim().unwrap());
            assert!(reopened.prepare(&request("two")).is_err());
            assert!(reopened.settle().is_err());
        }
        assert!(j.record(&receipt()).unwrap());
        assert!(temp.open().settle().unwrap());
        for _ in 0..2 {
            let mut reopened = temp.open();
            assert!(!reopened.record(&receipt()).unwrap());
            assert!(!reopened.settle().unwrap());
            assert!(!reopened.claim().unwrap());
            assert_eq!(reopened.records().len(), 1);
            assert_eq!(reopened.records()[0]["receipt"], receipt());
            let mut changed = receipt();
            changed["tokens"] = 0.into();
            assert!(reopened.record(&changed).is_err());
        }
        let mut j = temp.open();
        assert!(j.prepare(&request("two")).unwrap());
        assert!(j.claim().unwrap());
        assert!(j.record(&receipt()).is_err());
    }

    #[test]
    fn racing_writers_cannot_both_grant_dispatch() {
        let temp = Temp::new();
        let mut first = temp.create();
        assert!(first.prepare(&request("one")).unwrap());
        let mut second = temp.open();
        let gate = std::sync::Arc::new(std::sync::Barrier::new(2));
        let start = gate.clone();
        let other = std::thread::spawn(move || {
            start.wait();
            second.claim()
        });
        gate.wait();
        let grants = [first.claim(), other.join().unwrap()];
        assert_eq!(grants.into_iter().filter(|v| matches!(v, Ok(true))).count(), 1);
        assert!(!temp.open().claim().unwrap());
    }

    #[test]
    fn rejects_invalid_order_missing_fields_and_nonfinite_values() {
        let temp = Temp::new();
        let mut j = temp.create();
        assert!(j.claim().is_err());
        assert!(j.record(&receipt()).is_err());
        assert!(j.settle().is_err());
        for bad in [V::Null, request(" "), receipt(), obj([])] {
            assert!(j.prepare(&bad).is_err());
        }
        let mut bad = request("invalid");
        bad["payload"]["budget"] = V::Float(f64::NAN);
        assert!(j.prepare(&bad).is_err());
        assert!(temp.open().records().is_empty());
        assert!(j.prepare(&request("one")).unwrap());
        assert!(j.record(&receipt()).is_err());
        assert!(j.settle().is_err());
        assert!(j.claim().unwrap());
        let mut bad = receipt();
        bad["tokens"] = V::Float(f64::INFINITY);
        assert!(j.record(&bad).is_err());
        assert!(temp.open().records()[0]["receipt"].is_null());
    }

    #[test]
    fn sealed_unknown_never_reissues_or_becomes_zero() {
        let temp = Temp::new();
        let mut j = temp.create();
        assert!(j.prepare(&request("one")).unwrap());
        assert!(j.claim().unwrap());
        let mut unknown = receipt();
        unknown["tokens"] = V::Null;
        assert!(j.record(&unknown).unwrap());
        let pending = obj([("status", "pending".into())]);
        assert!(j.seal(&pending).unwrap());
        for _ in 0..2 {
            let mut j = temp.open();
            assert_eq!(j.outcome(), Some(&pending));
            assert_eq!(j.records()[0]["receipt"], unknown);
            assert!(!j.seal(&pending).unwrap());
            assert!(j.seal(&outcome()).is_err());
            assert!(j.claim().is_err());
            assert!(j.settle().is_err());
            assert!(j.prepare(&request("two")).is_err());
        }
    }

    #[test]
    fn crash_after_each_rename_of_each_transition_replays_twice() {
        for n in 0..5 {
            for at in 1..=4 {
                let temp = Temp::new();
                let mut j = temp.create();
                for earlier in 0..n {
                    assert!(step(&mut j, earlier).unwrap());
                }
                let before = j.revision.clone();
                j.fail_after = Some(at);
                assert!(step(&mut j, n).is_err());
                let mut restored = temp.open();
                assert_eq!(restored.revision == before, at == 1);
                if at == 1 {
                    assert!(step(&mut restored, n).unwrap());
                }
                for _ in 0..2 {
                    let mut replay = temp.open();
                    assert!(!step(&mut replay, n).unwrap());
                    assert_eq!(replay.records(), restored.records());
                    assert_eq!(replay.outcome(), restored.outcome());
                }
            }
        }
    }

    #[test]
    fn live_writer_and_reopens_reject_coordinated_receipt_changes() {
        let temp = Temp::new();
        let mut j = temp.create();
        for n in 0..3 {
            assert!(step(&mut j, n).unwrap());
        }
        let original = bytes(&j.files.head).unwrap();
        let mut altered = j.state.clone();
        altered.records[0]["receipt"]["tokens"] = 0.into();
        let replacement = altered.encode(&binding());
        for path in [&j.files.head, &j.files.projection] {
            atomic_write(path, &replacement).unwrap();
        }
        assert!(j.settle().is_err());
        for _ in 0..2 {
            assert!(Journal::open(&temp.path(), &binding()).is_err());
        }
        for path in [&j.files.head, &j.files.projection] {
            assert_eq!(read(path).unwrap(), replacement);
            fs::write(path, &original).unwrap();
        }
        assert!(j.settle().unwrap());
        assert!(!temp.open().settle().unwrap());
        assert_eq!(temp.open().records()[0]["receipt"], receipt());
    }

    #[test]
    fn a_checksummed_intent_cannot_reverse_or_skip_a_transition() {
        let temp = Temp::new();
        let mut j = temp.create();
        assert!(j.prepare(&request("one")).unwrap());
        let prepared = bytes(&j.files.head).unwrap();
        assert!(j.claim().unwrap());
        let claimed = bytes(&j.files.head).unwrap();
        assert!(j.record(&receipt()).unwrap());
        let recorded = bytes(&j.files.head).unwrap();
        // A valid history by itself cannot justify rewriting the readable
        // copy. Reversing the claim here would allow a second dispatch.
        for (old, new) in [(&claimed, &prepared), (&prepared, &recorded)] {
            let intent = anchor(&sha256(old), Some(&sha256(new)));
            atomic_write(&j.files.anchor, &intent).unwrap();
            fs::write(&j.files.head, new).unwrap();
            for visible in [old, new] {
                fs::write(&j.files.projection, visible).unwrap();
                for _ in 0..2 {
                    assert!(Journal::open(&temp.path(), &binding()).is_err());
                    assert_eq!(&bytes(&j.files.projection).unwrap(), visible);
                    assert_eq!(read(&j.files.anchor).unwrap(), intent);
                }
            }
        }
    }

    #[test]
    fn interrupted_intent_cannot_repair_an_unpinned_predecessor() {
        let temp = Temp::new();
        let mut j = temp.create();
        let ancient = bytes(&j.files.projection).unwrap();
        assert!(j.prepare(&request("one")).unwrap());
        let prepared = bytes(&j.files.projection).unwrap();
        j.fail_after = Some(2);
        assert!(j.claim().is_err());
        fs::write(&j.files.projection, ancient).unwrap();
        assert!(Journal::open(&temp.path(), &binding()).is_err());
        fs::write(&j.files.projection, prepared).unwrap();
        // An uncommitted temporary file is never read as journal state.
        fs::write(parent(&j.files.head).unwrap().join(".write-0-0"), b"{").unwrap();
        assert!(!temp.open().claim().unwrap());
    }

    #[test]
    fn stale_copy_is_not_an_interrupted_rename() {
        let temp = Temp::new();
        let mut j = temp.create();
        for n in 0..5 {
            let old = bytes(&j.files.head).unwrap();
            assert!(step(&mut j, n).unwrap());
            let current = bytes(&j.files.head).unwrap();
            for mask in 1..=3 {
                let files = [&j.files.head, &j.files.projection];
                for (index, file) in files.iter().enumerate() {
                    if mask & (1 << index) != 0 {
                        fs::write(file, &old).unwrap();
                    }
                }
                assert!(Journal::open(&temp.path(), &binding()).is_err());
                for file in files {
                    fs::write(file, &current).unwrap();
                }
                assert_eq!(temp.open().revision, j.revision);
            }
        }
    }

    #[test]
    fn partial_initialization_has_no_authority() {
        let temp = Temp::new();
        let files = Files::new(&temp.path()).unwrap();
        let initial = State::default().encode(&binding());
        {
            let _guard = files.guard(true).unwrap();
            atomic_write(&files.head, &initial).unwrap();
        }
        assert!(Journal::open(&temp.path(), &binding()).is_err());
        assert!(Journal::create(&temp.path(), &binding()).is_err());
        atomic_write(&files.projection, &initial).unwrap();
        assert!(Journal::open(&temp.path(), &binding()).is_err());
        assert!(Journal::create(&temp.path(), &binding()).is_err());
        assert!(Temp::new().create().records().is_empty());
    }

    #[test]
    fn reject_aliases_missing_files_bad_anchors_and_cross_trial_reuse() {
        let temp = Temp::new();
        let j = temp.create();
        let mut other = binding();
        other["session"] = "other".into();
        assert!(Journal::open(&temp.path(), &other).is_err());
        other = binding();
        other["manifest"] = "other".into();
        assert!(Journal::open(&temp.path(), &other).is_err());
        let saved = temp.0.join("saved");
        for file in [&j.files.head, &j.files.projection, &j.files.anchor] {
            fs::rename(file, &saved).unwrap();
            assert!(Journal::open(&temp.path(), &binding()).is_err());
            assert!(Journal::create(&temp.path(), &binding()).is_err());
            symlink(&saved, file).unwrap();
            assert!(Journal::open(&temp.path(), &binding()).is_err());
            fs::remove_file(file).unwrap();
            fs::hard_link(&saved, file).unwrap();
            assert!(Journal::open(&temp.path(), &binding()).is_err());
            fs::remove_file(file).unwrap();
            fs::rename(&saved, file).unwrap();
        }
        let mut forged = read(&j.files.anchor).unwrap();
        forged["sha256"] = "not-a-digest".into();
        atomic_write(&j.files.anchor, &forged).unwrap();
        assert!(Journal::open(&temp.path(), &binding()).is_err());
    }

    #[test]
    fn checksummed_impossible_histories_are_not_authority() {
        let temp = Temp::new();
        let mut j = temp.create();
        for n in 0..4 {
            assert!(step(&mut j, n).unwrap());
        }
        let row = j.records()[0].clone();
        let mut malformed = row.clone();
        malformed["stage"] = "forged".into();
        let mut other = row.clone();
        other["receipt"]["action"] = "other".into();
        let mut missing = row.clone();
        missing["receipt"] = V::Null;
        for rows in [vec![row.clone(), row], vec![malformed], vec![other], vec![missing]] {
            let mut value = j.state.encode(&binding());
            value["records"] = V::Array(rows);
            atomic_write(&j.files.head, &value).unwrap();
            atomic_write(&j.files.projection, &value).unwrap();
            atomic_write(&j.files.anchor, &anchor(&digest(&value), None)).unwrap();
            assert!(Journal::open(&temp.path(), &binding()).is_err());
        }
    }

    #[test]
    fn process_exit_during_grant_and_receipt_publication() {
        const CHILD: &str = "BD_JOURNAL_TEST_CHILD";
        if let Ok(mode) = std::env::var(CHILD) {
            let _guard = lock(Path::new(".")).unwrap();
            let mut j = Journal::open(Path::new("records/trial"), &binding()).unwrap();
            assert!(j.claim().unwrap());
            File::create_new("dispatched").unwrap().sync_all().unwrap();
            if let Some(n) = mode.strip_prefix("torn-") {
                TORN_WRITE.set(n.parse().unwrap());
                let _ = j.record(&receipt());
                panic!("expected interruption during receipt write");
            }
            if mode == "receipt" {
                j.fail_after = Some(2);
                assert!(j.record(&receipt()).is_err());
            }
            std::process::exit(75);
        }
        for mode in ["lost", "receipt", "torn-1", "torn-2", "torn-3", "torn-4"] {
            let temp = Temp::new();
            assert!(temp.create().prepare(&request("one")).unwrap());
            let status = Command::new(std::env::current_exe().unwrap())
                .current_dir(&temp.0)
                .env_clear()
                .env(CHILD, mode)
                .args(["--exact", "journal::tests::process_exit_during_grant_and_receipt_publication"])
                .status()
                .unwrap();
            let torn = mode.starts_with("torn-");
            assert_eq!(status.code(), Some(if torn { 76 } else { 75 }));
            let _guard = lock(&temp.0).unwrap();
            assert!(lock(&temp.0).is_err());
            assert!(temp.0.join("dispatched").is_file());
            // The ledger rename (write 2) commits a receipt, even when the
            // projection or final anchor fails while being written.
            let committed = matches!(mode, "receipt" | "torn-3" | "torn-4");
            for replay in 0..2 {
                let mut j = temp.open();
                assert!(!j.claim().unwrap());
                if committed {
                    assert_eq!(j.settle().unwrap(), replay == 0);
                    assert_eq!(j.records()[0]["receipt"], receipt());
                } else {
                    assert!(j.settle().is_err());
                    assert_eq!(j.records()[0]["stage"].as_str(), Some("claimed"));
                    assert!(j.records()[0]["receipt"].is_null());
                }
            }
        }
    }
}
