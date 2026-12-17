fn main() {
    let manifest = tauri_build::AppManifest::new()
        .commands(&["load_workspace", "save_workspace", "export_review", "lookup_papers"]);
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(manifest)).unwrap();
}
