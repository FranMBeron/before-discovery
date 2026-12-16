//! One private assignment. Reconstruction recomputes the next legal grant,
//! verifies settled evidence, and never calls a policy or republishes edits.
use crate::budget::{Budget, Meter};
use crate::controller::{Controls, BRIEF};
use crate::experiment::{self, Observation};
use crate::journal::Journal;
use crate::json::{arr, digest, obj, Value as V};
use crate::memory::{bounded_view, Memory};
use crate::policy::{self, Action, MAX_STEPS};
use crate::science::Scene;
use crate::transport::{self, Turn};
use crate::workspace::{is_write, Project};
use std::path::Path;
use std::sync::atomic::Ordering;

type Result<T> = std::result::Result<T, String>;

pub(crate) struct Slot<'a> {
    job: &'a V,
    session: &'a str,
    arm: &'a str,
    spec: &'a V,
    protocol: &'a str,
    scene: &'a Scene,
    private: Project<'a>,
    budget: Budget,
    memory: Option<Memory>,
    ready: bool,
    settled: usize,
    project: V,
    observations: Vec<V>,
    samples: Vec<V>,
    history: Vec<V>,
    retry: Option<V>,
    decision: Option<(Action, V)>,
    submission: V,
    status: Option<String>,
    delivered: V,
}

fn same(actual: &V, expected: &V) -> Result<()> {
    if actual.to_string() == expected.to_string() { Ok(()) }
    else { Err("replayed state mismatch".into()) }
}

fn fresh(changed: bool) -> Result<()> {
    if !changed { return Err("duplicate journal transition".into()); }
    Ok(())
}

impl<'a> Slot<'a> {
    pub fn new(job: &'a V, scene: &'a Scene, spec: &'a V, protocol: &'a str,
               parent: &Path) -> Result<Self> {
        let arm = job["arm"].as_str().ok_or("missing arm")?;
        let session = job["session"].as_str().ok_or("missing session")?;
        let input = job["input_sha256"].as_str().ok_or("missing input")?;
        if !matches!(arm, "A" | "B" | "C") || job["tools"] != V::Bool(arm != "A")
            || scene.description["input_sha256"] != job["input_sha256"]
        {
            return Err("invalid capabilities or field".into());
        }
        let memory = if arm == "C" { Some(Memory::new(session, input)?) } else { None };
        Ok(Self {
            job, scene, spec, protocol, session, arm, memory,
            private: Project::new(parent, session, &scene.raw),
            budget: Budget::default(), ready: false, settled: 0, project: V::Null,
            observations: vec![], samples: vec![], history: vec![],
            retry: None, decision: None, submission: V::Null, status: None, delivered: V::Null,
        })
    }

    fn context(&self) -> Result<V> {
        let turn = self.history.len();
        let remaining = self.budget.turns_left(turn);
        let mut view = obj([
            ("brief", BRIEF.into()), ("field", self.scene.description["field"].clone()),
            ("operations", policy::operations(self.arm)?),
            ("project", policy::summary(&self.project)?),
            ("turn", turn.into()), ("remaining", remaining.into()),
        ]);
        if let Some(memory) = &self.memory { view["memory"] = memory.context(remaining)?; }
        let bound = self.spec["max_prompt_bytes"].as_u64().ok_or("missing context limit")?;
        bounded_view(view, &self.observations, bound as usize)
    }

    fn request(&self) -> Result<V> {
        if self.status.is_some() { return Err("closed assignment".into()); }
        let (kind, payload, previous) = if !self.ready {
            ("setup", obj([("input_sha256", self.job["input_sha256"].clone())]), V::Null)
        } else if let Some(prior) = &self.retry {
            ("retry", prior["payload"].clone(), prior["action"].clone())
        } else if let Some((action, decision)) = &self.decision {
            (action.kind(), decision.clone(), V::Null)
        } else {
            ("provider", self.context()?, V::Null)
        };
        let hold = self.budget.hold(kind, self.scene.raw.len())?;
        let id = digest(&arr([
            self.protocol.into(), self.session.into(), self.settled.into(),
            kind.into(), payload.clone(), previous.clone(),
        ]));
        Ok(obj([
            ("action", id.into()), ("kind", kind.into()), ("payload", payload),
            ("retry_of", previous), ("hold", hold),
        ]))
    }

    fn turn<'b>(&'b self, request: &'b V) -> Result<Turn<'b>> {
        Ok(Turn {
            action_id: request["action"].as_str().ok_or("missing grant")?,
            session: self.session, context: &request["payload"],
            scenario: self.job["scenario"].as_str().filter(|s| matches!(*s,
                "unknown" | "malformed" | "crash" | "alias" | "fallback" | "retry" | "abstain")),
            retry_of: request["retry_of"].as_str(),
        })
    }

    fn project_result(&self, payload: &V) -> Result<V> {
        policy::project(self.job["input_sha256"].as_str().ok_or("missing input")?,
                        self.scene.raw.len() as i64, &self.project, payload)
    }

