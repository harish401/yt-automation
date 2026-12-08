from __future__ import annotations

import re
from pathlib import Path

from .models import Scene


def _timestamp(seconds: float) -> str:
    millis = max(0, round(seconds * 1000))
    hours, remain = divmod(millis, 3_600_000)
    minutes, remain = divmod(remain, 60_000)
    whole, ms = divmod(remain, 1000)
    return f"{hours:02}:{minutes:02}:{whole:02},{ms:03}"


def _chunks(text: str, max_words: int = 3, max_chars: int = 22) -> list[str]:
    words = re.findall(r"\S+", text)
    chunks = []
    while words:
        take = min(max_words, len(words))
        while take > 1 and len(" ".join(words[:take])) > max_chars:
            take -= 1
        if len(words) > take:
            for offset in range(take, max(0, take - 3), -1):
                if words[offset - 1][-1:] in ".!?;,:":
                    take = offset
                    break
        chunks.append(" ".join(words[:take]))
        words = words[take:]
    return chunks


def build_srt(scenes: list[Scene], output: Path) -> None:
    lines: list[str] = []
    cue = 1
    for scene in scenes:
        pieces = _chunks(scene.narration)
        weights = [max(1, len(piece.split())) for piece in pieces]
        total = sum(weights)
        span = scene.end - scene.start
        cursor = scene.start
        for piece, weight in zip(pieces, weights):
            length = span * weight / total
            start, end = cursor, cursor + length
            lines += [str(cue), f"{_timestamp(start)} --> {_timestamp(end)}", piece, ""]
            cursor, cue = end, cue + 1
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines), encoding="utf-8")
    output.chmod(0o600)
