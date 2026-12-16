# Linux isolation rehearsal and recovery

This checkout only renders JSON and checks invented evidence. It has no image
builder, registry lookup, container command, production endpoint, credential
handler, live collector or launch transition. Every successful rehearsal
returns `live_ready=false`. A mismatch raises an error before fixture work.
Never use the printed configuration, timestamps or hashes for authorization.

## Reproduce locally

```sh
python3 -B -m deployment
python3 -B -m unittest -v test_deployment
```

The first command prints a complete invented policy and a blocked preflight
summary. The controller integration calls `deployment.exercise(manifest)` on
the frozen inputs before appending that summary. The pure Python API separates
four responsibilities.

1. `render(manifest)` validates the dated provider settings, seven limits,
   session separation, common per-block inputs, hidden key commitments,
   tool allocation and all six orders. It returns 18 participant container
   definitions and one isolated evaluator definition. This aggregate policy
   belongs to the controller. Never pass it to a participant or scorer.
2. `fixture(config)` models the Linux collector and external custodian. It
   returns an ordered record set and its independent expected digest. The
   digest covers the configuration, each observed boundary and the complete
   supervision history. The checks compare inert cgroup v2 file text,
   immutable mount content and write denials, IPv4/IPv6 probe results and
   final empty-group state against the policy. Fixture generation shares
   the local interpreter.
3. `preflight(manifest, config, records, expected_sha256=pin, now=clock)`
   validates the complete set against the expected commitment and trusted
   current time. It checks group closure and non-overlap in order. The
   timestamps in the exercise are invented. A future collector must recheck
   freshness immediately before each allocation, with an independent clock.
4. `supervise(samples, limits)` reduces cumulative counters to an inert
   decision. It cannot signal a process. Numeric thresholds use elapsed
   nanoseconds, cumulative CPU/GPU microseconds, peak bytes, logical bytes,
   integer fixture price units and tokens. OOM events, excessive process
   count, unknown usage, timeout, stale sampling and cancellation require
   group termination. Acknowledged empty groups remain quarantined after an
   incident. Missing or malformed telemetry invalidates the record.

## What the container definitions mean

The definitions are normalized policy data, with no runnable argument vector.
Each specifies a read-only root, non-root process, namespace and identity
requirements, no privileges, no device grant, no network, private empty tmpfs
mounts for work, home, scratch and cache, plus a closed immutable mount list.
There is no host checkout, controller state, inherited socket or warm cache.
The common participant image inventory pins Python and the versions in
`requirements-science.txt`. The only content additions are the same tools
mount for B/C and the private runtime mount for C. An evaluator image receives
only an immutable blind inbox and the key bundle. No arm or session identifier
belongs in a blind submission. The denied labels probe concerns the source
store, including for the evaluator, which receives only its prepared bundle.

The image pins identify synthetic inventories. The filter and network policy
are requirements for the mock collector. They provide no tested syscall or
packet enforcement. The local journal and its copies share one OS user.
Recomputing a digest after changing records cannot establish provenance.

## Independent server prerequisites, outside this checkout

- Independently freeze and review actual Linux images, host architecture,
  signed wheel hashes and build provenance, tool and harness inventories,
  syscall allowlist, mount and network policy, model identity and effective
  settings, all inputs, evaluator rules, controls, blind mapping and tariff.
  Local dependency pins need fresh compatibility and support review.
- Require separate privileges for the supervisor, collector, broker, scorer
  and append-only custodian. Retain the campaign commitment, monotonic journal
  heads, operation receipts, leases and observation records outside all
  writable execution trees. Require authenticated freshness and a trusted clock.
- Independently verify effective namespace IDs, private mounts and ownership,
  immutable sources by content, blocked egress and absent host state. Prove
  cgroup v2 CPU rate, memory, swap, PIDs, group kill, zero GPU access and
  total CPU, elapsed time, tokens, price and byte caps. Sampling can miss
  overruns. A separate broker must deny unaffordable operations before dispatch.
- Require negative probes, process-tree cleanup and quota tests on the actual
  platform. Keep preparation, observer collection and scoring separate from
  participant charges. Require separate written authorization for any real work.

## Failure and restart procedure

1. Freeze new grants on drift, lost supervision, invalid evidence, exhausted
   limits, cancellation or unknown usage. Retain the original assignment,
   outstanding reservation and all observations. Never credit an incomplete
   record as a verified result.
2. The independent supervisor must stop the whole affected cgroup, verify
   zero remaining processes and retain the acknowledgement. If teardown or
   isolation is uncertain, quarantine the allocation and prevent reuse.
3. Check the current controller journal and both local copies against the
   latest externally protected head and manifest. Reject rollback, changed
   bindings or unverified gaps. A lost grant with no receipt stays pending.
   Reconcile only authenticated receipts tied to the original action. Never
   repeat a claimed operation or restore its budget on the basis of silence.
4. Recover only validated state belonging to the same trial. Re-verify
   private allocation, cumulative usage and external custody. Keep a sealed
   outcome immutable. Replay supplies no provider or participant execution.
   Record interventions, preserve failed attempts and follow the frozen
   rerun policy. No recovery step here authorizes a launch.
