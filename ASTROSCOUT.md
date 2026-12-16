# What we learned from AstroScout

Source review, 2026-12-15 · [Haohan Sun, AstroScout, v1.0.0 source snapshot](https://github.com/haohan-sun/AstroScout/tree/d4dd50ccedf9b0e3c1ecd236620a892153b1f160). This is a static review of selected code, tests and documentation. The numbers are the authors’ reports. We have not run their suite or replicated their surveys.

## How the systems overlap

Both projects want to decide what to investigate next, spend finite resources, preserve evidence across interruptions and let another person reproduce a result. AstroScout already implements all four ideas in specific workflows. Persistence, image stacking and a list of catalog integrations would be weak reasons to build a second system.

| Area | AstroScout implementation | Implication for Before Discovery |
| --- | --- | --- |
| Image review | [agent.py](https://github.com/haohan-sun/AstroScout/blob/d4dd50ccedf9b0e3c1ecd236620a892153b1f160/astroscout/agent.py#L125-L167) filters actions by cost and can use a custom planner, fixed order, random or adaptive utility per cost. | Compare with credible adaptive and fixed baselines. |
| Optional model | [review_agent.py](https://github.com/haohan-sun/AstroScout/blob/d4dd50ccedf9b0e3c1ecd236620a892153b1f160/astroscout/review_agent.py#L95-L126) accepts an OpenAI-compatible endpoint. Its JSON list reorders pending checks. Sync runs first. Invented tasks are dropped, missing tasks retained. [Regression test](https://github.com/haohan-sun/AstroScout/blob/d4dd50ccedf9b0e3c1ecd236620a892153b1f160/tests/test_review_agent.py#L63-L64). | Let a model propose an explicitly versioned change in measurement method, with a falsifiable prediction. Keep execution bounded and results independently computed. |
| Evidence | [evidence_graph.py](https://github.com/haohan-sun/AstroScout/blob/d4dd50ccedf9b0e3c1ecd236620a892153b1f160/astroscout/evidence_graph.py#L48-L92) deduplicates physical exposures across products, verifies versions and expires stale evidence. [Assessment](https://github.com/haohan-sun/AstroScout/blob/d4dd50ccedf9b0e3c1ecd236620a892153b1f160/astroscout/scientific_assessment.py) separates source reality from classification. | Attach observations to the original exposure, track orbit-solution lineage and quarantine observations used to fit the orbit. |
| Persistence | [Unified runtime](https://github.com/haohan-sun/AstroScout/blob/d4dd50ccedf9b0e3c1ecd236620a892153b1f160/docs/unified_runtime.md) reserves logical costs in SQLite, rejects stale receipts and schedules candidates fairly. Its opt-in shadow dispatcher covers Rubin and ZTF. [Restart tests](https://github.com/haohan-sun/AstroScout/blob/d4dd50ccedf9b0e3c1ecd236620a892153b1f160/tests/test_unified_runtime.py). | Preserve reservations and idempotency across worker failure. Meter actual model usage, bytes and compute alongside logical work. |
| Moving objects | [Stacking](https://github.com/haohan-sun/AstroScout/blob/d4dd50ccedf9b0e3c1ecd236620a892153b1f160/astroscout/sungrazer_stack.py) and [geometry](https://github.com/haohan-sun/AstroScout/blob/d4dd50ccedf9b0e3c1ecd236620a892153b1f160/docs/sungrazer_advanced.md) cover short SOHO/NOAA sequences, bounded velocity and acceleration grids, observer geometry and JPL checks. | TESS requires spacecraft-specific paths, scattered-light treatment, multi-year arcs and quantified position uncertainty. A short parabolic track alone cannot establish an orbit. |
| Reporting | [Outbox](https://github.com/haohan-sun/AstroScout/blob/d4dd50ccedf9b0e3c1ecd236620a892153b1f160/astroscout/tns_outbox.py) separates queue, authorization and submission. [Study protocol](https://github.com/haohan-sun/AstroScout/blob/d4dd50ccedf9b0e3c1ecd236620a892153b1f160/docs/prospective_evaluation.md) distinguishes unknown labels from negatives. | Keep publications human-reviewed. A moving-object astrometry package for MPC review has different requirements from a transient report to TNS. |

The repository reports four Rubin transient registrations on December 2, including [AT 2026alpx](https://www.wis-tns.org/object/2026alpx). A registration records a report. It does not establish spectroscopic classification or show that an LLM found the source.

## Results worth reading closely

- The [runtime replay](https://github.com/haohan-sun/AstroScout/blob/d4dd50ccedf9b0e3c1ecd236620a892153b1f160/docs/unified_runtime.md) reports 75 vs 35 completed target-cycle outcomes over 144 simulated cycles. The same target can appear many times. These are scheduling results.
- In the [motion tests](https://github.com/haohan-sun/AstroScout/blob/d4dd50ccedf9b0e3c1ecd236620a892153b1f160/README.md), quadratic stacking recovered 11/12 injections versus 10/12 with a linear model and 5/12 with peak linkage. The sample is small. The historical Meyer test recovered six recorded positions after widening coverage. Neither experiment measures completeness for TESS.
- The [decision-value study](https://github.com/haohan-sun/AstroScout/blob/d4dd50ccedf9b0e3c1ecd236620a892153b1f160/docs/scientific_decision_value.md) tests a finite-hypothesis planner. At one cost setting it used 1.625 instead of 2 logical units on average, but coverage fell from 62.5% to 57.3%. These units are assumed task costs. Cheaper decisions can mean more abstentions. Report both.

## Implications for evaluation

The [A/B/C protocol](PROTOCOL.md) holds GPT-6.3 Astra constant and measures the
incremental benefits of astronomy tools and harness orchestration. Use paired
hidden injections and empty controls, with an independent evaluator. Fixed
and deterministic adaptive algorithms can check individual components outside
the primary comparison. Report unsuccessful runs, overhead and uncertainty
alongside any improvement in recovery.
