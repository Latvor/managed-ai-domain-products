import unittest

from products_positioning_gate import (
    PILLARS,
    micromanagement_hits,
    missing_pillars,
    positioning_smells,
)

# Assembled from words so no source line carries the refused sentence verbatim.
COACHING_WORDS = ("Tell", "a", "stuck", "agent", "what", "to", "try", "next")
RETIRED_WORDS = (("Say", "what", "you", "want"), ("Cold", "resume"))
COACHING = " ".join(COACHING_WORDS)
HERO = (
    "Set a goal and Latvor's agents carry it to done on their own, in parallel. "
    "Explore their live work on one visual map of your code, research and business."
)


def html(body, *, title="Latvor by Oulipoly", description=""):
    meta = f'<meta name="description" content="{description}">' if description else ""
    return f"<!doctype html><html><head><title>{title}</title>{meta}</head><body><main>{body}</main></body></html>"


def found(pages, **options):
    return [(s.code, s.route) for s in positioning_smells(pages, **options)]


class MicromanagementTest(unittest.TestCase):
    def test_coaching_and_its_paraphrases_are_refused(self):
        for text in (
            COACHING, COACHING.lower() + ".", "Tell your agents what to do next.",
            "When an agent gets stuck, Latvor shows you the fix.", "Unstick a blocked agent in one click.",
            "Babysit every agent from one screen.", "Nudge the stalled agent back on track.",
            "Coaching struggling agents is easy now.", "Steer each agent by hand.",
        ):
            with self.subTest(text=text):
                self.assertTrue(micromanagement_hits([text]))

    def test_goal_framed_copy_is_not_micromanagement(self):
        for text in (
            HERO, "Agents report what they tried and why.", "The steering committee meets.",
            "No agent waits on you.", "A stuck build reruns itself.", "Trace why a task stalled.",
        ):
            with self.subTest(text=text):
                self.assertEqual(micromanagement_hits([text]), [])


class PositioningGateTest(unittest.TestCase):
    def test_goal_driven_visual_home_passes(self):
        self.assertEqual(found({"/": html(f"<h1>{HERO}</h1>"), "/pricing/": html("<h1>Plans</h1>")}), [])

    def test_coaching_line_fails_wherever_a_reader_meets_it(self):
        placements = [
            html(f"<h1>{HERO}</h1><p>{COACHING}.</p>"),
            html(f"<h1>{HERO}</h1>", description=f"See AI tasks on one map. {COACHING}."),
            html(f'<h1>{HERO}</h1><a href="/demos/" aria-label="{COACHING}">Demos</a>'),
            html(f"<h1>{HERO}</h1>", title=f"{COACHING} · Latvor"),
        ]
        for markup in placements:
            with self.subTest(markup=markup):
                smells = positioning_smells({"/": markup})
                self.assertEqual([(s.code, s.route) for s in smells], [("micromanagement-framing", "/")])
                self.assertIn("what to try next", smells[0].detail)

    def test_micromanagement_is_refused_on_unpositioned_routes_too(self):
        self.assertEqual(found({"/demos/": html("<h2>Steer the agent</h2>")}), [("micromanagement-framing", "/demos/")])

    def test_retired_positioning_lines_are_refused(self):
        for line in map(" ".join, RETIRED_WORDS):
            with self.subTest(line=line):
                self.assertEqual(found({"/code/": html(f"<p>{line}.</p>")}), [("retired-positioning-copy", "/code/")])

    def test_home_must_show_both_pillars(self):
        smells = positioning_smells({"/": html("<h1>Explore every agent's work on one live map.</h1>")})
        self.assertEqual([(s.code, s.route) for s in smells], [("ungrounded-positioning", "/")])
        self.assertEqual(smells[0].detail, "does not show goal-driven autonomous execution; missing goal, autonomous")
        thin = missing_pillars("Set a goal; agents finish it on their own.")
        self.assertEqual(thin, {"visual exploration": ["visual", "exploration"]})
        self.assertEqual(sorted(PILLARS), ["goal-driven autonomous execution", "visual exploration"])

    def test_positioned_routes_are_configurable_and_hidden_copy_does_not_count(self):
        hidden = html(f'<h1>Plans</h1><p hidden>{HERO}</p>')
        self.assertEqual(found({"/": hidden}, positioned_routes=()), [])
        smells = positioning_smells({"/": hidden, "/code/": hidden}, positioned_routes=("/code/",))
        self.assertEqual({(s.code, s.route) for s in smells}, {("ungrounded-positioning", "/code/")})
        self.assertEqual(len(smells), len(PILLARS))


if __name__ == "__main__":
    unittest.main()
