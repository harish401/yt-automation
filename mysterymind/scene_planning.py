from __future__ import annotations

from .models import Episode, Scene


class ScenePlanner:
    """Normalize scene plans emitted with the script and attach measured audio timing."""

    @staticmethod
    def set_timings(scenes: list[Scene], durations: list[float]) -> list[Scene]:
        if len(scenes) != len(durations) or not scenes:
            raise ValueError("each scene requires one measured narration duration")
        current = 0.0
        for scene, duration in zip(scenes, durations):
            if duration <= 0:
                raise ValueError("scene duration must be positive")
            scene.start = current
            current += duration
            scene.end = current
        return scenes

    @staticmethod
    def words_for_episode(episode: Episode) -> int:
        return sum(len(scene.narration.split()) for scene in episode.scenes)
