# Before Discovery · Engineering handoff

Read README.md, MISSION.md and ASTROSCOUT.md first. Work toward an independently reproducible directed recovery of 2026 ED138 in TESS Sector 12. Keep public docs and code in English. Run python3 -m unittest -v at baseline and after changes. Preserve offline demo and replay.

## First development session

1. Inspect the checkout. Record the baseline and a small ordered checklist. Create a feature branch. Implement working increments and tests, then continue until the first real-data milestone is reached or blocked. Keep local commits small. Never force-push.
2. Introduce a versioned observation manifest and run ledger. Include target designation, orbit solution and observation cutoff, observer, frame, time scale, exposure IDs, data product, checksums, WCS, masks, configuration, engine revision, trials and measured costs. Use atomic writes, invalidate dependent results on input changes and test interruption/resume.
3. Build read-only JPL Horizons and MAST adapters for Mission 001. Test response parsing on small offline fixtures and fail on ambiguous identity, observer, epoch or calibration. Pin scientific dependencies in a project-local environment. Keep network tests opt-in. Perform a bounded public metadata query and obtain the smallest useful real cutout when accessible. Record source URLs, checksums and failures under runs/. Respect service limits. Avoid bulk downloads.
4. Project ephemerides into detector coordinates with explicit time conversion. Test a synthetic WCS and independent coordinate check. Produce a real path overlay if the metadata and image are valid. Then implement a fixed CPU baseline with controls before comparing planners. Never turn a synthetic fixture or copied paper value into an observed result.
5. Document reproducible commands, test counts, local artifacts, open problems and the next experiment in a short checkpoint. If archive access fails, continue with offline fixtures, validation and replay. Do not substitute unverified data. Add offline CI after the workflow runs locally.

## Boundaries

- Python scientific workers first. Keep a narrow serialized interface for a possible Rust CLI and scheduler after measurement. Prefer minimal dependencies and a single-machine design.
- OpenAI is the only enabled model provider. Keep the Planner protocol replaceable for future Claude and other providers. Separate model proposals from validation, evidence and resource accounting. Never run arbitrary model text as a command. Do not use nested paid model calls for tests.
- Local project storage only. Keep credentials, FITS files, caches, personal paths and unpublished results out of Git. Do not rent compute, spend API funds, send reports, publish releases or submit candidates automatically. No machine-wide configuration changes.
- An agent session may end at any time. Resume from persisted evidence and verify hashes before reuse. Keep the protocol reproducible without model access.