    fn validate(&self, decision: &V) -> Result<Action> {
        let action = policy::validate(self.arm, decision, &self.samples)?;
        if action.kind() == "coding" { self.project_result(decision)?; }
        if let Some(memory) = &self.memory { memory.validate(decision)?; }
        Ok(action)
    }

    fn invoke(&self, request: &V, controls: &Controls<'_>, clock: &Meter) -> Result<V> {
        let payload = &request["payload"];
        match request["kind"].as_str() {
            Some("setup") => {
                self.private.prepare()?;
                Ok(obj([("data_bytes", self.scene.raw.len().into())]))
            }
            Some("provider" | "retry") => {
                transport::turn_until(controls.transport, self.spec, self.turn(request)?,
                                      controls.cancel, clock.deadline(&request["hold"])?)
            }
            Some("coding") => {
                let receipt = self.project_result(payload)?;
                if is_write(payload) { self.private.publish(&receipt)?; }
                Ok(receipt)
            }
            Some("tool") => self.scene.observe(&self.validate(payload)?, controls.cancel,
                                                 clock.deadline(&request["hold"])?),
            Some("control") => Ok(obj([("accepted", true.into())])),
            _ => Err("invalid dispatch".into()),
        }
    }

    fn accept_turn(&mut self, request: &V, result: &V) -> Result<()> {
        let turn = self.turn(request)?;
        transport::validate_receipt(self.spec, result, turn.action_id, turn.session,
                                    turn.context, turn.scenario, turn.retry_of)?;
        if result["status"].as_str() == Some("transient") {
            if self.retry.is_some() { self.status = Some("rejected".into()); }
            else { self.retry = Some(request.clone()); }
        } else {
            self.retry = None;
            let decision = &result["decision"];
            match self.validate(decision) {
                Ok(action) => self.decision = Some((action, decision.clone())),
                Err(_) => self.status = Some("rejected".into()),
            }
        }
        Ok(())
    }

    fn accept_action(&mut self, payload: &V, result: &V) -> Result<()> {
        let (action, authorized) = self.decision.take().ok_or("missing proposal")?;
        same(payload, &authorized)?;
        let op = payload["op"].as_str().ok_or("missing operation")?;
        let mut evidence = None;
        match action.kind() {
            "coding" => {
                same(result, &self.project_result(payload)?)?;
                self.project = result.clone();
            }
            "tool" => {
                evidence = Some(self.scene.replay(&action, result)?);
                self.observations.push(result.clone());
            }
            _ => same(result, &obj([("accepted", true.into())]))?,
        }
        self.status = match op {
            "stop" => Some("stopped".into()),
            "abstain" => Some("abstained".into()),
            "submit" => { self.submission = payload.clone(); Some("submitted".into()) }
            _ => None,
        };
        if let Some(memory) = &mut self.memory {
            memory.advance_scoped(self.session, self.history.len(), payload, evidence.as_ref())?;
            if memory.status() != "active" { self.status = Some(memory.status().into()); }
        }
        if let Some(sample) = evidence { self.samples.push(sample); }
        self.history.push(obj([("op", op.into()), ("result", result.clone())]));
        if self.status.is_none() && self.history.len() >= MAX_STEPS {
            self.status = Some("step_limit".into());
        }
        Ok(())
    }

    fn apply(&mut self, request: &V, receipt: &V) -> Result<()> {
        let result = &receipt["result"];
        match request["kind"].as_str() {
            Some("setup") => {
                same(result, &obj([("data_bytes", self.scene.raw.len().into())]))?;
                self.ready = true;
            }
            Some("provider" | "retry") => self.accept_turn(request, result)?,
            _ => self.accept_action(&request["payload"], result)?,
        }
        self.budget.settle(receipt)?;
        self.settled += 1;
        if self.budget.exhausted() { self.status = Some("budget_exhausted".into()); }
        Ok(())
    }

    fn restore(&mut self, journal: &mut Journal) -> Result<Option<V>> {
        let mut prepared = None;
        let mut pending_write = None;
        for index in 0..journal.records().len() {
            let row = &journal.records()[index];
            let request = self.request()?;
            same(&row["request"], &request)?;
            self.budget.reserve(&request, self.scene.raw.len())?;
            if row["stage"].as_str() == Some("prepared") {
                prepared = Some(request);
                break;
            }
            self.budget.claim(request["action"].as_str().ok_or("missing action")?)?;
            match row["stage"].as_str() {
                Some("claimed") => {
                    if is_write(&request["payload"]) {
                        pending_write = Some(self.project_result(&request["payload"])?);
                    }
                    self.status = Some("pending".into());
                    break;
                }
                Some("recorded") => {
                    if journal.outcome().is_some() { return Err("sealed before settlement".into()); }
                    self.apply(&request, &row["receipt"])?;
                    self.private.verify(&self.history, None)?;
                    fresh(journal.settle()?)?;
                }
                Some("settled") => self.apply(&request, &row["receipt"])?,
                _ => return Err("unknown stage".into()),
            }
        }
        if self.ready || self.private.exists()? {
            self.private.verify(&self.history, pending_write.as_ref())?;
        } else if self.budget.pending() {
            // Setup may have died before the atomic rename. A partial tree
            // must be an actual prefix of this assignment's private setup.
            self.private.verify_staging()?;
        }
        Ok(prepared)
    }

