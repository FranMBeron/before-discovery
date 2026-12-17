# All targets use the project caches. See DEVELOPMENT.md for initial acquisition.
export PATH := $(HOME)/.rustup/toolchains/stable-aarch64-apple-darwin/bin:$(PATH)
export CARGO_HOME := $(CURDIR)/.cargo-home
export CARGO_NET_OFFLINE := true
export npm_config_cache := $(CURDIR)/.npm-cache
export npm_config_offline := true
export npm_config_update_notifier := false
export npm_config_audit := false
export npm_config_fund := false
APP := target/release/bundle/macos/Before Discovery.app
TAURI := node_modules/.bin/tauri

.PHONY: app frontend browser native verify run
app: frontend
	DYLD_FALLBACK_LIBRARY_PATH="$(HOME)/.rustup/toolchains/stable-aarch64-apple-darwin/lib" cargo build --release --locked --offline
	$(TAURI) bundle --ci --bundles app --no-sign --no-binary-patching
	codesign --force --sign - --timestamp=none "$(APP)"
	codesign --verify --strict "$(APP)"

frontend:
	npm run build

browser:
	node_modules/.bin/vite build --mode browser --outDir .smoke/browser
	npm run smoke

native: frontend
	cargo test --locked --offline
	cargo build --locked --offline --features smoke
	python3 -ISB -c 'import subprocess; subprocess.run(["target/debug/before-discovery"], check=True, timeout=45)'
	cargo build --locked --offline

verify: native browser
	npm test

run: frontend
	cargo run --locked --offline
