# Paired analysis for the generated offline pilot

The controller freezes `preregistration.freeze(assignments, limits)` in its
pinned manifest before any grant. The source digest also fixes the analysis
implementation. After blind scoring, `preregistration.report(plan, rows)`
joins verdicts to the original sessions and recomputes the statistics on
replay. Keep the manifest pin outside the campaign. A digest of a plan
supplied alongside its own results cannot independently authenticate that plan.

## Design and decision

- Each block assigns A, B and C the same immutable input. Each fixed cycle
  has all six orders once. Include every block. There is no early stopping,
  optional extension, outcome-based exclusion or post hoc subgroup selection.
- The endpoint is independently verified, unassisted completion with valid
  replay and a measured event time, within all seven common ceilings.
  The independent evaluator and controller own domain checks and any
  required work-product tests. The analysis additionally checks verdict,
  replay, interventions, pending status, timing and counters. Require an
  explicit zero for interventions. A missing or null count leaves autonomous
  completion unverified and contributes a failure.
- Subtract paired binary endpoints in block order. Report all differences,
  wins, losses, ties, their mean and a two-sided 95% interval. C minus B
  is primary. B minus A and C minus A are descriptive secondary comparisons
  with marginal intervals and no claim of simultaneous coverage.
- The illustrative primary criterion requires the lower endpoint to exceed
  **five percentage points**. This planning margin is an engineering choice.
  The pilot always remains descriptive, even if a larger artificial example
  crosses the threshold. A real question, margin, sample size, independent
  sampling units and assumptions need separate scientific review and freeze.

For each distinct input hash, let `w` be its fraction of all paired blocks.
The contribution to the overall mean lies in `[-w, w]`, even when repeated
measurements on the same input are dependent. For independent input groups,
the two-sided Hoeffding tail bound at radius `r` is
`2 exp(-r² / (2 sum(w²)))`. Set this to 0.05, take the positive root and
clip the interval around the observed mean to `[-1, 1]`. Distinct hashes
alone cannot establish independence. Shared sources or correlated blocks
would require a justified grouping before inference. At six distinct inputs
the radius exceeds one, so even six favorable discordant pairs fail the
criterion. Perfect ties also retain uncertainty.

## Failures, time and expenditure

- Count missing rows, missing results or replay, unverified limits,
  interventions, adverse exits, abstentions and timeouts as failures.
  Retain each assigned session in the denominator. An unscored pair in
  `missing_pairs` has at least one absent verdict. Missing counters have
  separate counts. A null counter is unknown. A measured zero is valid.
- Reruns are forbidden. A technical incident stays with its original trial.
  A resumed session retains the same ID, prior receipts and cumulative
  expenditure. The controller handles any authorized within-trial retry.
  The analysis rejects repeated or unassigned rows, explicit reruns,
  changed assignment indices, arm or block identities, mismatched or zero
  input digests, inconsistent pending flags and unequal limits.
- Report wall seconds from trial start to the first independently valid
  delivery. An unsuccessful trial is right-censored at its last observed
  wall time. Keep unknown observation times null. No extrapolation or
  assumption of noninformative censoring is used.
- Include failed work, retries and pending subtotals in observed cost.
  A pending receipt or missing cost makes the arm total and both cost
  ratios unknown. Otherwise divide total cost by assigned trials and by
  verified successes separately. Zero successes leaves the latter undefined.
  Shared preparation and independent scoring remain separate. All units,
  prices, verdicts and inputs here are invented.

## Planning simulation

For each independent paired block draw a C-only win, B-only win or tie
with probabilities `win`, `loss` and `1 - win - loss`. These are assumed
probabilities of final endpoints after failures. Apply the same primary
criterion to each complete simulated study. The local seeded generator
never reads pilot outcomes. For the Monte Carlo proportion over `R` studies
the reported 95% numerical interval uses the bounded Bernoulli radius
`sqrt(log(40)/(2R))`, clipped to [0, 1]. This describes simulation error
conditional on the assumptions.

| Seed | Pairs | C only | B only | Studies | Criterion met |
| --- | ---: | ---: | ---: | ---: | ---: |
| 101 | 6 | 0.30 | 0.05 | 1000 | 0 |
| 202 | 300 | 0.30 | 0.05 | 1000 | 896 |
| 202 | 300 | 0.15 | 0.15 | 1000 | 0 |

Reproduce these software checks with `python3 -B -m unittest -v test_preregistration`.
The example sizes and probabilities supply test cases only. They do not
estimate model performance, justify a live study or authorize one.
