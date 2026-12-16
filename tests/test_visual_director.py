import json
import tempfile
import unittest
from pathlib import Path

from mysterymind.models import Scene
from mysterymind.native_visuals import Caption
from mysterymind.visual_director import build_visual_plan, write_visual_plan


class VisualDirectorTests(unittest.TestCase):
    def test_plan_follows_narration_and_has_scene_specific_motion(self):
        scenes = [
            Scene("Hook", "Why is the river moving north?", "satellite river map", "river map", ["S1"], 0, 2),
            Scene("Evidence", "The warm current carries heat.", "ocean current footage", "ocean current", ["S2"], 2, 4),
        ]
        captions = [Caption(0, 2, "Why is the river moving north?"), Caption(2, 4, "The warm current carries heat.")]
        shots = build_visual_plan(scenes, captions)
        self.assertEqual([shot.shot_type for shot in shots], ["map", "flow"])
        self.assertEqual([shot.motion for shot in shots], ["map_pan_and_route_draw", "left_to_right_flow"])
        self.assertEqual([shot.source_ids for shot in shots], [("S1",), ("S2",)])

    def test_plan_is_reviewable_json(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "visual-plan.json"
            write_visual_plan(path, [])
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"version": 1, "shots": []})


if __name__ == "__main__":
    unittest.main()
