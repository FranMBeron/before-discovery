"""Offline tests using only newly generated, deterministic arrays."""
from copy import deepcopy
import json
import math
import unittest

from ledger import digest
from synthetic_sky import make_scene, sky_tools


def run(tools, name="stack", **kwargs):
    return tools.execute(name + ".v1", dict(input_sha256=tools.input_sha256, **kwargs))


class SkyTests(unittest.TestCase):
    def test_signed_seeds_generate_distinct_reproducible_noise(self):
        seeds = (0, 7, -7, 2**63 - 1, -(2**63 - 1), -(2**63))
        images = set()
        for seed in seeds:
            first = make_scene(seed, size=11, frames=2)
            self.assertEqual(first, make_scene(seed, size=11, frames=2))
            images.add(digest(first["frames"][0]["pixels"]))
        self.assertEqual(len(images), len(seeds))
        for seed in (2**63, -(2**63) - 1):
            with self.assertRaises(ValueError):
                make_scene(seed)

    def test_injected_empty_offset_and_wrong_track_across_seeds(self):
        for seed, size, noise, frames in ((7, 25, 1, 5), (88, 64, 2, 9), (52, 101, 4, 15)):
            with self.subTest(seed=seed):
                args = dict(size=size, noise=noise, dx=4, frames=frames, flux=60)
                scene = make_scene(seed, **args)
                empty = make_scene(seed, injected=False, **args)
                tools = sky_tools(scene)
                blank = sky_tools(empty)
                result = run(tools, dx=4, dy=0)
                control = run(blank, dx=4, dy=0)
                wrong = run(tools, dx=0, dy=0)
                self.assertEqual(set(result), {"flux", "uncertainty", "unit"})
                self.assertEqual(result["unit"], "adu")
                self.assertIs(type(result["flux"]), float)
                self.assertIs(type(result["uncertainty"]), float)
                self.assertGreater(result["uncertainty"], 0)
                self.assertTrue(math.isfinite(result["uncertainty"]))
                self.assertAlmostEqual(result["flux"], 60, delta=4 * result["uncertainty"])
                self.assertAlmostEqual(result["flux"] - control["flux"], 60, delta=0.5)
                for miss in (control, wrong):
                    self.assertLess(abs(miss["flux"]), 4 * miss["uncertainty"])

    def test_only_pixels_distinguish_injection_and_control(self):
        scene = make_scene(10, dx=-2)
        empty = make_scene(10, injected=False)
        self.assertEqual(set(scene), {"schema", "frames", "wcs", "ephemeris"})
        self.assertEqual(set(scene["wcs"]), {"ra_deg", "dec_deg", "scale_arcsec"})
        for point in scene["ephemeris"]:
            self.assertEqual(set(point), {"time_s", "ra_deg", "dec_deg"})
        for frame, other in zip(scene["frames"], empty["frames"]):
            self.assertEqual(set(frame), {"time_s", "pixels", "mask"})
            self.assertNotEqual(frame.pop("pixels"), other.pop("pixels"))
        self.assertEqual(scene, empty)

    def test_freeze_and_input_reference(self):
        scene = make_scene(7, dx=4)
        tools = sky_tools(scene)
        twin = sky_tools(json.loads(json.dumps(scene)))
        self.assertEqual(tools.input_sha256, digest(scene))
        self.assertEqual(tools.registry_sha256, twin.registry_sha256)
        truth = run(twin, dx=4, dy=0)
        self.assertEqual(run(tools, dx=4, dy=0), truth)
        scene["frames"][0]["pixels"][12][14] = 1e5
        scene["frames"][0]["mask"][12][14] = True
        scene["ephemeris"][0]["ra_deg"] = 99.0
        run(tools, dx=4, dy=0)["flux"] = 0
        self.assertEqual(run(tools, dx=4, dy=0), truth)
        for override in ({"input_sha256": digest(scene)}, {"dx": 1.5}, {"dy": -65},
                         {"dx": True}, {"truth": 1}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                tools.execute("stack.v1", dict({"input_sha256": tools.input_sha256,
                                                "dx": 4, "dy": 0}, **override))

    def test_projection_wraps_ra_and_respects_supplied_positions(self):
        scene = make_scene(1)
        positions = [p["ra_deg"] for p in scene["ephemeris"]]
        self.assertLess(min(positions), 0.01)
        self.assertGreater(max(positions), 359.99)
        tools = sky_tools(scene)
        for i in range(5):
            p = run(tools, "project", frame=i)
            self.assertAlmostEqual(p["x"], 10 + i)
            self.assertAlmostEqual(p["y"], 12)
        # Keep the times fixed, point every frame at the first position.
        for point in scene["ephemeris"][1:]:
            point.update({key: scene["ephemeris"][0][key] for key in ("ra_deg", "dec_deg")})
        still = sky_tools(scene)
        self.assertEqual(run(still, "project", frame=4), run(tools, "project", frame=0))
        self.assertLess(run(still, dx=0, dy=0)["flux"], run(tools, dx=0, dy=0)["flux"] * 0.75)

    def test_even_frame_counts_do_not_round_successive_positions_together(self):
        for frames in (2, 4, 6):
            tools = sky_tools(make_scene(1, frames=frames))
            xs = [run(tools, "project", frame=i)["x"] for i in range(frames)]
            for left, right in zip(xs, xs[1:]):
                self.assertAlmostEqual(right - left, 1.0)

    def test_underflow_cannot_report_zero_uncertainty(self):
        scene = make_scene(1)
        for frame in scene["frames"]:
            frame["pixels"] = [[(x % 3 - 1) * 5e-324 for x in range(25)] for _ in range(25)]
        with self.assertRaises(ValueError):
            run(sky_tools(scene), dx=0, dy=0)

    def test_positive_uncertainty_cannot_produce_infinite_signal_to_noise(self):
        scene = make_scene(1)
        for i, frame in enumerate(scene["frames"]):
            frame["pixels"] = [[(x % 3 - 1) * 1e-310 for x in range(25)] for _ in range(25)]
            frame["pixels"][12][10 + i] = 1e9
        with self.assertRaisesRegex(ValueError, "signal-to-noise"):
            run(sky_tools(scene), dx=0, dy=0)

    def test_masking_background_subtraction_and_uncertainty(self):
        scene = make_scene(2, injected=False, size=15, frames=3)
        # Construct an image with an exactly known median and MAD in each frame.
        for i, frame in enumerate(scene["frames"]):
            base = 100 * i
            frame["pixels"] = [[base + ((15*y + x) % 3 - 1) for x in range(15)]
                               for y in range(15)]
            frame["mask"] = [[False] * 15 for _ in range(15)]
            frame["pixels"][7][6+i] = base + 10
            frame["pixels"][0][0] = 1e8
            frame["mask"][0][0] = True
        tools = sky_tools(scene)
        self.assertIsNone(run(tools, "mask", frame=0)["pixels"][0][0])
        self.assertEqual(run(tools, "mask", frame=0)["pixels"][7][6], 10)
        self.assertEqual(run(tools, "background", frame=2)["background"], 200)
        measured = run(tools, dx=0, dy=0)
        self.assertAlmostEqual(measured["flux"], 10)
        self.assertAlmostEqual(measured["uncertainty"], 1.4826 * math.sqrt(3))
        # The masked center pixel cannot contribute to the coadd.
        scene["frames"][1]["mask"][7][7] = True
        scene["frames"][1]["pixels"][7][7] = 1e8
        masked = run(sky_tools(scene), dx=0, dy=0)
        self.assertAlmostEqual(masked["flux"], 10)
        self.assertGreater(masked["uncertainty"], measured["uncertainty"])
        for i, frame in enumerate(scene["frames"]):
            frame["mask"][7][6+i] = True
        with self.assertRaises(ValueError):
            run(sky_tools(scene), dx=0, dy=0)

    def test_edges_never_wrap_or_zero_pad(self):
        tools = sky_tools(make_scene(5, size=11, frames=3))
        for dx in (-3, 3):
            self.assertTrue(math.isfinite(run(tools, dx=dx, dy=0)["flux"]))
        for dx, dy in ((-4, 0), (4, 0), (0, -5), (0, 5), (64, 0)):
            with self.subTest(dx=dx, dy=dy), self.assertRaises(ValueError):
                run(tools, dx=dx, dy=dy)

    def test_invalid_data_and_unknown_fields(self):
        original = make_scene(1)
        for path, bad in ((("schema",), 1), (("answer",), True),
                          (("wcs", "scale_arcsec"), 0), (("wcs", "ra_deg"), 360),
                          (("frames", 0, "pixels", 1, 2), float("nan")),
                          (("frames", 0, "pixels", 1, 2), True),
                          (("frames", 0, "mask", 1, 2), 1),
                          (("frames", 0, "mask", 0), []),
                          (("frames", 0, "pixels"), ()),
                          (("frames", 0, "time_s"), True),
                          (("frames", 1, "time_s"), 0), (("ephemeris",), []),
                          (("ephemeris", 2, "time_s"), -1),
                          (("ephemeris", 0, "dec_deg"), 90.1),
                          (("ephemeris", 0, "ra_deg"), float("inf"))):
            scene = deepcopy(original)
            container = scene
            for key in path[:-1]:
                container = container[key]
            container[path[-1]] = bad
            with self.subTest(path=path), self.assertRaises(ValueError):
                sky_tools(scene)

    def test_unusable_frames_and_projection(self):
        for change in ("flat", "masked", "behind"):
            scene = make_scene(1)
            if change == "flat":
                scene["frames"][0]["pixels"] = [[2.0] * 25 for _ in range(25)]
            elif change == "masked":
                scene["frames"][0]["mask"] = [[True] * 25 for _ in range(25)]
            else:
                scene["ephemeris"][0]["ra_deg"] = 180.0
            with self.subTest(change=change), self.assertRaises(ValueError):
                run(sky_tools(scene), dx=0, dy=0)

    def test_generator_bounds(self):
        for args in ({"seed": True}, {"noise": 0}, {"noise": float("inf")},
                     {"flux": -1}, {"frames": 1}, {"size": 130}, {"dx": True},
                     {"injected": 1}, {"dy": 20}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                make_scene(**dict({"seed": 0}, **args))
