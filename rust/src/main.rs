//! Headless CLI for one generated, local-only experiment.
use discovery::{execute, prepare, transport, Controls, Mode};
use std::path::Path;
use std::sync::atomic::AtomicBool;

const USAGE: &str = "bd-rust prepare ROOT --seed N [--strategy survey|partition] [--faulted]\n\
    bd-rust run|resume|verify ROOT --pin HEX [--deny-dispatch] [--trace]";
const STOPS: [&str; 5] = [
    "prepared:0:retry", "recorded:1:coding", "settled:2:tool",
    "claimed:10:provider", "returned:11:coding",
];

fn cli(args: &[String]) -> Result<(), String> {
    if let [command, options] = args {
        if command == "_fixture" { return transport::fixture_main(options); }
    }
    let [cmd, path, options @ ..] = args else { return Err(USAGE.into()); };
    let root = Path::new(path);
    let mut iter = options.iter().map(String::as_str);
    if cmd == "prepare" {
        let (mut seed, mut strategy, mut faulted) = (None, None, false);
        while let Some(flag) = iter.next() {
            match flag {
                "--seed" if seed.is_none() => {
                    seed = Some(iter.next().ok_or(USAGE)?.parse::<u32>().map_err(|_| "invalid seed")?);
                }
                "--strategy" if strategy.is_none() => strategy = Some(iter.next().ok_or(USAGE)?),
                "--faulted" if !faulted => faulted = true,
                _ => return Err(USAGE.into()),
            }
        }
        println!("{}", prepare(root, seed.ok_or(USAGE)?, faulted, strategy.unwrap_or("survey"))?);
        return Ok(());
    }
    let mode = match cmd.as_str() {
        "run" => Mode::Run,
        "resume" => Mode::Resume,
        "verify" => Mode::Verify,
        _ => return Err(USAGE.into()),
    };
    let (mut pin, mut stop, mut deny, mut trace) = (None, None, false, false);
    while let Some(flag) = iter.next() {
        match flag {
            "--pin" if pin.is_none() => pin = Some(iter.next().ok_or(USAGE)?),
            "--deny-dispatch" if !deny => deny = true,
            "--trace" if !trace && mode == Mode::Verify => trace = true,
            "--stop" if stop.is_none() && mode != Mode::Verify => {
                let value = iter.next().ok_or(USAGE)?;
                if !STOPS.contains(&value) { return Err("unknown interruption point".into()); }
                stop = Some(value);
            }
            _ => return Err(USAGE.into()),
        }
    }
    let checkpoint = |stage: &str, index: usize, kind: &str| {
        if stop.is_some_and(|s| s == format!("{stage}:{index}:{kind}")) {
            std::process::exit(77);
        }
    };
    let cancel = AtomicBool::new(false);
    let mut controls = Controls::new(&cancel);
    controls.checkpoint = &checkpoint;
    controls.trace = trace;
    controls.deny_dispatch = deny || mode == Mode::Verify;
    println!("{}", execute(root, pin.ok_or(USAGE)?, mode, &controls)?);
    Ok(())
}

fn main() {
    if let Err(error) = cli(&std::env::args().skip(1).collect::<Vec<_>>()) {
        eprintln!("{error}");
        std::process::exit(2);
    }
}
