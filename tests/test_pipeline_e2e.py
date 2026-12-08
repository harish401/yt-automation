from __future__ import annotations

import json
import shutil
import tempfile
import unittest
import uuid
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from mysterymind.config import Settings
from mysterymind.db import Database
from mysterymind.models import Source
from mysterymind.pipeline import Pipeline
from mysterymind.quality import QualityCheck
from mysterymind.utils import normalize_key

from test_core import ROOT, fixture_episode, fixture_sources, make_settings


class FakeResearcher:
    def search(self, topic, **kwargs):
        return fixture_sources()


class FakeGenerator:
    def generate(self, topic, sources, **kwargs):
        return fixture_episode()


class FakeTTS:
    def synthesize(self, scenes, work_dir, **kwargs):
        paths = []
        for index, _ in enumerate(scenes, 1):
            path = work_dir / "audio" / "scenes" / f"scene_{index:02}.wav"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"mock scene audio")
            paths.append(path)
        return paths, [45.0] * len(scenes)


class FakeStock:
    def fetch(self, scenes, job_dir):
        (job_dir / "assets.json").write_text('{"provider":"mock graphics","assets":[]}')
        return []


class FakeRenderer:
    def render(self, scenes, audio, captions, output, work_dir, category, **kwargs):
        output.write_bytes(b"M" * 180_000)


class FakeQuality:
    def check(self, job, episode, sources, video, audio, captions, thumbnail):
        return [QualityCheck("mock_all_gates", True, "Mock media quality gate passed in this integration test")]


class FakeUploader:
    def __init__(self):
        self.calls = []

    def upload(self, job_id, video, thumbnail, episode, *, schedule):
        self.calls.append({"job_id": job_id, "schedule": schedule})
        return "MOCK-VIDEO-ID"


class PipelineEndToEndTests(unittest.TestCase):
    def _build(self, temp_root: Path, *, publish_enabled=False):
        settings = make_settings(temp_root, youtube_upload_enabled=publish_enabled, auto_schedule_publish=publish_enabled, channel_confirmed=publish_enabled)
        settings.ensure_dirs()
        db = Database(settings.db_path)
        topic = "Mocked end-to-end documentary pipeline integration topic"
        job, created = db.create_job(job_id=str(uuid.uuid4()), day_key="2026-12-02", topic=topic, topic_key=normalize_key(topic), category="Science and mysteries", origin="test")
        self.assertTrue(created)
        uploader = FakeUploader()
        pipeline = Pipeline(
            settings, db,
            researcher=FakeResearcher(), script_generator=FakeGenerator(), tts=FakeTTS(), stock=FakeStock(),
            renderer=FakeRenderer(), quality_gate=FakeQuality(), thumbnail_fn=self._fake_thumbnail, uploader=uploader,
        )
        return settings, db, job, pipeline, uploader

    @staticmethod
    def _fake_thumbnail(title, output, work_dir):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"J" * 1500)

    def _patch_audio(self):
        def concat(paths, output):
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(b"W" * 1500)

        def adjust(source, output):
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(b"A" * 1500)
            return 360.0, 360.0, 1.0

        return patch("mysterymind.pipeline.concatenate_wav", concat), patch("mysterymind.pipeline.adjust_audio_length", adjust)

    def test_end_to_end_dry_run_never_calls_mock_youtube_upload(self):
        with tempfile.TemporaryDirectory() as temp:
            settings, db, job, pipeline, uploader = self._build(Path(temp))
            p1, p2 = self._patch_audio()
            with p1, p2:
                result = pipeline.run_job(job["id"], dry_run=True, auto_publish=True)
            self.assertEqual(result["status"], "completed_dry_run")
            self.assertEqual(uploader.calls, [])
            self.assertTrue(Path(result["output_path"]).is_file())
            quality = json.loads((Path(result["output_path"]).parent / "quality.json").read_text())
            self.assertTrue(quality["passed"])
            self.assertTrue((Path(result["output_path"]).parent / "captions.srt").is_file())

    def test_mock_upload_is_used_only_when_all_schedule_gates_are_true(self):
        with tempfile.TemporaryDirectory() as temp:
            settings, db, job, pipeline, uploader = self._build(Path(temp), publish_enabled=True)
            p1, p2 = self._patch_audio()
            with p1, p2:
                result = pipeline.run_job(job["id"], dry_run=False, auto_publish=True)
            self.assertEqual(result["status"], "scheduled")
            self.assertEqual(result["video_id"], "MOCK-VIDEO-ID")
            self.assertEqual(uploader.calls, [{"job_id": job["id"], "schedule": True}])


if __name__ == "__main__":
    unittest.main()
