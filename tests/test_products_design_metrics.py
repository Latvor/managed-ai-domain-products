import unittest

from product_capture_fixture import World, encode, load, scene_node

from products_capture_fidelity import read_manifest, verified_captures
from products_design_metrics import (
    DesignMetricError,
    design_metric_report,
    read_registry,
)

OBSERVATIONS = load("metric-observations.json")


def report(registry=None, world=None, observations=OBSERVATIONS, drop=()):
    manifest_bytes, custody, _ = (world or World()).encoded()
    manifest = read_manifest(manifest_bytes)
    scenes = {k: v for k, v in verified_captures(manifest, custody).items() if k not in drop}
    return design_metric_report(encode(registry or load("design-metric-registry.json")), manifest, scenes, observations)


def metric(registry, metric_id):
    return next(m for m in registry["metrics"] if m["metric_id"] == metric_id)


def outcomes(readings):
    return {(r.metric_id, r.capture_id): r.outcome for r in readings}


VALIDATION = {"samples": 30, "agreement": 0.8, "sources": [{
    "namespace": "example-design-studies", "record_id": "clutter-study", "revision": "1", "sha256": "a" * 64,
}]}


class CandidateVersusPromotedTest(unittest.TestCase):
    def test_every_capture_is_measured_and_only_promoted_metrics_gate(self):
        found = report()
        self.assertTrue(found.qualified)
        self.assertEqual(found.gates, ())
        self.assertEqual({r.metric_id for r in found.promoted}, {"goal-frontier"})
        self.assertTrue(all(r.gating and r.status == "promoted" for r in found.promoted))
        self.assertEqual({r.metric_id for r in found.candidates}, {"movement-vs-clutter", "transition-continuity", "smell-spotting-clarity"})
        self.assertTrue(all(not r.gating and r.status == "candidate" for r in found.candidates))
        self.assertEqual({r.capture_id for r in found.promoted + found.candidates}, {"information-graph", "job-graph"})

    def test_candidate_values_are_computed_from_the_product_capture(self):
        values = {(r.metric_id, r.capture_id): r.value for r in report().candidates + report().promoted}
        self.assertAlmostEqual(values["movement-vs-clutter", "information-graph"], (1 / 8 + 2 / 8) / 2)
        self.assertAlmostEqual(values["movement-vs-clutter", "job-graph"], 2 / 5)
        self.assertAlmostEqual(values["transition-continuity", "information-graph"], (1 / 4 + 2 / 3) / 2)
        self.assertAlmostEqual(values["transition-continuity", "job-graph"], 2 / 3)
        self.assertAlmostEqual(next(r.value for r in report().promoted if r.capture_id == "job-graph"), 0.875)
        self.assertEqual(values["smell-spotting-clarity", "information-graph"], 0.62)

    def test_a_failing_candidate_is_reported_but_never_gates(self):
        found = report()
        self.assertEqual(outcomes(found.candidates)["movement-vs-clutter", "job-graph"], "fail")
        self.assertEqual(outcomes(found.candidates)["smell-spotting-clarity", "information-graph"], "fail")
        self.assertEqual(found.gates, ())
        unobserved = report(observations={})
        self.assertEqual(outcomes(unobserved.candidates)["smell-spotting-clarity", "job-graph"], "unmeasured")
        self.assertEqual(unobserved.gates, ())

    def test_a_promoted_metric_gates_every_capture(self):
        world = World()
        scene_node(world.scene("capture-job-graph"), "apex")["box"] = [590, 370, 100, 60]
        found = report(world=world)
        self.assertFalse(found.qualified)
        self.assertEqual([(s.code, s.route) for s in found.gates], [("metric-gate-failed", "capture:job-graph")])
        self.assertEqual(outcomes(found.promoted)["goal-frontier", "information-graph"], "pass")

    def test_a_promoted_metric_that_cannot_be_measured_fails_closed(self):
        found = report(drop=("information-graph",))
        self.assertEqual([(s.code, s.route) for s in found.gates], [("metric-unmeasured", "capture:information-graph")])
        self.assertEqual(outcomes(found.candidates)["movement-vs-clutter", "information-graph"], "unmeasured")

    def test_a_validated_candidate_is_promoted_into_a_gate(self):
        registry = load("design-metric-registry.json")
        metric(registry, "movement-vs-clutter").update(status="promoted", validation=VALIDATION)
        found = report(registry)
        self.assertEqual([(s.code, s.route) for s in found.gates], [("metric-gate-failed", "capture:job-graph")])
        self.assertEqual({r.metric_id for r in found.promoted}, {"goal-frontier", "movement-vs-clutter"})

    def test_summaries_describe_each_metric_across_captures(self):
        summaries = {s.metric_id: s for s in report().summaries}
        clutter = summaries["movement-vs-clutter"]
        self.assertEqual((clutter.status, clutter.measured, clutter.unmeasured, clutter.failing), ("candidate", 2, 0, 1))
        self.assertAlmostEqual(clutter.median, (0.1875 + 0.4) / 2)
        self.assertEqual((clutter.minimum, clutter.maximum), (0.1875, 0.4))
        self.assertEqual(summaries["goal-frontier"].failing, 0)


