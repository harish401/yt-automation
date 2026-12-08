from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlparse

from .config import Settings
from .models import Source, Topic


logger = logging.getLogger("mysterymind.trends")
_UA = "MysteryMindAI/0.1 (daily trend research)"
_TRUSTED_NEWS = {
    "abcnews.go.com", "apnews.com", "bbc.com", "bbc.co.uk", "cbsnews.com", "cnbc.com",
    "edition.cnn.com", "ft.com", "nytimes.com", "reuters.com", "theguardian.com", "time.com",
    "usatoday.com", "washingtonpost.com", "wsj.com",
}
_CATEGORY_HINTS = {
    "Business and economics": ("berkshire", "buffett", "invest", "stock", "market", "business", "econom", "company", "bank", "ceo", "billion", "finance", "trade"),
    "AI and technology": ("ai", "artificial intelligence", "technology", "chip", "robot", "software", "cyber", "phone", "spacecraft", "satellite"),
    "Science and mysteries": ("science", "space", "nasa", "planet", "research", "discovery", "climate", "meteor", "asteroid"),
    "History": ("history", "anniversary", "historic", "legacy", "centenary"),
    "Nature": ("wildlife", "animal", "earthquake", "storm", "flood", "volcano", "nature"),
    "Geography": ("country", "city", "region", "river", "mountain", "island"),
}
_SPORTS_HINTS = (" vs ", " vs.", "match", "score", "fixture", "league", "tournament", "cricket", "football", "nba", "nfl", "ipl")


@dataclass
class TrendStory:
    title: str
    url: str
    publisher: str
    snippet: str = ""


@dataclass
class TrendCandidate:
    title: str
    approximate_traffic: str
    traffic_score: int
    regions: list[str] = field(default_factory=list)
    stories: list[TrendStory] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class TrendSelection:
    topic: Topic
    candidate: TrendCandidate
    reason: str
    retrieved_at: str

    def to_dict(self) -> dict:
        return {
            "topic": self.topic.title,
            "category": self.topic.category,
            "source": "google_trends",
            "reason": self.reason,
            "retrieved_at": self.retrieved_at,
            "trend": self.candidate.to_dict(),
        }

    def sources(self) -> list[Source]:
        return [
            Source(
                source_id="",
                title=story.title,
                url=story.url,
                publisher=story.publisher,
                retrieved_at=self.retrieved_at,
                source_type="rss",
                summary=story.snippet or "Headline surfaced in the current Google Trends related-news feed. Consult the linked report for details.",
                attribution={
                    "discovery": "Google Trends related news",
                    "trend": self.candidate.title,
                    "regions": self.candidate.regions,
                    "approximate_traffic": self.candidate.approximate_traffic,
                },
            )
            for story in self.candidate.stories
        ]


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1]


def _text(parent: ET.Element, name: str) -> str:
    for child in parent.iter():
        if _local_name(child.tag) == name and child.text:
            return " ".join(child.text.split())
    return ""


def _traffic_score(value: str) -> int:
    match = re.search(r"([\d,.]+)\s*([KMB])?", value, re.I)
    if not match:
        return 0
    number = float(match.group(1).replace(",", ""))
    multiplier = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get((match.group(2) or "").upper(), 1)
    return int(number * multiplier)


def _publisher_for(url: str, fallback: str) -> str | None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not any(host == trusted or host.endswith("." + trusted) for trusted in _TRUSTED_NEWS):
        return None
    return fallback or host


class GoogleTrendsScout:
    """Read Google's public Trending Now RSS exports for configured regions."""

    def __init__(self, settings: Settings, *, timeout: float = 15):
        self.settings = settings
        self.timeout = timeout

    def discover(self) -> list[TrendCandidate]:
        merged: dict[str, TrendCandidate] = {}
        for region in self.settings.trend_regions:
            if not re.fullmatch(r"[A-Z]{2}", region):
                logger.warning("Ignoring invalid Google Trends region code", extra={"region": region})
                continue
            url = "https://trends.google.com/trending/rss?" + urllib.parse.urlencode({"geo": region})
            try:
                request = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "application/rss+xml, application/xml, text/xml"})
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    raw = response.read(4_000_000)
                root = ET.fromstring(raw)
            except (OSError, urllib.error.URLError, TimeoutError, ET.ParseError) as exc:
                logger.warning("Google Trends RSS unavailable", extra={"region": region, "error_type": type(exc).__name__})
                continue

            for item in (element for element in root.iter() if _local_name(element.tag) == "item"):
                title = _text(item, "title")
                if not title:
                    continue
                traffic = _text(item, "approx_traffic")
                key = re.sub(r"[^a-z0-9]+", " ", title.casefold()).strip()
                candidate = merged.get(key)
                if not candidate:
                    candidate = TrendCandidate(title=title[:180], approximate_traffic=traffic[:32], traffic_score=_traffic_score(traffic))
                    merged[key] = candidate
                candidate.regions.append(region)
                score = _traffic_score(traffic)
                if score > candidate.traffic_score:
                    candidate.traffic_score = score
                    candidate.approximate_traffic = traffic[:32]
                for entry in (element for element in item.iter() if _local_name(element.tag) == "news_item"):
                    story_url = _text(entry, "news_item_url")
                    source = _text(entry, "news_item_source")
                    publisher = _publisher_for(story_url, source)
                    story_title = _text(entry, "news_item_title")
                    if not publisher or not story_title or any(existing.url == story_url for existing in candidate.stories):
                        continue
                    candidate.stories.append(TrendStory(
                        title=story_title[:240], url=story_url,
                        publisher=publisher[:120], snippet=_text(entry, "news_item_snippet")[:1200],
                    ))

        candidates = list(merged.values())
        for candidate in candidates:
            candidate.regions = sorted(set(candidate.regions))
            candidate.stories = candidate.stories[:6]
        return sorted(candidates, key=lambda item: (len(item.regions), item.traffic_score, len(item.stories)), reverse=True)


