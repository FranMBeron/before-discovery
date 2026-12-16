# A/B/C protocol · draft 1

**Question.** With the same model and resource ceilings, how much do domain
tools improve verified task completion, and what does the harness add on top?
The primary contrast is C versus B. B versus A estimates the effect of providing
tools. C versus A measures the combined change.

| Arm | GPT-6.3 Astra and ordinary coding environment | Supplied astronomy tools | Before Discovery runtime |
| --- | --- | --- | --- |
| A | Yes | No | No |
| B | Yes | Yes | No |
| C | Yes | Yes | Yes |

All arms can write their own analysis code and use the same base dependencies.
B and C receive identical tool versions, documentation and permissions. Only C
gets the externalized scientific memory, automated context and budget planning,
and resumable orchestration. Native model features stay identical. Fixed
algorithms are engineering checks outside this experiment.

## Development and freeze

Local development is offline. `python3 -m benchmark` emits an illustrative plan
with synthetic IDs and example caps. It never invokes an agent, tool or server.
There are no benchmark results. The earlier ED138 exploration is excluded.

Before any later campaign on the server, independently freeze and hash the brief,
raw data, task definitions, software images, tool registry, harness commit,
evaluator rules, labels, resource ceilings, repetition count and order seed.
Pin the resolved model revision of gpt-6.3-astra, provider, reasoning effort,
service tier, sampling options where supported and context window across arms.
Reject silent fallback or a version change. Record any unobservable settings.
Use the same server, device allocation, storage access and network rules.
Require enforceable limits and a verified clean workspace per run. A missing
freeze field or an unverified isolation boundary blocks launch.

## Assignment and independent evaluation

- Use matched blocks. Each task and replicate has one run per arm on identical
  immutable inputs. For the pilot, shuffle all six permutations of A/B/C per
  cycle using a recorded seed. Run serially, resetting state between trials.
  Six blocks give six attempts per arm and balance order. Estimate the sample
  size for later claims separately. Never stop because one arm looks better.
- Start a fresh model session per trial. Exclude developer history, prior
  solutions, logs, checkpoints, warm caches and evaluation labels. A resume
  belongs to its original trial, retains costs and never borrows another state.
- The evaluator receives the same output schema from all arms, with arm IDs
  hidden during scoring. Freeze correctness, evidence, negative controls and
  replay requirements per task before access. A model assertion alone cannot pass.
  For [Mission 001](MISSION.md), the target is known. Use separate unseen
  injections and empty fields for sensitivity and false-positive estimates.
- Use a common timeout and hard limits on tokens, CPU, GPU, memory and data.
  Charge setup, planning, retries, tool use, failed work and orchestration to
  the relevant arm. Record shared preparation separately. Record any intervention
  and treat assistance after start as a violation of autonomous completion.
- Retain timeouts, crashes, rejected outputs, abstentions and budget exhaustion
  in the assigned denominator. Log infrastructure incidents separately and
  preregister any rerun rules. Do not replace an unfavorable attempt.

## Outcomes and reporting

Primary outcome is independently verified autonomous completion within every
limit, per assigned trial. Report paired differences by task and replicate,
uncertainty and raw denominators. A pilot on one known object cannot establish
general performance. Report the time to the first independently valid result
from trial start. Retain unsuccessful attempts as censored at their last
observation with a failure reason. Show both success rate and resource use.

Capture wall time, input/output/cached and reasoning tokens where available,
CPU and GPU seconds, peak memory, bytes read and transferred, attempts, retries,
interventions, validated detections, false positives, task-specific error,
independent replay success and failure reason. Unknown measurements are null.
An unverifiable primary constraint cannot count as a verified success. Report
cost per assigned trial and total cost per verified success, undefined if none
succeed. Publish no result until the evaluation is reproduced and reviewed.
