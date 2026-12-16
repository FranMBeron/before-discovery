//! Controller-owned materialization of a private project. Only fixed file
//! names occur here. A staging directory is never promoted on recovery.
use crate::json::{arr, digest, Value as V};
use std::collections::BTreeSet;
use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{Read, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

type Result<T> = std::result::Result<T, String>;
const AREAS: [&str; 3] = ["home", "cache", "scratch"];
const FILES: [&str; 2] = ["calibration.json", "selection.json"];

fn io(e: std::io::Error) -> String { e.to_string() }

pub(crate) fn create(dir: &Path) -> Result<()> {
    DirBuilder::new().mode(0o700).create(dir).map_err(io)
}

fn flush(dir: &Path) -> Result<()> {
    File::open(dir).and_then(|f| f.sync_all()).map_err(io)
}

fn owned(meta: &fs::Metadata, mode: u32) -> bool {
    extern "C" { fn getuid() -> u32; }
    // SAFETY: POSIX getuid has no arguments or failure state.
    let uid = unsafe { getuid() };
    meta.uid() == uid && meta.mode() & 0o7777 == mode
}

fn names(dir: &Path) -> Result<BTreeSet<String>> {
    let meta = fs::symlink_metadata(dir).map_err(io)?;
    if !meta.is_dir() || !owned(&meta, 0o700) {
        return Err("invalid private directory".into());
    }
    fs::read_dir(dir).map_err(io)?.map(|entry| {
        entry.map_err(io)?.file_name().into_string().map_err(|_| "invalid path".into())
    }).collect()
}

fn write(path: &Path, data: &[u8]) -> Result<()> {
    let mut file = OpenOptions::new().create_new(true).write(true).mode(0o400)
        .open(path).map_err(io)?;
    file.write_all(data).and_then(|()| file.sync_all()).map_err(io)
}

fn check(path: &Path, data: &[u8], partial: bool) -> Result<()> {
    let m = fs::symlink_metadata(path).map_err(io)?;
    if !m.is_file() || m.nlink() != 1 || !owned(&m, 0o400) {
        return Err("invalid private file".into());
    }
    let mut found = Vec::new();
    File::open(path).map_err(io)?.take(data.len() as u64 + 1)
        .read_to_end(&mut found).map_err(io)?;
    if found != data && !(partial && data.starts_with(&found)) {
        return Err("private bytes changed".into());
    }
    Ok(())
}

fn identity(path: &Path) -> Result<V> {
    let info = fs::symlink_metadata(path).map_err(io)?;
    Ok(format!("{}/{}", info.dev(), info.ino()).into())
}

pub(crate) fn check_parent(dir: &Path, allowed: &BTreeSet<String>) -> Result<()> {
    for name in names(dir)? {
        if !allowed.contains(&name) || !fs::symlink_metadata(dir.join(name)).map_err(io)?.is_dir() {
            return Err("unexpected private allocation".into());
        }
    }
    Ok(())
}

pub(crate) struct Project<'a> {
    root: PathBuf,
    session: &'a str,
    raw: &'a [u8],
}

impl<'a> Project<'a> {
    pub fn new(parent: &Path, session: &'a str, raw: &'a [u8]) -> Self {
        Self { root: parent.join(session), session, raw }
    }

    pub fn exists(&self) -> Result<bool> {
        self.root.try_exists().map_err(io)
    }

    fn allocation(&self, root: &Path) -> Result<String> {
        let mut parts = vec![self.session.into(), identity(root)?, identity(&root.join("raw.fits"))?];
        let parent = self.root.parent().ok_or("missing private parent")?.canonicalize().map_err(io)?;
        parts.push(parent.to_str().ok_or("invalid private path")?.into());
        for area in AREAS { parts.push(identity(&root.join(area))?); }
        Ok(digest(&arr(parts)))
    }

    fn staging(&self) -> PathBuf {
        self.root.with_file_name(format!(".{}.staging", self.session))
    }

    /// A lost setup claim can leave any prefix of prepare(), including
    /// a partially written final file. Inspect it without ever promoting it.
    pub(crate) fn verify_staging(&self) -> Result<()> {
        let dir = self.staging();
        match fs::symlink_metadata(&dir) {
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(()),
            Err(e) => return Err(io(e)),
            Ok(_) => {}
        }
        let mut entries = names(&dir)?;
        for area in AREAS {
            if entries.is_empty() { return Ok(()); }
            if !entries.remove(area) || !names(&dir.join(area))?.is_empty() {
                return Err("invalid staged private workspace".into());
            }
        }
        if entries.is_empty() { return Ok(()); }
        if !entries.remove("raw.fits") { return Err("missing staged input".into()); }
        check(&dir.join("raw.fits"), self.raw, entries.is_empty())?;
        if entries.is_empty() { return Ok(()); }
        if !entries.remove("allocation") || !entries.is_empty() {
            return Err("unexpected staged files".into());
        }
        check(&dir.join("allocation"), self.allocation(&dir)?.as_bytes(), true)
    }

    pub fn prepare(&self) -> Result<()> {
        if self.exists()? { return Err("preexisting private allocation".into()); }
        let dir = self.staging();
        create(&dir)?;
        for area in AREAS { create(&dir.join(area))?; }
        write(&dir.join("raw.fits"), self.raw)?;
        write(&dir.join("allocation"), self.allocation(&dir)?.as_bytes())?;
        flush(&dir)?;
        fs::rename(dir, &self.root).map_err(io)?;
        flush(self.root.parent().ok_or("missing parent")?)
    }

