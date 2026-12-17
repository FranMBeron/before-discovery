//! One local, versioned workspace. Only the host supplies the app data directory.
//! The digest detects corruption. It cannot detect restoration of a valid older
//! file or protect against an adversary who controls the user's home directory.

use discovery::json::{arr, obj, parse, sha256, Value};
use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{ErrorKind, Read, Write};
#[cfg(unix)]
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
#[cfg(windows)]
use std::os::windows::fs::MetadataExt;
use std::path::Path;

const STATE: &str = "workspace.json";
const PENDING: &str = ".workspace.pending";
const MAX_REVISION: u64 = (1 << 53) - 1; // Exact round trip through a JS number.
const MAX_NOTE: usize = 32_768;
// Canonical JSON can expand a four-byte character to twelve ASCII bytes.
const MAX_FILE: u64 = 320 * 1024;
const CORRUPT: &str = "Invalid workspace. Existing data was left untouched.";
const UNAVAILABLE: &str = "Workspace storage is unavailable.";
const UNSAFE: &str = "Unsafe workspace location.";
const SLOTS: [&str; 3] = ["local", "vps", "tailscale"];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Profile {
    pub kind: String,
    pub label: String,
    pub cores: u32,
    pub memory: u32,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Snapshot {
    pub revision: u64,
    pub notes: [String; 3],
    pub profiles: Vec<Profile>,
}

impl Default for Snapshot {
    fn default() -> Self {
        Self {
            revision: 0,
            notes: Default::default(),
            profiles: SLOTS
                .into_iter()
                .zip([("Local Mac", 8, 16), ("Remote Lab", 4, 8), ("Mesh Lab", 4, 8)])
                .map(|(kind, (label, cores, memory))| Profile {
                    kind: kind.into(),
                    label: label.into(),
                    cores,
                    memory,
                })
                .collect(),
        }
    }
}

impl Snapshot {
    fn validate(&self) -> Result<(), String> {
        if !(1..=MAX_REVISION).contains(&self.revision) {
            return Err("Invalid workspace revision.".into());
        }
        for note in &self.notes {
            if note.len() > MAX_NOTE
                || note
                    .chars()
                    .any(|c| c.is_control() && !matches!(c, '\n' | '\t'))
            {
                return Err("Notes must be plain text up to 32,768 UTF-8 bytes each.".into());
            }
        }
        if self.profiles.iter().map(|p| p.kind.as_str()).ne(SLOTS) {
            return Err("Expected local, VPS and Tailscale profiles in order.".into());
        }
        for p in &self.profiles {
            let label = p.label.as_bytes();
            if !(1..=32).contains(&label.len())
                || !label[0].is_ascii_alphanumeric()
                || label.ends_with(b" ")
                || !label
                    .iter()
                    .all(|b| b.is_ascii_alphanumeric() || matches!(b, b' ' | b'-'))
            {
                return Err("Invalid profile label.".into());
            }
            if !(1..=64).contains(&p.cores) || !(1..=256).contains(&p.memory) {
                return Err("Expected 1–64 cores and 1–256 GiB.".into());
            }
        }
        Ok(())
    }

    fn encode(&self) -> String {
        let profiles = arr(self.profiles.iter().map(|p| {
            obj([
                ("kind", p.kind.as_str().into()),
                ("label", p.label.as_str().into()),
                ("cores", p.cores.into()),
                ("memory", p.memory.into()),
            ])
        }));
        let payload = obj([
            ("version", 1.into()),
            ("revision", self.revision.into()),
            ("notes", arr(self.notes.iter().map(|s| s.as_str().into()))),
            ("profiles", profiles),
        ]);
        let digest = sha256(payload.to_string().as_bytes());
        obj([("payload", payload), ("sha256", digest.into())]).to_string()
    }

    fn decode(text: &str) -> Result<Self, String> {
        fn string(value: &Value) -> Result<String, String> {
            value
                .as_str()
                .map(str::to_owned)
                .ok_or_else(|| CORRUPT.into())
        }
        fn number(value: &Value) -> Result<u32, String> {
            value
                .as_u64()
                .and_then(|n| n.try_into().ok())
                .ok_or_else(|| CORRUPT.into())
        }

        let envelope = parse(text).map_err(|_| CORRUPT)?;
        let body = &envelope["payload"];
        let notes = &body["notes"];
        let mut profiles = Vec::new();
        for i in 0..SLOTS.len() {
            let p = &body["profiles"][i];
            profiles.push(Profile {
                kind: string(&p["kind"])?,
                label: string(&p["label"])?,
                cores: number(&p["cores"])?,
                memory: number(&p["memory"])?,
            });
        }
        let snapshot = Self {
            revision: body["revision"].as_u64().ok_or(CORRUPT)?,
            notes: [string(&notes[0])?, string(&notes[1])?, string(&notes[2])?],
            profiles,
        };
        snapshot.validate().map_err(|_| CORRUPT)?;
        // Compare the whole canonical envelope, including version, field names,
        // array lengths and checksum. A valid digest alone cannot admit new keys.
        if snapshot.encode() != text {
            return Err(CORRUPT.into());
        }
        Ok(snapshot)
    }
}

pub fn private_dir() -> DirBuilder {
    #[cfg(unix)]
    {
        let mut builder = DirBuilder::new();
        builder.mode(0o700);
        builder
    }
    #[cfg(windows)]
    { DirBuilder::new() } // Inherit the current user's AppData ACL.
}

#[cfg(windows)]
#[path = "windows_store.rs"]
mod windows;

fn lock(root: &Path) -> Result<File, String> {
    if !root.is_absolute() {
        return Err(UNSAFE.into());
    }
    private_dir()
        .recursive(true)
        .create(root)
        .map_err(|_| UNAVAILABLE)?;
    let meta = fs::symlink_metadata(root).map_err(|_| UNAVAILABLE)?;
    if !meta.is_dir() {
        return Err(UNSAFE.into());
    }
    #[cfg(unix)]
    let dir = File::open(root).map_err(|_| UNAVAILABLE)?;
    #[cfg(windows)]
    let dir = {
        windows::check_attrs(meta.file_attributes())?;
        windows::open(&root.join(".workspace.lock"), true)?
    };
    dir.try_lock().map_err(|_| "Workspace busy. Try again.")?;
    Ok(dir)
}

fn regular(path: &Path) -> Result<Option<fs::Metadata>, String> {
    match fs::symlink_metadata(path) {
        Ok(meta) if meta.is_file() => {
            #[cfg(unix)]
            if meta.nlink() != 1 { return Err(UNSAFE.into()); }
            #[cfg(windows)]
            {
                windows::check_attrs(meta.file_attributes())?;
                windows::open(path, false)?;
            }
            Ok(Some(meta))
        }
        Ok(_) => Err(UNSAFE.into()),
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(None),
        Err(_) => Err(UNAVAILABLE.into()),
    }
}

fn read_locked(root: &Path) -> Result<Snapshot, String> {
    let path = root.join(STATE);
    let Some(meta) = regular(&path)? else {
        return Ok(Snapshot::default());
    };
    if meta.len() > MAX_FILE {
        return Err(CORRUPT.into());
    }
    #[cfg(unix)]
    let file = {
        let file = File::open(path).map_err(|_| UNAVAILABLE)?;
        let opened = file.metadata().map_err(|_| UNAVAILABLE)?;
        if (meta.dev(), meta.ino()) != (opened.dev(), opened.ino()) {
            return Err(UNSAFE.into());
        }
        file
    };
    #[cfg(windows)]
    let file = windows::open(&path, false)?;
    let mut text = String::new();
    let len = file
        .take(MAX_FILE + 1)
        .read_to_string(&mut text)
        .map_err(|_| CORRUPT)?;
    if len as u64 != meta.len() {
        return Err(CORRUPT.into());
    }
    Snapshot::decode(&text)
}

/// Only create a fresh, complete JSON worksheet inside the workspace.
pub fn export_review(root: &Path, text: &str) -> Result<String, String> {
    const INVALID: &str = "Invalid review draft.";
    if text.len() > 192 * 1024 { return Err(INVALID.into()); }
    let doc: serde_json::Value = serde_json::from_str(text).map_err(|_| INVALID)?;
    let id = doc["venue"].as_str().ok_or(INVALID)?;
    if !matches!(id, "aas" | "aa" | "openreview" | "arxiv")
        || doc["schema"] != "bd.review.v1" || doc["status"] != "local-draft"
        || !doc["metadata"].is_object()
        || doc["manuscript"].as_str().is_none_or(|s| s.trim().is_empty())
    {
        return Err(INVALID.into());
    }
    let _guard = lock(root)?;
    let stamp = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
        .map_err(|_| UNAVAILABLE)?.as_nanos();
    let name = format!("review-{id}-{stamp}");
    let output = root.join(format!("{name}.json"));
    let pending = root.join(format!(".{name}.pending"));
    let mut options = OpenOptions::new();
    #[cfg(unix)]
    options.mode(0o600);
    let mut file = options.write(true).create_new(true).open(&pending).map_err(|_| UNAVAILABLE)?;
    let written = file.write_all(text.as_bytes()).and_then(|_| file.sync_all());
    drop(file);
    // Creating a link fails on collision instead of replacing a previous export.
    let result = written.and_then(|_| fs::hard_link(&pending, &output));
    let _ = fs::remove_file(&pending);
    result.map_err(|_| UNAVAILABLE)?;
    Ok(output.display().to_string())
}

pub fn load(root: &Path) -> Result<Snapshot, String> {
    let _lock = lock(root)?;
    read_locked(root)
}

pub fn save(
    root: &Path,
    expected_revision: u64,
    notes: [String; 3],
    profiles: Vec<Profile>,
) -> Result<Snapshot, String> {
    let next = Snapshot {
        revision: expected_revision.checked_add(1).ok_or("Revision overflow.")?,
        notes,
        profiles,
    };
    next.validate()?;
    let _dir = lock(root)?;
    if read_locked(root)?.revision != expected_revision {
        return Err("Workspace changed. Reload before saving.".into());
    }
    // A crashed writer can leave a temporary file. Only a rename commits it.
    let pending = root.join(PENDING);
    if regular(&pending)?.is_some() {
        fs::remove_file(&pending).map_err(|_| UNAVAILABLE)?;
    }
    let mut options = OpenOptions::new();
    #[cfg(unix)]
    options.mode(0o600);
    let mut file = options.write(true).create_new(true)
        .open(&pending)
        .map_err(|_| UNAVAILABLE)?;
    file.write_all(next.encode().as_bytes())
        .and_then(|_| file.sync_all())
        .map_err(|_| UNAVAILABLE)?;
    drop(file);
    #[cfg(unix)]
    {
        fs::rename(pending, root.join(STATE)).map_err(|_| UNAVAILABLE)?;
        _dir.sync_all().map_err(|_| "Save durability uncertain. Reload before saving.")?;
    }
    #[cfg(windows)]
    windows::replace(&pending, &root.join(STATE))?;
    Ok(next)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[cfg(unix)]
    use std::os::unix::fs::symlink;
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicUsize, Ordering};

    struct Temp(PathBuf);

    impl Temp {
        fn new() -> Self {
            static NEXT: AtomicUsize = AtomicUsize::new(0);
            let id = NEXT.fetch_add(1, Ordering::Relaxed);
            let path =
                std::env::temp_dir().join(format!("bd-store-{}-{id}", std::process::id()));
            private_dir().create(&path).unwrap();
            Self(path)
        }
    }

    impl Drop for Temp {
        fn drop(&mut self) {
            fs::remove_dir_all(&self.0).unwrap();
        }
    }

    #[test]
    fn exports_private_reviews_without_modifying_workspace() {
        let temp = Temp::new();
        let root = temp.0.join("workspace");
        let data = r#"{"schema":"bd.review.v1","venue":"aa","status":"local-draft","metadata":{},"manuscript":"Example"}"#;
        for bad in ["{}".into(), data.replace("aa", "../other"), data.replace("local-draft", "sent"),
                    data.replace("Example", &"x".repeat(192 * 1024))] {
            assert!(export_review(&root, &bad).is_err());
        }
        assert!(!root.exists());
        let first = PathBuf::from(export_review(&root, data).unwrap());
        assert_eq!(first.parent(), Some(root.as_path()));
        assert_eq!(first.extension().unwrap(), "json");
        assert_eq!(fs::read_to_string(&first).unwrap(), data);
        assert_eq!(load(&root).unwrap(), Snapshot::default());
        #[cfg(unix)]
        assert_eq!(fs::metadata(first).unwrap().mode() & 0o077, 0);
    }

    fn persist(root: &Path, snapshot: &Snapshot) -> Result<Snapshot, String> {
        save(
            root,
            snapshot.revision,
            snapshot.notes.clone(),
            snapshot.profiles.clone(),
        )
    }

    #[test]
    fn first_open_and_restart_round_trip_without_interpreting_notes() {
        let temp = Temp::new();
        let root = temp.0.join("workspace");
        let mut state = load(&root).unwrap();
        assert_eq!(state, Snapshot::default());
        assert!(!root.join(STATE).exists());

        state.notes = [
            "tab\tand line\nquote \"α\"".into(),
            "../../not-a-path".into(),
            "<script>test</script>".into(),
        ];
        state.profiles[1].label = "Lab-2".into();
        state.profiles[1].cores = 64;
        state.profiles[1].memory = 256;
        let saved = persist(&root, &state).unwrap();
        state.revision = 1;
        assert_eq!(saved, state);
        assert_eq!(load(&root).unwrap(), saved);
        assert_eq!(fs::read_dir(&root).unwrap().count(), if cfg!(windows) { 2 } else { 1 });
        #[cfg(unix)]
        assert_eq!(fs::metadata(root.join(STATE)).unwrap().mode() & 0o077, 0);
        assert_eq!(persist(&root, &saved).unwrap().revision, 2);
    }

    #[test]
    fn byte_limits_cover_worst_case_json_expansion_and_reject_controls() {
        let root = Temp::new();
        let mut state = Snapshot::default();
        state.notes.fill("🔭".repeat(MAX_NOTE / 4));
        let saved = persist(&root.0, &state).unwrap();
        assert_eq!(load(&root.0).unwrap(), saved);
        for suffix in ["x", "\r", "\0", "\u{7f}", "\u{85}"] {
            let mut invalid = saved.clone();
            if suffix != "x" {
                invalid.notes[1].clear();
            }
            invalid.notes[1].push_str(suffix);
            assert!(persist(&root.0, &invalid).is_err());
        }
        assert_eq!(load(&root.0).unwrap(), saved);
    }

    #[test]
    fn only_ordered_profile_slots_and_display_metadata_are_allowed() {
        let root = Temp::new();
        let mut original = Snapshot::default();
        original.profiles[0].label = "A".repeat(32);
        original.profiles[0].cores = 1;
        original.profiles[0].memory = 1;
        let saved = persist(&root.0, &original).unwrap();
        for label in [
            "", " space", "space ", "-bad", "x@y", "ip.addr", "/path", "x:y",
            "a\nb", "é", &"a".repeat(33),
        ] {
            let mut invalid = saved.clone();
            invalid.profiles[0].label = label.into();
            assert!(persist(&root.0, &invalid).is_err());
        }
        for (cores, memory) in [(0, 8), (65, 8), (4, 0), (4, 257)] {
            let mut invalid = saved.clone();
            invalid.profiles[2].cores = cores;
            invalid.profiles[2].memory = memory;
            assert!(persist(&root.0, &invalid).is_err());
        }
        let mut invalid = saved.clone();
        invalid.profiles.swap(1, 2);
        assert!(persist(&root.0, &invalid).is_err());
        invalid.profiles[1].kind = "ssh".into();
        assert!(persist(&root.0, &invalid).is_err());
        invalid.profiles[1].kind = "vps".into();
        assert!(persist(&root.0, &invalid).is_err());
        invalid.profiles.clear();
        assert!(persist(&root.0, &invalid).is_err());
        assert_eq!(load(&root.0).unwrap(), saved);
    }

    #[test]
    fn stale_and_locked_writers_never_replace_a_committed_snapshot() {
        let root = Temp::new();
        let initial = Snapshot::default();
        let dir = lock(&root.0).unwrap();
        assert!(persist(&root.0, &initial).is_err());
        assert!(load(&root.0).is_err());
        drop(dir);
        let saved = persist(&root.0, &initial).unwrap();
        assert!(persist(&root.0, &initial).is_err());
        assert_eq!(load(&root.0).unwrap(), saved);
    }

    #[test]
    fn simultaneous_writers_can_commit_only_one_copy_of_a_revision() {
        let temp = Temp::new();
        let root = &temp.0;
        let ready = std::sync::Barrier::new(2);
        let write = |label: &str| {
            let mut draft = Snapshot::default();
            draft.notes[0] = label.to_string();
            ready.wait();
            persist(root, &draft)
        };
        let results = std::thread::scope(|scope| {
            let first = scope.spawn(|| write("alpha"));
            let second = scope.spawn(|| write("beta"));
            [first.join().unwrap(), second.join().unwrap()]
        });
        let committed: Vec<_> = results.into_iter().flatten().collect();
        assert_eq!(committed.len(), 1);
        assert_eq!(committed[0].revision, 1);
        assert_eq!(load(root).unwrap(), committed[0]);
    }

    #[test]
    fn interrupted_write_is_never_promoted_and_next_save_can_recover() {
        let root = Temp::new();
        let pending = root.0.join(PENDING);
        fs::write(&pending, "truncated").unwrap();
        let initial = load(&root.0).unwrap();
        assert_eq!(initial, Snapshot::default());
        let saved = persist(&root.0, &initial).unwrap();
        let mut uncommitted = saved.clone();
        uncommitted.notes[0] = "partial".into();
        uncommitted.revision += 1;
        fs::write(&pending, uncommitted.encode()).unwrap();
        assert_eq!(load(&root.0).unwrap(), saved);
        assert_eq!(persist(&root.0, &saved).unwrap().notes, saved.notes);
        assert!(!pending.exists());
    }

    #[test]
    fn corruption_never_falls_back_or_overwrites_disk() {
        let root = Temp::new();
        let path = root.0.join(STATE);
        let saved = persist(&root.0, &Snapshot::default()).unwrap();
        let encoded = saved.encode();
        for bytes in [
            vec![],
            vec![0xff],
            vec![b'x'; MAX_FILE as usize + 1],
            encoded.as_bytes()[..encoded.len() - 1].to_vec(),
            encoded.replace("Local Mac", "Local Lab").into_bytes(),
            encoded.replace("\"version\":1", "\"version\":2").into_bytes(),
            encoded
                .replace("\"sha256\":", "\"other\":true,\"sha256\":")
                .into_bytes(),
        ] {
            fs::write(&path, &bytes).unwrap();
            assert_eq!(load(&root.0).unwrap_err(), CORRUPT);
            assert!(persist(&root.0, &saved).is_err());
            assert_eq!(fs::read(&path).unwrap(), bytes);
        }
    }

    #[test]
    fn correct_digest_does_not_bypass_validation() {
        let root = Temp::new();
        let path = root.0.join(STATE);
        let mut snapshot = Snapshot::default();
        fs::write(&path, snapshot.encode()).unwrap();
        assert!(load(&root.0).is_err()); // Revision zero exists only in memory.
        snapshot.revision = 1;
        snapshot.profiles[0].memory = 0;
        fs::write(&path, snapshot.encode()).unwrap();
        assert!(load(&root.0).is_err());
        snapshot.profiles[0].memory = 8;
        snapshot.profiles.push(snapshot.profiles[0].clone());
        fs::write(&path, snapshot.encode()).unwrap();
        assert!(load(&root.0).is_err());
    }

    #[test]
    fn revision_never_wraps_or_loses_precision_in_javascript() {
        let root = Temp::new();
        let path = root.0.join(STATE);
        let mut state = Snapshot {
            revision: MAX_REVISION - 1,
            ..Default::default()
        };
        fs::write(path, state.encode()).unwrap();
        let saved = persist(&root.0, &state).unwrap();
        assert_eq!(saved.revision, MAX_REVISION);
        assert!(persist(&root.0, &saved).is_err());
        state.revision = u64::MAX;
        assert!(persist(&root.0, &state).is_err());
        assert_eq!(load(&root.0).unwrap(), saved);
    }

    #[test]
    fn symlinks_and_hard_links_are_refused_without_touching_targets() {
        let root = Temp::new();
        let outside = Temp::new();
        let target = outside.0.join("untouched");
        fs::write(&target, "protected").unwrap();
        #[cfg(unix)]
        {
            let alias = root.0.join("alias");
            symlink(&outside.0, &alias).unwrap();
            assert!(load(&alias).is_err());
        }
        for path in [root.0.join(STATE), root.0.join(PENDING)] {
            #[cfg(unix)]
            {
                symlink(&target, &path).unwrap();
                assert!(persist(&root.0, &Snapshot::default()).is_err());
                fs::remove_file(&path).unwrap();
            }
            fs::hard_link(&target, &path).unwrap();
            assert!(persist(&root.0, &Snapshot::default()).is_err());
            fs::remove_file(&path).unwrap();
        }
        assert_eq!(fs::read_to_string(target).unwrap(), "protected");
    }
}
