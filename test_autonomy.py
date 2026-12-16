"""Out-of-sample engineering checks on invented measurements and fake policies."""
from copy import deepcopy
import json
import math
import random
import unittest

import autonomy
from autonomy_fixture import fixture
from ledger import digest


def view(bounds=(-19, 26), remaining=9, observations=None, state=None, tools=True):
    return dict(brief="Measure horizontal displacement, if present, with evidence.",
                field={"bounds": list(bounds)}, operations={"raw": {}, **({"stack": {}} if tools else {})},
                observations=observations or [], remaining=remaining,
                memory=autonomy.context(state, remaining))


def observe(decision, dx=None, uncertainty=1.0):
    """Independent toy sensor. No simulator parameters appear in the request."""
    start, stop, stride = (decision[k] for k in ("start", "stop", "stride"))
    samples = []
    for x in range(start, stop + 1, stride):
        flux = math.sin(x) + (0 if dx is None else 40 * math.exp(-0.5 * (x - dx) ** 2))
        samples.append(dict(dx=x, flux=flux, uncertainty=uncertainty, count=5))
    return dict(input_sha256="a" * 64, start=start, stop=stop, stride=stride, samples=samples)


def exercise(dx, strategy, bounds=(-19, 26), allowance=9):
    observations, actions, state = [], [], None
    while allowance:
        request = view(bounds, allowance, observations, state)
        decision = fixture(request, strategy)
        actions.append(decision)
        autonomy.validate(state, decision)
        measurement = None
        if decision["op"] in ("stack", "raw"):
            measurement = observe(decision, dx)
            observations.append(measurement)
        state = autonomy.advance(state, decision, measurement)
        if state["status"] != "active":
            return actions, state
        allowance -= 1
    raise AssertionError("fixture failed to terminate within budget")