    fn stamp(&self, dir: &Path, receipt: &V) -> Result<String> {
        Ok(digest(&arr([
            self.allocation(&self.root)?.into(), receipt["digest"].clone(), identity(dir)?,
            identity(&dir.join(FILES[0]))?, identity(&dir.join(FILES[1]))?,
        ])))
    }

    pub fn publish(&self, receipt: &V) -> Result<()> {
        let stage = self.root.join("staging");
        create(&stage)?;
        for name in FILES {
            write(&stage.join(name), format!("{}\n", receipt["files"][name]).as_bytes())?;
        }
        write(&stage.join("stamp"), self.stamp(&stage, receipt)?.as_bytes())?;
        flush(&stage)?;
        fs::rename(stage, self.root.join(revision(receipt)?)).map_err(io)?;
        flush(&self.root)
    }

    fn inspect(&self, name: &str, receipt: &V) -> Result<()> {
        let path = self.root.join(name);
        let mut contents = names(&path)?;
        let partial = name == "staging";
        for key in [FILES[0], FILES[1], "stamp"] {
            if partial && contents.is_empty() { return Ok(()); }
            if !contents.remove(key) { return Err("incomplete project revision".into()); }
            let expected = if key == "stamp" { self.stamp(&path, receipt)? }
                else { format!("{}\n", receipt["files"][key]) };
            check(&path.join(key), expected.as_bytes(), partial && contents.is_empty())?;
        }
        if !contents.is_empty() { return Err("extra project files".into()); }
        Ok(())
    }

    pub fn verify(&self, history: &[V], pending: Option<&V>) -> Result<()> {
        let mut entries = names(&self.root)?;
        for area in AREAS {
            if !entries.remove(area) || !names(&self.root.join(area))?.is_empty() {
                return Err("contaminated private workspace".into());
            }
        }
        entries.remove("raw.fits");
        entries.remove("allocation");
        check(&self.root.join("raw.fits"), self.raw, false)?;
        check(&self.root.join("allocation"), self.allocation(&self.root)?.as_bytes(), false)?;
        for event in history.iter().filter(|e| is_write(e)) {
            let snapshot = &event["result"];
            let name = revision(snapshot)?;
            if !entries.remove(&name) { return Err("missing private revision".into()); }
            self.inspect(&name, snapshot)?;
        }
        if let Some(receipt) = pending {
            let name = revision(receipt)?;
            if entries.remove(&name) { self.inspect(&name, receipt)?; }
            else if entries.remove("staging") { self.inspect("staging", receipt)?; }
        }
        if entries.is_empty() { Ok(()) } else { Err("unrecognized private state".into()) }
    }
}

fn revision(receipt: &V) -> Result<String> {
    Ok(format!("v{}", receipt["revision"].as_u64().ok_or("missing revision")?))
}

pub(crate) fn is_write(action: &V) -> bool {
    matches!(action["op"].as_str(), Some("edit" | "restore"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn interrupted_setup_accepts_only_ordered_prefixes_without_promotion() {
        let base = std::env::temp_dir().join(format!("bd-stage-{}", std::process::id()));
        create(&base).unwrap();
        let project = Project::new(&base, "trial", b"synthetic input");
        let stage = project.staging();
        project.verify_staging().unwrap();
        std::os::unix::fs::symlink("absent", &stage).unwrap();
        assert!(project.verify_staging().is_err());
        fs::remove_file(&stage).unwrap();
        create(&stage).unwrap();
        project.verify_staging().unwrap();
        create(&stage.join("cache")).unwrap();
        assert!(project.verify_staging().is_err());
        fs::remove_dir(stage.join("cache")).unwrap();
        for area in AREAS {
            create(&stage.join(area)).unwrap();
            project.verify_staging().unwrap();
        }
        write(&stage.join("home/foreign"), b"foreign").unwrap();
        assert!(project.verify_staging().is_err());
        fs::remove_file(stage.join("home/foreign")).unwrap();
        let raw = stage.join("raw.fits");
        let stamp = stage.join("allocation");
        write(&raw, b"unrelated").unwrap();
        assert!(project.verify_staging().is_err());
        fs::remove_file(&raw).unwrap();
        write(&raw, b"synthetic").unwrap();
        project.verify_staging().unwrap();
        write(&stamp, b"").unwrap();
        assert!(project.verify_staging().is_err());
        fs::remove_file(&stamp).unwrap();
        fs::remove_file(&raw).unwrap();
        write(&raw, project.raw).unwrap();
        fs::hard_link(&raw, base.join("alias")).unwrap();
        assert!(project.verify_staging().is_err());
        fs::remove_file(base.join("alias")).unwrap();
        write(&stamp, b"foreign").unwrap();
        assert!(project.verify_staging().is_err());
        fs::remove_file(&stamp).unwrap();
        let pin = project.allocation(&stage).unwrap();
        for size in [0, 10, pin.len()] {
            write(&stamp, &pin.as_bytes()[..size]).unwrap();
            project.verify_staging().unwrap();
            assert!(!project.exists().unwrap());
            fs::remove_file(&stamp).unwrap();
        }
        fs::remove_dir_all(base).unwrap();
    }
}
