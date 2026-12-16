//! Bounded exchange for the two fixed offline subprocesses.
use std::io::{self, Read, Write};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread;
use std::time::{Duration, Instant};

pub(crate) fn check_active(cancel: &AtomicBool, deadline: Instant) -> Result<(), String> {
    if cancel.load(Ordering::Acquire) {
        Err("fixture cancelled".into())
    } else if Instant::now() >= deadline {
        Err("fixture timeout".into())
    } else {
        Ok(())
    }
}

pub(crate) fn io_error(e: io::Error) -> String {
    format!("fixture I/O: {e}")
}

/// Wait independently of pipe backpressure. The disposable executable has
/// no subprocess facility in its fixture handler. Kill and reap on all exits.
struct Running(Child);

impl Drop for Running {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

pub(crate) fn exchange(
    command: &mut Command, prompt: &[u8], cancel: &AtomicBool, deadline: Instant, limit: usize,
) -> Result<Vec<u8>, String> {
    check_active(cancel, deadline)?;
    let overflow = AtomicBool::new(false);
    thread::scope(|scope| {
        // Create the guard inside the scope. If spawning either I/O thread
        // fails, the child must be reaped before joining the other thread.
        let mut child = Running(command.stdin(Stdio::piped()).stdout(Stdio::piped())
            .stderr(Stdio::null()).spawn().map_err(io_error)?);
        let mut input = child.0.stdin.take().ok_or("missing fixture input pipe")?;
        let output = child.0.stdout.take().ok_or("missing fixture output pipe")?;
        let writer = thread::Builder::new().spawn_scoped(scope, move || input.write_all(prompt))
            .map_err(io_error)?;
        let reader = thread::Builder::new().spawn_scoped(scope, || {
            let mut bytes = Vec::new();
            output.take((limit + 1) as u64).read_to_end(&mut bytes)?;
            if bytes.len() > limit {
                overflow.store(true, Ordering::Release);
            }
            Ok::<_, io::Error>(bytes)
        }).map_err(io_error)?;
        let status = loop {
            if let Err(error) = check_active(cancel, deadline) {
                break Err(error);
            }
            if overflow.load(Ordering::Acquire) {
                break Err("fixture output overflow".into());
            }
            match child.0.try_wait() {
                Ok(Some(code)) if code.success() => break Ok(()),
                Ok(Some(_)) => break Err("fixture process failed".into()),
                Err(error) => break Err(io_error(error)),
                Ok(None) => thread::sleep(Duration::from_millis(1)),
            }
        };
        drop(child);
        let written = writer.join();
        let read = reader.join();
        status?;
        check_active(cancel, deadline)?;
        written.map_err(|_| "fixture writer failed")?.map_err(io_error)?;
        let bytes = read.map_err(|_| "fixture reader failed")?.map_err(io_error)?;
        if bytes.len() > limit {
            return Err("fixture output overflow".into());
        }
        Ok(bytes)
    })
}