    fn outcome(&mut self, overhead: &V) -> Result<V> {
        self.delivered = self.budget.observed()["wall_seconds"].clone();
        self.budget.overhead(overhead)?;
        if self.budget.pending() { self.status = Some("pending".into()); }
        else if self.budget.exhausted() { self.status = Some("budget_exhausted".into()); }
        let runtime = self.memory.as_ref().map(|m| V::from(digest(&m.state()))).unwrap_or(V::Null);
        Ok(obj([
            ("status", self.status.clone().ok_or("missing outcome")?.into()),
            ("observed", self.budget.observed()), ("overhead", overhead.clone()),
            ("transcript", digest(&arr(self.history.iter().cloned())).into()),
            ("submission", self.submission.clone()), ("runtime", runtime),
        ]))
    }

    pub fn drive(&mut self, journal: &mut Journal, controls: &Controls<'_>) -> Result<()> {
        let mut clock = Meter::start()?;
        if controls.deny_dispatch && journal.outcome().is_none() {
            return Err("unsealed trial in replay".into());
        }
        let mut prepared = self.restore(journal)?;
        if let Some(sealed) = journal.outcome() {
            if sealed["status"].as_str() == Some("cancelled") && !self.budget.pending() {
                self.status = Some("cancelled".into());
            }
            if self.status.is_none() {
                match sealed["status"].as_str() {
                    Some("cancelled" | "budget_exhausted") => {
                        self.status = Some(sealed["status"].as_str().unwrap().into());
                    }
                    _ => return Err("incomplete sealed investigation".into()),
                }
            }
            return same(sealed, &self.outcome(&sealed["overhead"])?);
        }
        let index = self.job["index"].as_u64().ok_or("missing index")? as usize;
        let cancelled = || controls.cancel.load(Ordering::Acquire);
        while self.status.is_none() {
            if cancelled() { self.status = Some("cancelled".into()); break; }
            let request = if let Some(prior) = prepared.take() { prior } else {
                let request = match self.request() {
                    Ok(request) => request,
                    Err(e) if e == "budget_exhausted" || e == "insufficient context" => {
                        self.status = Some("budget_exhausted".into());
                        break;
                    }
                    Err(e) => return Err(e),
                };
                self.budget.reserve(&request, self.scene.raw.len())?;
                fresh(journal.prepare(&request)?)?;
                (controls.checkpoint)("prepared", index, request["kind"].as_str().unwrap());
                request
            };
            let kind = request["kind"].as_str().ok_or("missing kind")?;
            let id = request["action"].as_str().ok_or("missing action")?;
            if self.ready { self.private.verify(&self.history, None)?; }
            if cancelled() || clock.expired(&request["hold"]) {
                self.budget.cancel(id)?;
                self.status = Some(if cancelled() { "cancelled" } else { "budget_exhausted" }.into());
                break;
            }
            fresh(journal.claim()?)?;
            self.budget.claim(id)?;
            (controls.checkpoint)("claimed", index, kind);
            if cancelled() || clock.expired(&request["hold"]) {
                self.budget.cancel(id)?;
                self.status = Some("pending".into());
                break;
            }
            let result = match self.invoke(&request, controls, &clock) {
                Ok(result) => result,
                Err(_) => { self.status = Some("pending".into()); break; }
            };
            (controls.checkpoint)("returned", index, kind);
            let usage = clock.usage(kind, &result, self.scene.raw.len())?;
            clock = Meter::start()?;
            let receipt = obj([
                ("action", id.into()), ("result", result), ("usage", usage),
            ]);
            fresh(journal.record(&receipt)?)?;
            (controls.checkpoint)("recorded", index, kind);
            self.apply(&request, &receipt)?;
            self.private.verify(&self.history, None)?;
            fresh(journal.settle()?)?;
            (controls.checkpoint)("settled", index, kind);
            if cancelled() { self.status = Some("cancelled".into()); }
        }
        // A checkpoint observer may have run after the last write. Keep its
        // effects outside the authority of the sealed outcome.
        if self.ready && !self.budget.pending() {
            self.private.verify(&self.history, None)?;
        }
        let outcome = self.outcome(&clock.overhead()?)?;
        fresh(journal.seal(&outcome)?)
    }

    fn state(&self) -> V { self.memory.as_ref().map(Memory::state).unwrap_or(V::Null) }

    pub fn row(&self, journal: &Journal) -> Result<V> {
        let observation = Observation {
            job: self.job, outcome: journal.outcome().ok_or("missing seal")?,
            history: &self.history, samples: &self.samples,
            memory: &self.state(), accounting: &self.budget.accounting(),
            records: journal.records(), delivered: &self.delivered,
        };
        experiment::row(observation, |samples, submission| self.scene.score(samples, submission))
    }

    pub fn trace(&self, journal: &Journal) -> V {
        obj([
            ("records", arr(journal.records().iter().cloned())), ("memory", self.state()),
            ("status", self.status.clone().map(V::from).unwrap_or(V::Null)),
        ])
    }
}