class TrendTopicSelector:
    def __init__(self, llm, categories: list[str]):
        self.llm = llm
        self.categories = categories

    def choose(self, candidates: list[TrendCandidate]) -> TrendSelection | None:
        if not candidates:
            return None
        filtered = [candidate for candidate in candidates if not self._is_sports_result(candidate.title)]
        if not filtered:
            return None
        shortlist = filtered[:25]
        payload = [
            {
                "index": index,
                "trend": item.title,
                "approx_searches": item.approximate_traffic,
                "regions": item.regions,
                "related_headlines": [story.title for story in item.stories[:4]],
            }
            for index, item in enumerate(shortlist, 1)
        ]
        prompt = f"""Pick one current Google Trends item for a careful, story-led 5-7 minute English documentary, like a concise biography/business/history explainer. This feed compares configured countries, so favor a topic active in several regions, with explanatory depth and credible related headlines. Avoid sports scores/fixtures, weather alerts, gossip, rumors, and trends with unclear meaning. Use a factual educational angle; do not invent what happened. Keep the proposed topic tightly about the selected trend. Return JSON {{"index":1,"topic":"...","category":"...","reason":"..."}}. The category must be one of: {', '.join(self.categories)}. If none are suitable, return {{"index":0,"topic":"","category":"","reason":"no suitable trend"}}.\n\nCandidates:\n{json.dumps(payload, ensure_ascii=False)}"""
        try:
            result = self.llm.generate_json(prompt, temperature=0.1, num_predict=450, purpose="trend_topic_selection")
            index = int(result.get("index", 0))
            if index == 0:
                return None
            if not 1 <= index <= len(shortlist):
                return self._fallback(shortlist)
            title = " ".join(str(result.get("topic", "")).split())[:160]
            category = str(result.get("category", ""))
            if len(title) < 18 or category not in self.categories:
                return self._fallback(shortlist)
            return TrendSelection(
                topic=Topic(title=title, category=category, source="google_trends"),
                candidate=shortlist[index - 1],
                reason=" ".join(str(result.get("reason", "")).split())[:500],
                retrieved_at=datetime.now(timezone.utc).isoformat(),
            )
        except (OSError, RuntimeError, ValueError, TypeError, json.JSONDecodeError) as exc:
            logger.warning("Trend topic ranking failed; using deterministic ranking", extra={"error_type": type(exc).__name__})
            return self._fallback(shortlist)

    @staticmethod
    def _is_sports_result(title: str) -> bool:
        text = f" {title.casefold()} "
        return any(hint in text for hint in _SPORTS_HINTS)

    @staticmethod
    def _fallback(candidates: list[TrendCandidate]) -> TrendSelection | None:
        candidate = next((item for item in candidates if item.stories), None)
        if not candidate:
            return None
        text = candidate.title.casefold()
        category = next((name for name, hints in _CATEGORY_HINTS.items() if any(hint in text for hint in hints)), "History")
        topic_title = f"The story behind {candidate.title}: why it matters now"
        return TrendSelection(
            topic=Topic(title=topic_title[:160], category=category, source="google_trends"),
            candidate=candidate,
            reason="Top eligible current trend with related news coverage.",
            retrieved_at=datetime.now(timezone.utc).isoformat(),
        )


def candidates_from_snapshot(snapshot: dict) -> list[Source]:
    trend = snapshot.get("trend", {})
    stories = trend.get("stories", []) if isinstance(trend, dict) else []
    retrieved = str(snapshot.get("retrieved_at") or datetime.now(timezone.utc).isoformat())
    output = []
    for story in stories:
        if not isinstance(story, dict):
            continue
        url = str(story.get("url", ""))
        publisher = _publisher_for(url, str(story.get("publisher", "")))
        title = str(story.get("title", "")).strip()
        if not publisher or not title:
            continue
        output.append(Source(
            source_id="",
            title=title[:240],
            url=url,
            publisher=publisher[:120],
            retrieved_at=retrieved,
            source_type="rss",
            summary=str(story.get("snippet", ""))[:1200],
            attribution={
                "discovery": "Google Trends related news",
                "trend": str(trend.get("title", ""))[:180],
                "regions": trend.get("regions", []) if isinstance(trend.get("regions", []), list) else [],
                "approximate_traffic": str(trend.get("approximate_traffic", ""))[:32],
            },
        ))
    return output
