from __future__ import annotations

import json
import io
import asyncio
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from mysterymind.config import Settings
from mysterymind.db import Database
from mysterymind.dashboard import create_app
from mysterymind.models import Episode, Scene, Source, Topic
from mysterymind.llm import OllamaClient
from mysterymind.publishing import publish_configuration
from mysterymind.pipeline import Pipeline
from mysterymind.quality import QualityCheck
from mysterymind.script_generation import ScriptGenerator, _topic_source_overlap
from mysterymind.topics import TopicSelector, today_key
from mysterymind.tts import piper_command
from mysterymind.utils import normalize_key, retry_call, word_count
from mysterymind.youtube_upload import next_publish_at
from mysterymind.stock_assets import PexelsClient
from mysterymind.pipeline import _valid_video_file

ROOT = Path(__file__).resolve().parent.parent


def fixture_sources() -> list[Source]:
    return [
        Source("S1", "A scholarly paper about a test topic", "https://doi.org/10.5555/mysterymind.test", "Example Journal", "2026-12-02T00:00:00+00:00", "scholarly", "A detailed abstract about the topic and its known evidence."),
        Source("S2", "NASA source record", "https://www.nasa.gov/example", "NASA", "2026-12-02T00:00:00+00:00", "institutional", "An institutional record with context for this topic."),
        Source("S3", "Background encyclopedia entry", "https://en.wikipedia.org/wiki/Example", "Wikipedia contributors", "2026-12-02T00:00:00+00:00", "encyclopedia", "Additional background context."),
    ]


def fixture_episode() -> Episode:
    text = " ".join(["Researchers compare carefully recorded observations with available evidence and explain which conclusions remain uncertain."] * 7)
    scenes = [Scene(f"Chapter {i + 1}", text, "Abstract original scientific graphic", "test topic", ["S1", "S2"]) for i in range(8)]
    script = "\n\n".join(scene.narration for scene in scenes)
    claims = [{"claim": f"A source-supported example claim number {i}.", "source_ids": ["S1", "S2"], "certainty": "qualified", "audit_status": "supported", "audit_source_ids": ["S1", "S2"], "audit_note": "Mock audit confirms reference coverage."} for i in range(1, 9)]
    return Episode("A Carefully Sourced Test Documentary", "An educational test episode with references.", ["science", "education", "documentary", "research", "explainer"], "27", script, scenes, claims, ["The available metadata does not settle every interpretation."])


def make_settings(temp_root: Path, **changes) -> Settings:
    base = Settings.load(root=temp_root)
    defaults = {
        "root": temp_root,
        "data_dir": temp_root / "data",
        "output_dir": temp_root / "output",
        "log_dir": temp_root / "logs",
        "db_path": temp_root / "data" / "state.sqlite3",
        "topics_file": ROOT / "config" / "topics.json",
        "google_client_secrets_file": temp_root / "secrets" / "client_secret.json",
        "google_token_file": temp_root / "secrets" / "token.json",
        "piper_model_path": temp_root / "voices" / "voice.onnx",
        "piper_model_card_path": temp_root / "voices" / "MODEL_CARD.md",
    }
    return replace(base, **(defaults | changes))


