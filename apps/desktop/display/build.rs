use std::{env, fs, path::PathBuf};

fn main() {
    let root = PathBuf::from(env::var_os("CARGO_MANIFEST_DIR").unwrap()).join("../../../rust/src");
    let out = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    // Preserve Rust's module layout in Cargo's generated directory. The
    // canonical files and their test suites stay in the root workspace.
    for name in [
        "json.rs", "json/hash.rs", "budget.rs", "memory.rs",
        "policy.rs", "policy/fixture.rs", "policy/project.rs",
    ] {
        let source = root.join(name);
        println!("cargo:rerun-if-changed={}", source.display());
        let target = out.join(name);
        fs::create_dir_all(target.parent().unwrap()).unwrap();
        fs::copy(source, target).unwrap();
    }
    fs::write(out.join("modules.rs"),
        "pub mod json; #[allow(dead_code)] pub mod budget; pub mod memory; pub mod policy;").unwrap();
}
