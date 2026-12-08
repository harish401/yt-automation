from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mysterymind.models import Scene
from mysterymind.native_visuals import earth_globe_is_explicit, scene_cards
from mysterymind.stickman import (
    build_short_animation_phases,
    classify_scene_action,
    plan_scene_animations,
    topic_prop_for_text,
)


class StickmanSceneMappingTests(unittest.TestCase):
    def test_six_narrative_sections_choose_distinct_actions(self):
        scenes = [
            Scene("The question", "Imagine a surprising result.", "", "", []),
            Scene("The explanation", "Here is the context behind the idea.", "", "", []),
            Scene("How it works", "The process works through three steps.", "", "", []),
            Scene("The evidence", "Records show growth of 19.7 percent.", "", "", []),
            Scene("What remains unknown", "The result is still uncertain.", "", "", []),
            Scene("Conclusion", "The key takeaway is patience.", "", "", []),
        ]

        self.assertEqual(
            [classify_scene_action(scene, index, len(scenes)) for index, scene in enumerate(scenes)],
            ["hook", "explanation", "mechanism", "evidence", "mystery", "conclusion"],
        )

    def test_episode_plan_uses_topic_props_and_varies_explanation_pose(self):
        scenes = [
            Scene("The opening", "A market surprise.", "", "", []),
            Scene("Owner earnings", "A business can create durable value.", "", "", []),
            Scene("A closer look", "Business owners discuss the idea together.", "", "", []),
            Scene("Conclusion", "Investors should be patient.", "", "", []),
        ]

        plan = plan_scene_animations(scenes)

        self.assertEqual([item.action for item in plan], ["hook", "explanation", "explanation", "conclusion"])
        self.assertEqual([item.prop for item in plan], ["finance"] * 4)
        self.assertNotEqual(plan[1].variant, plan[2].variant)

    def test_short_phases_match_narration_and_cover_the_full_duration(self):
        narration = (
            "A patient investor asks a better question. "
            "Company records show that annual returns reached 19.7 percent, while the comparison index returned 10.5 percent. "
            "The lesson is to focus on durable businesses."
        )

        phases = build_short_animation_phases("Warren Buffett's investing mindset", narration, 30.0)

        self.assertEqual([phase["action"] for phase in phases], ["hook", "evidence", "conclusion"])
        self.assertEqual([phase["prop"] for phase in phases], ["finance"] * 3)
        self.assertEqual(phases[0]["start"], 0.0)
        self.assertEqual(phases[-1]["end"], 30.0)
        self.assertTrue(all(phases[index]["end"] == phases[index + 1]["start"] for index in range(2)))

    def test_topic_props_follow_scene_subject(self):
        self.assertEqual(topic_prop_for_text("AI chip supply chain"), "technology")
        self.assertEqual(topic_prop_for_text("Arctic trade routes and borders"), "geography")
        self.assertEqual(topic_prop_for_text("Medical research and heart health"), "health")
        self.assertEqual(topic_prop_for_text("A physics experiment with atoms"), "science")


class UnwantedGlobePolicyTests(unittest.TestCase):
    def test_globe_requires_an_explicit_earth_or_globe_topic(self):
        global_trade = Scene("Global implications", "", "A world map showing trade routes", "", [])
        earth_science = Scene("Earth's core", "", "A cutaway diagram of the planet", "", [])
        finance = Scene("Owner earnings", "", "A comparison of accounting and owner earnings", "", [])

        self.assertFalse(earth_globe_is_explicit(global_trade))
        self.assertTrue(earth_globe_is_explicit(earth_science))
        self.assertFalse(earth_globe_is_explicit(finance))

    def test_scene_card_specs_disable_unrelated_globes(self):
        scenes = [
            Scene("Global implications", "", "A world map showing trade routes", "", []),
            Scene("Earth's core", "", "A cutaway diagram of the planet", "", []),
        ]
        with tempfile.TemporaryDirectory() as directory:
            with patch("mysterymind.native_visuals.render_native_cards") as render_cards:
                scene_cards(scenes, "Science", Path(directory))

        specs = render_cards.call_args.args[0]
        self.assertEqual([spec["globe_allowed"] for spec in specs], [False, True])


if __name__ == "__main__":
    unittest.main()
