from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mysterymind.models import Scene
from mysterymind.rendering import FFmpegRenderer
from mysterymind.thumbnail import create_thumbnail
from mysterymind.native_visuals import Caption, caption_cards, scene_cards
from mysterymind.editorial_storyboard import storyboard_for_narration, storyboard_for_scenes
from mysterymind.svg_assets import build_svg_frame
from mysterymind.semantic_scene_planner import SemanticScenePlanner
from mysterymind.dynamic_scene_graph import SceneGraph
from mysterymind.dynamic_asset_resolver import DynamicAssetResolver
from mysterymind.dynamic_visual_qa import DynamicVisualQA


class EditorialPlanningTests(unittest.TestCase):
    def test_dynamic_planner_builds_distinct_train_and_investigation_objects(self):
        scenes = [
            Scene("Tunnel", "At midnight, a train entered a quiet railway tunnel.", "", "train railway tunnel", ["S1"], start=0, end=7),
            Scene("Investigation", "Investigators discovered that millions had disappeared.", "", "documents money investigation", ["S1"], start=7, end=14),
        ]
        plans = SemanticScenePlanner().plan(scenes)
        self.assertIn("train", {obj["asset"] for obj in plans[0].objects})
        self.assertIn("tunnel", {obj["asset"] for obj in plans[0].objects})
        self.assertIn("documents", {obj["asset"] for obj in plans[1].objects})
        self.assertNotEqual(plans[0].environment, plans[1].environment)
        self.assertTrue(all(plan.animation_events for plan in plans))

    def test_dynamic_planner_fallback_maps_space_narration_to_space_assets(self):
        scene = Scene("Roman telescope", "NASA's space telescope studies distant galaxies.", "", "NASA telescope galaxy", ["S1"], start=0, end=8)
        plan = SemanticScenePlanner().plan([scene])[0]
        self.assertIn("telescope", {obj["asset"] for obj in plan.objects})
        self.assertIn("galaxy", {obj["asset"] for obj in plan.objects})

    def test_dynamic_scene_graph_interpolates_object_motion(self):
        scene = Scene("Train", "A train travels through a tunnel.", "", "train tunnel", ["S1"], start=0, end=6)
        plan = SemanticScenePlanner().plan([scene])[0]
        graph = SceneGraph.from_plan(plan)
        train = next(item for item in graph.objects if item.asset == "train")
        self.assertNotEqual(train.state_at(0).x, train.state_at(3).x)
        self.assertGreaterEqual(len(graph.objects), 2)

    def test_dynamic_asset_resolver_reports_meaningful_fallbacks(self):
        scene = Scene("Unknown", "A rare object appears.", "", "rare object", ["S1"], start=0, end=4)
        plan = SemanticScenePlanner().plan([scene])[0]
        assets = DynamicAssetResolver(allow_stock=False).resolve(plan, scene)
        self.assertTrue(assets)
        self.assertTrue(any(asset.source == "unresolved" for asset in assets))
        self.assertFalse(any(asset.resolved_asset == "documentary_board" for asset in assets))

    def test_dynamic_visual_qa_reports_scene_metadata(self):
        scene = Scene("Train", "A train travels through a tunnel.", "", "train tunnel", ["S1"], start=0, end=4)
        plan = SemanticScenePlanner().plan([scene])[0]
        assets = DynamicAssetResolver(allow_stock=False).resolve(plan, scene)
        report = DynamicVisualQA().inspect([plan], [assets])
        self.assertIn("scenes", report)
        self.assertEqual(report["scenes"][0]["scene_id"], 1)
    def test_svg_frame_smoke_renders_topic_specific_vector_content(self):
        import cairosvg
        svg = build_svg_frame(
            kind="lightning", title="Storm", voice_text="A lightning bolt heats air", caption="heats air",
            category="Science", progress=0.5, clock=1.0,
        )
        png = cairosvg.svg2png(bytestring=svg.encode("utf-8"), output_width=320, output_height=180)
        self.assertGreater(len(png), 1000)
        self.assertIn("LIGHTNING", svg)

    def test_storyboard_maps_script_beats_to_motion_visual_types(self):
        scenes = [
            Scene("The question", "Imagine a mystery.", "", "", ["S1"]),
            Scene("The comparison", "Company A returned 19.7% versus 10.5%.", "", "", ["S1"]),
            Scene("The process", "Here is how the system works in three steps.", "", "", ["S1"]),
            Scene("The takeaway", "The final lesson is patience.", "", "", ["S1"]),
        ]
        self.assertEqual([beat.kind for beat in storyboard_for_scenes(scenes)], ["hook", "comparison", "process", "takeaway"])

    def test_narration_storyboard_changes_visuals_at_spoken_sentence_boundaries(self):
        scenes = [
            Scene("Ocean currents", "Warm water moves heat around the planet. Cold water sinks and returns nutrients.", "Animated ocean circulation", "ocean current", ["S1"], start=0, end=8),
        ]
        captions = [
            Caption(0, 2.8, "Warm water moves heat around the planet."),
            Caption(2.8, 5.2, "Cold water sinks and returns nutrients."),
        ]
        beats = storyboard_for_narration(scenes, captions)
        self.assertEqual(len(beats), 2)
        self.assertEqual((beats[0].start, beats[0].end), (0, 2.8))
        self.assertEqual((beats[1].start, beats[1].end), (2.8, 5.2))
        self.assertEqual([beat.voice_text for beat in beats], [cue.text for cue in captions])

    def test_narration_visual_kind_follows_topic_words(self):
        scene = Scene("Ocean", "Warm water moves heat. Cold water sinks.", "", "", ["S1"], start=0, end=4)
        captions = [Caption(0, 2, "Warm water moves heat."), Caption(2, 4, "Cold water sinks.")]
        self.assertEqual([beat.kind for beat in storyboard_for_narration([scene], captions)], ["flow", "sinking"])

    def test_science_storyboard_uses_lightning_specific_visual_primitives(self):
        scene = Scene("Lightning", "A lightning bolt heats air. The shockwave becomes thunder.", "", "", ["S1"], start=0, end=4)
        captions = [Caption(0, 2, "A lightning bolt heats air."), Caption(2, 4, "The shockwave becomes thunder.")]
        self.assertEqual([beat.kind for beat in storyboard_for_narration([scene], captions)], ["thermal", "shockwave"])

    def test_scene_mapping_selects_title_overlays_only_for_sourced_media(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            footage = root / "scene.mp4"
            footage.write_bytes(b"local media placeholder")
            scenes = [
                Scene("Illustration", "Fallback", "Graph", "finance", ["S1"]),
                Scene("Evidence", "Compare the result", "Stock ticker", "market return", ["S2"], asset_path=str(footage)),
            ]
            captured: list[dict] = []
            with patch("mysterymind.native_visuals.render_native_cards", side_effect=lambda cards, _work: captured.extend(cards)):
                scene_cards(scenes, "Business", root / "cards", style="editorial")
                caption_cards([Caption(0, 1, "Timed caption")], root / "cards", style="editorial")
            self.assertEqual([card["kind"] for card in captured], ["scene", "editorial_scene_overlay", "caption"])
            self.assertEqual([card["style"] for card in captured], ["editorial", "editorial", "editorial"])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg/ffprobe are optional in test environments")
class FFmpegSmokeTests(unittest.TestCase):
    def test_original_graphic_thumbnail_and_scene_render(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            audio = work / "audio.wav"
            made_audio = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:a", "pcm_s16le", str(audio)], capture_output=True, text=True)
            self.assertEqual(made_audio.returncode, 0, made_audio.stderr)
            captions = work / "captions.srt"
            captions.write_text("1\n00:00:00,000 --> 00:00:01,800\nA short visual rendering check.\n")
            scene = Scene("A source-aware chapter", "A short visual rendering check.", "Original blue educational card", "test", ["S1"], start=0, end=2)
            thumbnail = work / "thumbnail.jpg"
            create_thumbnail("An Example Documentary Thumbnail", thumbnail, work)
            self.assertGreater(thumbnail.stat().st_size, 1000)
            thumb_info = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", str(thumbnail)], capture_output=True, text=True, check=True)
            thumb_stream = json.loads(thumb_info.stdout)["streams"][0]
            self.assertEqual((thumb_stream["width"], thumb_stream["height"]), (1280, 720))
            output = work / "episode.mp4"
            FFmpegRenderer().render([scene], audio, captions, output, work, "Science and mysteries")
            info = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(output)], capture_output=True, text=True, check=True)
            payload = json.loads(info.stdout)
            video = next(stream for stream in payload["streams"] if stream["codec_type"] == "video")
            audio_stream = next(stream for stream in payload["streams"] if stream["codec_type"] == "audio")
            self.assertEqual((video["codec_name"], video["width"], video["height"]), ("h264", 1920, 1080))
            self.assertEqual(audio_stream["codec_name"], "aac")

    def test_editorial_overlay_renders_with_moving_footage_and_timed_captions(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            audio = work / "audio.wav"
            made_audio = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2.4", "-c:a", "pcm_s16le", str(audio)], capture_output=True, text=True)
            self.assertEqual(made_audio.returncode, 0, made_audio.stderr)
            footage = work / "footage.mp4"
            made_video = subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                "testsrc2=size=640x360:rate=30:duration=2.2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(footage),
            ], capture_output=True, text=True)
            self.assertEqual(made_video.returncode, 0, made_video.stderr)
            captions = work / "captions.srt"
            captions.write_text("1\n00:00:00,000 --> 00:00:01,000\nEvidence gets a clear caption.\n\n2\n00:00:01,000 --> 00:00:02,200\nThen the next thought appears.\n", encoding="utf-8")
            scene = Scene("Evidence, in context", "A short evidence segment.", "A chart", "finance", ["S1"], start=0, end=2.2, asset_path=str(footage))
            output = work / "editorial.mp4"
            FFmpegRenderer(editorial_enabled=True).render([scene], audio, captions, output, work, "Business and economics")
            info = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(output)], capture_output=True, text=True, check=True)
            payload = json.loads(info.stdout)
            video = next(stream for stream in payload["streams"] if stream["codec_type"] == "video")
            self.assertEqual((video["codec_name"], video["width"], video["height"]), ("h264", 1920, 1080))
            self.assertGreater(float(payload["format"]["duration"]), 2.0)


if __name__ == "__main__":
    unittest.main()