class DecisionTests(unittest.TestCase):
    def test_blinded_generated_fields_with_unseen_shifts(self):
        import synthetic_fields as fields
        turns = {"survey": set(), "partition": set()}
        submitted = set()
        for block in range(6):
            raw, key = fields.generate(9211133, block)
            public = fields.public(raw)
            self.assertTrue({"seed", "dx", "injected_flux"}.isdisjoint(public))
            for strategy, counts in turns.items():
                observations, state = [], None
                for remaining in range(8, 0, -1):
                    request = dict(view(remaining=remaining, observations=observations, state=state),
                                   field=public, operations=fields.schema(True))
                    decision = fixture(request, strategy)
                    autonomy.validate(state, decision)
                    if decision["op"] == "submit":
                        result = fields.score(raw, key, observations, decision)
                        self.assertTrue(result["passed"], result["failures"])
                        submitted.add(decision["value"])
                        counts.add(len(observations))
                        break
                    scan = {k: v for k, v in decision.items() if k != "plan"}
                    evidence = fields.observe(raw, scan)
                    state = autonomy.advance(state, decision, evidence)
                    observations.append(evidence)
                else:
                    self.fail("policy exhausted the trial")
        self.assertIn(None, submitted)
        self.assertTrue(submitted - {None, 0, -4, 4})
        self.assertEqual(turns, {"survey": {1, 2}, "partition": {1, 2}})

    def test_same_brief_distinct_policies_and_step_counts(self):
        initial = view()
        before = deepcopy(initial)
        survey = fixture(initial, "survey")
        partition = fixture(initial, "partition")
        self.assertNotEqual(survey["stride"], partition["stride"])
        self.assertNotEqual(survey["stop"], partition["stop"])
        self.assertEqual(initial, before)
        self.assertEqual(fixture(view(tools=False))["op"], "raw")
        bare = view()
        del bare["memory"]
        self.assertEqual(fixture(bare), {k: v for k, v in survey.items() if k != "plan"})
        self.assertEqual(len(exercise(-13, "partition")[0]), 2)
        self.assertEqual(len(exercise(17, "partition")[0]), 3)
        self.assertEqual(len(exercise(None, "survey")[0]), 2)
        self.assertEqual(len(exercise(-13, "survey")[0]), 3)

    def test_opposite_evidence_drives_next_actions_and_revisions(self):
        left, state = exercise(-13, "survey")
        right, _ = exercise(17, "survey")
        empty, _ = exercise(None, "survey")
        self.assertEqual(left[0], right[0])
        self.assertEqual(left[0], empty[0])
        self.assertLess(left[1]["stop"], right[1]["start"])
        self.assertEqual(empty[1]["op"], "submit")
        first, second = state["hypotheses"]
        self.assertEqual(first["assessment"], "contradicted")
        self.assertEqual(first["status"], "revised")
        self.assertEqual(second["revises"], first["id"])
        self.assertEqual(second["refs"], [first["ref"]])
        self.assertEqual(second["status"], "supported")
        self.assertEqual(left[-1]["refs"], [first["ref"], second["ref"]])

    def test_held_out_bounds_numeric_answers_and_hidden_empty(self):
        rng = random.Random(917341)
        answers = set()
        for _ in range(12):
            bounds = (-rng.randrange(5, 38), rng.randrange(5, 38))
            for dx in (None, bounds[0], bounds[1], 0, rng.randint(*bounds)):
                for strategy in ("partition", "survey"):
                    with self.subTest(strategy=strategy, bounds=bounds, dx=dx):
                        actions, state = exercise(dx, strategy, bounds)
                        self.assertEqual(state["status"], "submitted")
                        self.assertEqual(actions[-1]["value"], dx)
                        answers.add(actions[-1]["value"])
        self.assertGreater(len(answers - {-4, 0, 4, None}), 20)

    def test_stops_and_abstentions_are_not_empty_detections(self):
        short, state = exercise(8, "survey", allowance=1)
        self.assertEqual(state["status"], "stopped")
        self.assertEqual([a["op"] for a in short], ["stop"])
        unsure, state = exercise(8, "survey", allowance=2)
        self.assertEqual(state["status"], "abstained")
        self.assertEqual([a["op"] for a in unsure], ["stack", "abstain"])
        self.assertEqual(state["refs"], [state["hypotheses"][0]["ref"]])
        with self.assertRaises(ValueError):
            autonomy.validate(state, short[0])

    def test_uncertainty_changes_conclusion_without_changing_flux(self):
        first = fixture(view())
        decisions = []
        for uncertainty in (1, 20):
            evidence = observe(first, 8, uncertainty)
            state = autonomy.advance(None, first, evidence)
            decisions.append(fixture(view(state=state, observations=[evidence])))
        self.assertEqual([d["op"] for d in decisions], ["stack", "submit"])
        self.assertIsNone(decisions[1]["value"])

    def test_unequal_masks_do_not_force_localization_at_best_precision(self):
        # A missing exposure lowers precision at the flux maximum.
        scan = observe(dict(start=1, stop=4, stride=1))
        scan["samples"][1].update(flux=80, uncertainty=2, count=4)
        scan["samples"][2].update(flux=65, uncertainty=1, count=5)
        for strategy in ("survey", "partition"):
            answer = fixture(view(bounds=(1, 4), observations=[scan]), strategy)
            self.assertEqual(answer, dict(op="submit", value=2, refs=[digest(scan)]))

    def test_diagnostics_control_repairs_instead_of_turn_number(self):
        base = view()
        base["operations"].update(edit={}, test={})
        initial = fixture(dict(base, project=None))
        self.assertEqual(initial["op"], "edit")
        explore = fixture(dict(base, project=None), "partition")
        self.assertEqual(explore["op"], "stack")
        self.assertEqual(fixture(dict(base, project=None, observations=[observe(explore)]),
                                 "partition"), initial)
        project = dict(files=initial["files"], passed=None, diagnostics=[])
        self.assertEqual(fixture(dict(base, project=project, turn=76)), {"op": "test"})
        self.assertEqual(fixture(dict(base, project=project, remaining=2))["op"], "stop")
        self.assertEqual(fixture(dict(base, project=project, remaining=3))["op"], "test")
        for target in (7, 21):
            failed = dict(project, passed=False, diagnostics=[
                dict(file="calibration.json", field="offset", expected=target, actual=0)])
            repair = fixture(dict(base, project=failed, turn=76))
            self.assertEqual(fixture(dict(base, project=failed, remaining=3))["op"], "stop")
            self.assertEqual(repair["files"]["calibration.json"]["offset"], target)
            self.assertEqual(initial["files"]["calibration.json"]["offset"], 0)
        self.assertEqual(fixture(dict(base, project=dict(project, passed=True)))["op"], "stack")


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.action = dict(op="raw", start=7, stop=19, stride=4, plan=dict(
            hypothesis="The response remains stable across this subinterval.",
            prediction=dict(metric="uncertainty", statistic="mean", interval=[0.8, 1.2]),
            refs=[], revises=None, max_samples=4, stopping="continue"))
        self.evidence = observe(self.action)
        self.state = autonomy.advance(None, self.action, self.evidence)
        self.item = self.state["hypotheses"][0]

    def test_open_predictions_and_stopping_criteria(self):
        for rule, uncertainty, expected in [
                ("match", 1, "stopped"), ("match", 5, "active"),
                ("contradiction", 1, "active"), ("contradiction", 5, "stopped"),
                ("always", 1, "stopped"), ("continue", 1, "active")]:
            decision = deepcopy(self.action)
            decision["plan"]["stopping"] = rule
            state = autonomy.advance(None, decision, observe(decision, uncertainty=uncertainty))
            self.assertEqual(state["status"], expected)
            self.assertEqual(state["hypotheses"][0]["measured"], uncertainty)
        for metric in autonomy.METRICS:
            for statistic in autonomy.STATISTICS:
                self.action["plan"]["prediction"].update(metric=metric, statistic=statistic)
                autonomy.advance(None, self.action, self.evidence)

    def test_abandon_cited_hypothesis_and_protect_prior_assessment(self):
        decision = dict(op="abandon", hypothesis=self.item["id"],
                        refs=[self.item["ref"]], reason="Uninformative for this question")
        state = autonomy.advance(self.state, decision)
        self.assertEqual(state["hypotheses"][0]["status"], "abandoned")
        self.assertEqual(self.item["status"], "supported")
        self.assertEqual(state["hypotheses"][0]["assessment"], "supported")
        for invalid in (dict(decision, hypothesis="foreign"), dict(decision, refs=[]),
                        dict(decision, refs=[self.item["ref"]] * 2)):
            with self.assertRaises(ValueError):
                autonomy.validate(self.state, invalid)
        with self.assertRaises(ValueError):
            autonomy.validate(state, decision)
        self.action["plan"].update(revises=self.item["id"], refs=[self.item["ref"]])
        with self.assertRaises(ValueError):
            autonomy.validate(state, self.action)

    def test_new_hypotheses_do_not_force_a_revision(self):
        self.action["plan"].update(hypothesis="An independent alternative", refs=[self.item["ref"]])
        updated = autonomy.advance(self.state, self.action, self.evidence)
        self.assertEqual(updated["hypotheses"][0], self.item)
        self.assertNotEqual(updated["hypotheses"][1]["id"], self.item["id"])
        updated["hypotheses"][0]["prediction"].clear()
        self.assertTrue(self.item["prediction"])

    def test_closed_grammar_no_free_execution_or_foreign_citations(self):
        plan = self.action["plan"]
        for change in (dict(hypothesis=" "), dict(hypothesis="x" * 257),
                       dict(max_samples=True), dict(max_samples=3), dict(max_samples=129),
                       dict(stopping="exit"), dict(refs=["b" * 64]), dict(revises=self.item["id"]),
                       dict(executable="arbitrary text"), dict(prediction=False)):
            with self.assertRaises(ValueError):
                autonomy.validate(self.state, dict(self.action, plan=dict(plan, **change)))
        for change in (dict(interval=[0, True]), dict(interval=[5, 3]), dict(interval=[1, math.inf]),
                       dict(metric="truth"), dict(statistic="eval"), dict(interval=[5])):
            with self.assertRaises(ValueError):
                autonomy.validate(self.state, dict(self.action, plan=dict(
                    plan, prediction=dict(plan["prediction"], **change))))
        for change in (dict(stride=0), dict(stop=False), dict(op="run"),
                       dict(op="stop", refs=[], reason="advice")):
            with self.assertRaises(ValueError):
                autonomy.validate(self.state, dict(self.action, **change))
        with self.assertRaises(ValueError):
            autonomy.validate(None, dict(op="submit", value=9, refs=[digest(self.evidence)]))

    def test_reject_partial_or_invalid_observations(self):
        for other in (None, "foreign", "d" * 64):
            with self.assertRaises(ValueError):
                autonomy.advance(self.state, self.action, dict(self.evidence, input_sha256=other))
        for row in (dict(self.evidence, samples=[]), dict(self.evidence, stride=1),
                    dict(self.evidence, hidden=True)):
            with self.assertRaises(ValueError):
                autonomy.advance(None, self.action, row)
        for change in (dict(dx=8), dict(count=False), dict(count=10**500), dict(uncertainty=0),
                       dict(flux=math.nan), dict(uncertainty="unknown")):
            invalid = deepcopy(self.evidence)
            invalid["samples"][0].update(change)
            with self.assertRaises(ValueError):
                autonomy.advance(None, self.action, invalid)

    def test_replay_bounded_context_and_immutable_selection(self):
        state, replay = None, None
        for _ in range(16):
            state = autonomy.advance(state, self.action, self.evidence)
            decision, evidence = json.loads(json.dumps([self.action, self.evidence]))
            replay = autonomy.advance(replay, decision, evidence)
        self.assertEqual(state, replay)
        memory = autonomy.context(replay, remaining=5)
        self.assertLessEqual(len(json.dumps(memory, separators=(",", ":")).encode()), autonomy.MAX_MEMORY)
        self.assertEqual(memory["hypotheses"][0], state["hypotheses"][-1])
        self.assertLess(len(memory["hypotheses"]), 16)
        memory["hypotheses"][0].clear()
        self.assertEqual(state, replay)


if __name__ == "__main__":
    unittest.main()