class CoreTests(unittest.TestCase):
    def test_editorial_render_style_is_a_selectable_setting(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict("os.environ", {"VIDEO_RENDER_STYLE": "editorial"}):
            self.assertEqual(Settings.load(root=Path(temp)).video_render_style, "editorial")

    def test_editorial_with_shorts_preserves_both_renderer_features(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict("os.environ", {"VIDEO_RENDER_STYLE": "editorial_with_shorts"}):
            settings = make_settings(Path(temp), video_render_style="editorial_with_shorts")
            renderer = Pipeline(settings, Database(settings.db_path)).renderer
            self.assertTrue(renderer.editorial_enabled)
            self.assertTrue(renderer.stickman_enabled)

    def test_coded_editorial_uses_stock_free_renderer(self):
        with tempfile.TemporaryDirectory() as temp:
            settings = make_settings(Path(temp), video_render_style="coded_editorial")
            renderer = Pipeline(settings, Database(settings.db_path)).renderer
            self.assertEqual(renderer.__class__.__name__, "CodedEditorialRenderer")

    def test_animated_2d_uses_the_svg_narration_aligned_renderer(self):
        with tempfile.TemporaryDirectory() as temp:
            settings = make_settings(Path(temp), video_render_style="animated_2d")
            renderer = Pipeline(settings, Database(settings.db_path)).renderer
            self.assertEqual(renderer.__class__.__name__, "SVGDocumentaryRenderer")

    def test_dynamic_documentary_uses_the_scene_graph_renderer(self):
        with tempfile.TemporaryDirectory() as temp:
            settings = make_settings(Path(temp), video_render_style="dynamic_documentary")
            renderer = Pipeline(settings, Database(settings.db_path)).renderer
            self.assertEqual(renderer.__class__.__name__, "DynamicDocumentaryRenderer")

    def test_cartoon_documentary_uses_the_pillow_scene_renderer(self):
        with tempfile.TemporaryDirectory() as temp:
            settings = make_settings(Path(temp), video_render_style="cartoon_documentary")
            renderer = Pipeline(settings, Database(settings.db_path)).renderer
            self.assertEqual(renderer.__class__.__name__, "CartoonDocumentaryRenderer")

    def test_auto_pexels_fills_only_unassigned_scenes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            existing = root / "pixabay.mp4"
            existing.write_bytes(b"existing")
            settings = make_settings(root, stock_provider="auto", pexels_api_key="configured")
            scenes = [
                Scene("Already sourced", "Narration", "Visual", "query", ["S1"], asset_path=str(existing)),
                Scene("Gap", "Narration", "Visual", "query", ["S1"]),
            ]
            client = PexelsClient(settings)
            def fake_fetch(query, output):
                output.write_bytes(b"downloaded")
                return {
                    "local_path": str(output), "source_url": "https://www.pexels.com/video/example/",
                    "asset_url": "https://videos.pexels.com/video-files/example.mp4",
                    "photographer": "Example", "photographer_url": "https://www.pexels.com/@example",
                    "duration_seconds": 8, "license_url": "https://www.pexels.com/license/",
                }
            client._fetch_one = fake_fetch
            manifest = client.fetch(scenes, root)
            self.assertEqual(len(manifest), 1)
            self.assertEqual(scenes[0].asset_path, str(existing))
            self.assertTrue(Path(scenes[1].asset_path).is_file())

    def test_trend_script_failure_uses_a_safe_bank_fallback_in_dry_run(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            settings = make_settings(root)
            db = Database(settings.db_path)
            pipeline = Pipeline(settings, db)
            trend_job, _ = db.create_job(
                job_id="trend-failed", day_key=today_key(settings.timezone), topic="Trend", topic_key="trend",
                category="science", origin="google_trends",
            )
            with patch.object(pipeline, "run_job", side_effect=lambda job_id, **kwargs: (_ for _ in ()).throw(RuntimeError("evidence audit failed")) if job_id == "trend-failed" else {"id": job_id, "status": "completed_dry_run"}):
                result = pipeline.run_daily(dry_run=True, auto_publish=False)
            self.assertEqual(result["job"]["status"], "completed_dry_run")
            self.assertEqual(result["fallback_from"], "trend-failed")

    def test_dashboard_filters_detailed_logs_for_selected_job(self):
        with tempfile.TemporaryDirectory() as temp:
            settings = make_settings(Path(temp))
            settings.ensure_dirs()
            log_path = settings.log_dir / "mysterymind.log"
            log_path.write_text("\n".join([
                json.dumps({"job_id": "wanted", "stage": "script", "event": "script_attempt_rejected"}),
                json.dumps({"job_id": "other", "stage": "render", "event": "stage_started"}),
            ]) + "\n", encoding="utf-8")
            app = create_app(settings, Database(settings.db_path))
            log_route = next(route.endpoint for route in app.routes if getattr(route, "path", None) == "/api/logs")
            index_route = next(route.endpoint for route in app.routes if getattr(route, "path", None) == "/")
            entries = asyncio.run(log_route(job_id="wanted", limit=100))
            page = asyncio.run(index_route())
            self.assertEqual([entry["job_id"] for entry in entries], ["wanted"])
            self.assertIn("Live job progress and detailed logs", page.body.decode("utf-8"))
            self.assertIn("get('job_id')", page.body.decode("utf-8"))

    def test_ollama_json_request_disables_thinking_at_top_level(self):
        with tempfile.TemporaryDirectory() as temp:
            client = OllamaClient(make_settings(Path(temp)))
            response = io.BytesIO((
                json.dumps({"response": "{\"ok\":", "done": False}) + "\n" +
                json.dumps({"response": "true}", "done": True, "eval_count": 4, "prompt_eval_count": 12}) + "\n"
            ).encode("utf-8"))
            with patch.object(client, "ensure_model"), patch("mysterymind.llm.urllib.request.urlopen", return_value=response) as open_url:
                self.assertEqual(client.generate_json("Return JSON"), {"ok": True})
            request = open_url.call_args.args[0]
            payload = json.loads(request.data.decode("utf-8"))
            self.assertIs(payload["think"], False)
            self.assertIs(payload["stream"], True)
            self.assertNotIn("think", payload["options"])

    def test_piper_command_finds_project_venv_without_activation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            executable = root / ".venv" / "bin" / "piper"
            executable.parent.mkdir(parents=True)
            executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            executable.chmod(0o700)
            command = piper_command(type("Config", (), {"piper_bin": "piper", "root": root})())
            self.assertEqual(command[0], str(executable))

    def test_concatenate_wav_overwrites_a_previous_retry_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.wav"
            output = root / "narration-raw.wav"
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.2", "-c:a", "pcm_s16le", str(source)], check=True)
            output.write_bytes(b"old retry output")
            from mysterymind.tts import concatenate_wav
            concatenate_wav([source], output)
            self.assertGreater(output.stat().st_size, 1000)

    def test_invalid_partial_video_is_not_reused(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "partial.mp4"
            path.write_bytes(b"partial mp4 without moov atom" * 500)
            self.assertFalse(_valid_video_file(path))

    def test_topic_key_normalizes_punctuation_and_case(self):
        self.assertEqual(normalize_key("Why Venus—Rotates!"), "why venus rotates")

    def test_topic_selector_prevents_repeats_and_balances_categories(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            settings = make_settings(root)
            db = Database(settings.db_path)
            first = TopicSelector(settings, db).choose()
            db.create_job(job_id="one", day_key="2026-12-01", topic=first.title, topic_key=normalize_key(first.title), category=first.category, origin=first.source)
            second = TopicSelector(settings, db).choose()
            self.assertNotEqual(normalize_key(first.title), normalize_key(second.title))
            self.assertNotEqual(first.category, second.category)
            self.assertNotEqual(first.title, second.title)

    def test_upload_publishing_defaults_are_off(self):
        with tempfile.TemporaryDirectory() as temp:
            settings = make_settings(Path(temp))
            db = Database(settings.db_path)
            configuration = publish_configuration(settings, db)
            self.assertFalse(configuration["effective_enabled"])
            self.assertFalse(settings.youtube_upload_enabled)

    def test_next_publish_at_uses_ist_and_never_returns_past_time(self):
        morning = datetime(2026, 12, 2, 7, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        result = next_publish_at("Asia/Kolkata", "08:00", now=morning)
        scheduled = datetime.fromisoformat(result.replace("Z", "+00:00")).astimezone(ZoneInfo("Asia/Kolkata"))
        self.assertEqual((scheduled.hour, scheduled.minute), (8, 0))
        after = datetime(2026, 12, 2, 8, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        next_day = datetime.fromisoformat(next_publish_at("Asia/Kolkata", "08:00", now=after).replace("Z", "+00:00")).astimezone(ZoneInfo("Asia/Kolkata"))
        self.assertEqual(next_day.date().isoformat(), "2026-12-03")

    def test_retry_call_exponentially_backs_off(self):
        waits = []
        attempts = {"count": 0}

        def operation():
            attempts["count"] += 1
            if attempts["count"] < 3:
                raise ConnectionError("temporary")
            return "ok"

        result = retry_call(operation, attempts=3, base_seconds=0.5, sleep=waits.append)
        self.assertEqual(result, "ok")
        self.assertEqual(waits, [0.5, 1.0])

    def test_quota_guard_reserves_atomically(self):
        with tempfile.TemporaryDirectory() as temp:
            settings = make_settings(Path(temp))
            db = Database(settings.db_path)
            self.assertEqual(db.reserve_upload_call("2026-12-02", 2), 1)
            self.assertEqual(db.reserve_upload_call("2026-12-02", 2), 2)
            with self.assertRaises(RuntimeError):
                db.reserve_upload_call("2026-12-02", 2)

    def test_script_generator_requires_source_backed_claims_and_audit(self):
        episode = fixture_episode()

        class FakeLLM:
            def __init__(self):
                self.calls = 0

            def generate_json(self, prompt, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    return {
                        "title": episode.title,
                        "description": "A test documentary.",
                        "tags": episode.tags,
                        "narration_segments": [
                            {"heading": scene.heading, "text": scene.narration, "visual_prompt": scene.visual_prompt, "search_terms": "test topic", "source_ids": scene.source_ids}
                            for scene in episode.scenes
                        ],
                        "claims": [{"claim": c["claim"], "source_ids": c["source_ids"], "certainty": c["certainty"]} for c in episode.claims],
                        "uncertainty_notes": episode.uncertainty_notes,
                    }
                return {"checks": [{"id": f"C{i}", "status": "supported", "source_ids": ["S1", "S2"], "reason": "Evidence snippets support the qualified statement."} for i in range(1, 9)]}

        client = FakeLLM()
        generated = ScriptGenerator(client).generate(Topic("A careful test topic", "Science"), fixture_sources())
        self.assertTrue(750 <= word_count(generated.script) <= 900)
        self.assertEqual(client.calls, 2)
        self.assertTrue(all(claim.get("audit_status") == "supported" for claim in generated.claims))

    def test_google_trend_preflight_requires_topic_terms_in_source_metadata(self):
        topic = Topic("The story behind FA Cup draw: why it matters now", "Sports", "google_trends")
        unrelated = [
            Source("S1", "A study of coral bleaching", "https://example.com/1", "Example", "2026-12-08T00:00:00+00:00", "scholarly", "Evidence about ocean heat stress."),
            Source("S2", "A history of railway signals", "https://example.com/2", "Example", "2026-12-08T00:00:00+00:00", "institutional", "Background on railway safety systems."),
        ]
        self.assertEqual(_topic_source_overlap(topic, unrelated)[0], 0)

        supported = [
            Source("S1", "FA Cup draw explained", "https://example.com/1", "Example", "2026-12-08T00:00:00+00:00", "institutional", "The FA Cup draw determines the next round pairings and matters for clubs."),
            Source("S2", "Why the FA Cup draw matters", "https://example.com/2", "Example", "2026-12-08T00:00:00+00:00", "scholarly", "This report describes the FA Cup draw and its competition context."),
        ]
        count, matched = _topic_source_overlap(topic, supported)
        self.assertGreaterEqual(count, 2)
        self.assertIn("cup", matched)

    def test_scheduler_quota_day_is_pacific_local(self):
        from mysterymind.quality import pacific_date
        self.assertRegex(pacific_date(), r"^\d{4}-\d{2}-\d{2}$")


if __name__ == "__main__":
    unittest.main()
