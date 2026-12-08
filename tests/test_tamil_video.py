from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mysterymind.config import Settings
from mysterymind.tamil_video import CheckpointStore, TamilVideoConfig, TamilVideoJob
from mysterymind.semantic_scene_planner import SemanticScenePlanner
from mysterymind.dynamic_asset_resolver import DynamicAssetResolver


class TamilVideoTests(unittest.TestCase):
    def test_checkpoint_round_trip_is_unicode_safe(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "checkpoint.json"
            store = CheckpointStore(path)
            store.write({"stage": "script", "title": "தமிழ் அறிவியல்", "completed": {}})
            payload = store.read()
            self.assertEqual(payload["title"], "தமிழ் அறிவியல்")
            self.assertEqual(payload["stage"], "script")

    def test_scene_schema_preserves_english_visual_prompt(self):
        scenes = TamilVideoJob._scenes({"scenes": [{"heading": "கேள்வி", "narration": "இது ஒரு சோதனை.", "visual_prompt": "moving rocket and stars"}]})
        self.assertEqual(len(scenes), 1)
        self.assertEqual(scenes[0].visual_prompt, "moving rocket and stars")

    def test_tamil_visual_prompt_resolves_concrete_assets(self):
        scenes = TamilVideoJob._scenes({"scenes": [{"heading": "இணையம்", "narration": "இணையம் மற்றும் தொலைபேசி.", "visual_prompt": "தொலைபேசி மற்றும் இணையம்"}]})
        plan = SemanticScenePlanner().plan(scenes)[0]
        resolved = DynamicAssetResolver().resolve(plan, scenes[0])
        self.assertEqual(plan.environment, "digital communication studio")
        self.assertTrue(all(item.resolved_asset for item in resolved))

    def test_budget_guard_marks_resume_without_keepalive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            settings = Settings.load(root=root)
            settings = settings.__class__(**{**settings.__dict__, "output_dir": root / "output", "data_dir": root / "data", "log_dir": root / "logs", "db_path": root / "data" / "db.sqlite3"})
            job = TamilVideoJob(settings, "budget-test", config=TamilVideoConfig(max_runtime_minutes=5))
            state = {"stage": "tts", "completed": {}}
            with patch("mysterymind.tamil_video.time.monotonic", return_value=100.0):
                paused = job._budget_guard(99.0, state)
            self.assertTrue(paused)
            self.assertEqual(job.checkpoint.read()["status"], "paused_for_budget")
            self.assertTrue(job.checkpoint.read()["resume_required"])

    def test_english_piper_model_is_rejected_for_tamil(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = root / "voice.onnx"
            model.write_bytes(b"placeholder")
            (root / "voice.onnx.json").write_text('{"language":{"code":"en_US","name_english":"English"}}', encoding="utf-8")
            settings = Settings.load(root=root)
            settings = settings.__class__(**{**settings.__dict__, "output_dir": root / "output", "data_dir": root / "data", "log_dir": root / "logs", "db_path": root / "data" / "db.sqlite3", "piper_model_path": model})
            job = TamilVideoJob(settings, "voice-test")
            with self.assertRaisesRegex(RuntimeError, "not Tamil"):
                job._require_tamil_voice()

    def test_visual_backend_does_not_silently_fallback_to_vectors(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            settings = Settings.load(root=root)
            settings = settings.__class__(**{**settings.__dict__, "output_dir": root / "output", "data_dir": root / "data", "log_dir": root / "logs", "db_path": root / "data" / "db.sqlite3"})
            job = TamilVideoJob(settings, "visual-test", config=TamilVideoConfig(visual_backend="auto", allow_vector_fallback=False))
            with self.assertRaisesRegex(RuntimeError, "requires ComfyUI, LTX API"):
                job._visuals([], Path("/missing/audio.wav"), Path("/missing/captions.srt"))

    def test_insufficient_funds_checkpoint_does_not_auto_retry(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            settings = Settings.load(root=root)
            settings = settings.__class__(**{**settings.__dict__, "output_dir": root / "output", "data_dir": root / "data", "log_dir": root / "logs", "db_path": root / "data" / "db.sqlite3"})
            job = TamilVideoJob(settings, "funds-test")
            job.checkpoint.write({"status": "failed", "error": "LTX video job failed: insufficient_funds_error", "completed": {}})
            with self.assertRaisesRegex(RuntimeError, "add LTX credits"):
                job.run(resume=True)

    def test_hybrid_query_maps_tamil_metadata_to_stock_terms(self):
        scenes = TamilVideoJob._scenes({"scenes": [{"heading": "இணையம்", "narration": "தொலைபேசி மற்றும் இணையம்.", "visual_prompt": "தொலைபேசி", "search_terms": ["இணையம்"]}]})
        self.assertIn("internet technology", TamilVideoJob._stock_query(scenes[0]))
        self.assertIn("smartphone communication", TamilVideoJob._stock_query(scenes[0]))

    def test_hybrid_refuses_missing_stock_instead_of_using_vectors(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            settings = Settings.load(root=root)
            settings = settings.__class__(**{**settings.__dict__, "output_dir": root / "output", "data_dir": root / "data", "log_dir": root / "logs", "db_path": root / "data" / "db.sqlite3"})
            job = TamilVideoJob(settings, "hybrid-test", config=TamilVideoConfig(visual_backend="hybrid"))
            scenes = TamilVideoJob._scenes({"scenes": [{"heading": "காட்சி", "narration": "சோதனை.", "visual_prompt": "மக்கள்"}]})
            with self.assertRaisesRegex(RuntimeError, "no licensed stock video"):
                job._hybrid_visuals(scenes, Path("/missing/audio.wav"), Path("/missing/captions.srt"))


if __name__ == "__main__":
    unittest.main()
