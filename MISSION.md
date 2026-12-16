# Mission 001 · A point of light in 2019

> **Deferred server case study.** This is a proposed evaluation task for the
> [A/B/C protocol](PROTOCOL.md). Local work is limited to harness engineering
> with synthetic fixtures. Prior exploratory artifacts are excluded. Keep this
> reference and the checks below outside participant workspaces.

**Question** — Can our pipeline recover the known trans-Neptunian object 2026 ED138 in TESS Sector 12 using a trajectory computed from an external orbit?

This is a directed precovery replication. The orbit and target are known. A later blind search needs separate thresholds, trial accounting and independent data. TESS TNO-2, the subject of [Koblischke’s account](https://www.anthropic.com/research/new-dwarf-planet-hidden-in-public-data), is a different object.

## Published reference

[Han et al., preprint v1, sections 2–3 and figure 1](https://arxiv.org/pdf/2610.40106v1) used TICA full-frame images, a 140 × 140 pixel region, Gaia DR3 and TGLC, a masked running median, forced PSF photometry and inverse-variance weighting. Values below are literature comparisons in units of control-track scatter. Our measurements are pending.

| Sector | Year | Published score | Intended use |
| --- | --- | ---: | --- |
| 12 | 2019 | 9.9 | Initial recovery |
| 39 | 2021 | 5.1 | Scattered-light stress test |
| 66 | 2023 | 14.6 | Second-sector check after protocol freeze |
| 93 | 2025 | 20.0 | Extension |
| 104 | 2026 | 20.7 | Extension |

These reference scores are public. Withholding pixels in Sector 66 checks generalization to another epoch. It does not make the analysis blind.

## Future server preparation and evaluation

1. **Freeze inputs.** Resolve the designation in [JPL Horizons](https://ssd-api.jpl.nasa.gov/doc/horizons.html). Record observer (TESS spacecraft), orbit solution, query, returned identity, time scale, frame, uncertainty and response digest. A modern orbit may include later observations. Record that dependence. Fail on geocentric fallback or ambiguous matches.
2. **Identify exposures.** Query [MAST](https://archive.stsci.edu/) for Sector 12 camera 1. Determine the CCD from coverage. Start with metadata and a small cutout. Record immutable product IDs, calibration, units, quality flags, FITS time reference and WCS. TESScut and TICA products can differ. Label approximations explicitly. Validate exposure midpoints and undo barycentric time corrections where needed before interpolating the spacecraft ephemeris.
3. **Measure.** Project the path to each detector frame, reject invalid pixels, subtract background, align and stack. Begin with a simple fixed CPU baseline. Check path overlays, aperture losses, nearby stars, masks and temporal residuals before trying a fitted PSF. Save per-frame weights, fluxes, coordinates and exclusion reasons.
4. **Challenge the result.** Apply identical processing to 84 offset tracks 8–48 pixels away, time reversal and shifts of ±4 days. Fetch enough surrounding data for all controls. Report the usable controls and every exclusion. Inject 20 artificial objects per sector before background subtraction and measure recovered flux. Test each half separately. A failed control stays in the report.
5. **Freeze and replicate.** Record code, dependencies, chosen plan and thresholds before processing Sector 66. Reuse the same method. Do not re-fit on that sector and call it a holdout. Log alternatives and parameter trials. If an orbit draws on the validation pixels, disclose the dependence and obtain a separate check.
6. **Compare.** Apply the [A/B/C protocol](PROTOCOL.md) on matched inputs.
   Use the fixed CPU method only as an independent engineering reference.
   Evaluate evidence with the same hidden scorer across all three arms.

## Proposed release gates

Before inspecting real outcomes, commit the analysis protocol and control exclusions. For this directed demo, start with track score ≥5, absolute wrong-time scores below 3, positive signal in both halves, median injected-flux recovery between 80% and 120%, and a centroid consistent with independently measured registration and orbit errors. Require an independent rerun from a clean checkout and a second-sector check. These are engineering gates, not a discovery significance. Failure or insufficient coverage is a valid result. Do not silently tune thresholds.

Publish the manifest, environment lock, replay command, per-exposure measurements, control distribution, residual images, aligned stack, negative controls and uncertainty discussion. Respect redistribution terms. Release only after another operator reproduces the evidence. Describe the result as an **independent recovery** and credit the original observers and precovery authors.

## After replication

The [blind TESS study](https://arxiv.org/abs/2611.18452) reported eleven objects and eight additional candidates in its first version. Verify updated designations, access to astrometry and orbit uncertainty before selecting any. Count all independent trials, use withheld observations and seek external review before novelty claims. A non-detection constrains a hypothesis only where the search had demonstrated sensitivity.