class PromotionEvidenceTest(unittest.TestCase):
    def test_an_unvalidated_promotion_is_a_registry_smell_and_gates_nothing(self):
        cases = {
            "too few samples": {"samples": 5},
            "weak agreement": {"agreement": 0.4},
            "unpinned study": {"sources": [{"namespace": "example-design-studies", "record_id": "clutter-study"}]},
            "no study": {"sources": []},
        }
        for name, change in cases.items():
            registry = load("design-metric-registry.json")
            metric(registry, "movement-vs-clutter").update(status="promoted", validation={**VALIDATION, **change})
            with self.subTest(name):
                found = report(registry)
                self.assertEqual({(s.code, s.route) for s in found.gates}, {("metric-promoted-unvalidated", "metric:movement-vs-clutter")})
                self.assertNotIn("movement-vs-clutter", {r.metric_id for r in found.promoted})

    def test_a_promotion_needs_a_threshold_to_enforce(self):
        registry = load("design-metric-registry.json")
        promoted = metric(registry, "goal-frontier")
        del promoted["threshold"]
        found = report(registry)
        self.assertEqual({s.code for s in found.gates}, {"metric-promoted-unvalidated"})
        self.assertEqual(found.promoted, ())

    def test_the_registry_can_raise_the_promotion_bar(self):
        registry = load("design-metric-registry.json")
        registry["promotion"] = {"min_samples": 100, "min_agreement": 0.9}
        _, smells = read_registry(encode(registry))
        self.assertEqual(len(smells), 2)
        self.assertTrue(all(s.route == "metric:goal-frontier" for s in smells))

    def test_malformed_registries_fail_closed(self):
        cases = {
            "unknown measure": lambda r: metric(r, "movement-vs-clutter").update(measure="vibes"),
            "unknown status": lambda r: metric(r, "movement-vs-clutter").update(status="maybe"),
            "duplicate metric": lambda r: r["metrics"].append(dict(r["metrics"][0])),
            "bad direction": lambda r: metric(r, "movement-vs-clutter").update(direction="sideways"),
            "bad bar": lambda r: r.update(promotion={"min_samples": 0}),
        }
        for name, change in cases.items():
            registry = load("design-metric-registry.json")
            change(registry)
            with self.subTest(name):
                found = report(registry)
                self.assertEqual([s.code for s in found.gates], ["registry-malformed"])
                with self.assertRaises(DesignMetricError):
                    read_registry(encode(registry))

        nan_reg = encode(load("design-metric-registry.json")).replace(b"0.6", b"NaN", 1)
        with self.assertRaises(DesignMetricError):
            read_registry(nan_reg)


if __name__ == "__main__":
    unittest.main()
