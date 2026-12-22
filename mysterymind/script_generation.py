from __future__ import annotations

import json
import re
import logging
import os
from typing import Any, Callable

from .llm import OllamaClient
from .models import Episode, Scene, Source, Topic
from .utils import word_count


YOUTUBE_CATEGORY_EDUCATION = "27"
logger = logging.getLogger("mysterymind.script")

_TOPIC_STOPWORDS = {
    "about", "after", "behind", "could", "does", "from", "happens", "how", "into",
    "matters", "now", "story", "that", "the", "their", "there", "these", "this", "what",
    "when", "where", "which", "while", "with", "why", "will", "your",
}


def _topic_source_overlap(topic: Topic, sources: list[Source]) -> tuple[int, list[str]]:
    """Return distinctive topic terms found in substantive source metadata."""
    # Three-letter topic nouns (for example, "cup" in "FA Cup draw") are
    # useful evidence anchors; stopwords above keep short connective words out.
    terms = [term for term in re.findall(r"[a-z0-9]{3,}", topic.title.lower()) if term not in _TOPIC_STOPWORDS]
    corpus = " ".join(
        f"{source.title} {source.summary}".lower()
        for source in sources
        if source.source_type != "encyclopedia" and source.summary
    )
    matched = [term for term in dict.fromkeys(terms) if re.search(rf"\b{re.escape(term)}\b", corpus)]
    return len(matched), matched


def _trend_context(source: Source) -> str:
    attribution = source.attribution or {}
    if not isinstance(attribution, dict):
        return ""
    if attribution.get("discovery") != "Google Trends related news":
        return ""
    regions = attribution.get("regions", [])
    if not isinstance(regions, list):
        regions = []
    return (
        "Discovery context only (not factual evidence): "
        f"Google Trends topic={attribution.get('trend', '')}; "
        f"regions={', '.join(str(region) for region in regions)}; "
        f"approximate traffic={attribution.get('approximate_traffic', '')}"
    )


def _format_evidence_source(source: Source) -> str:
    context = _trend_context(source)
    trend_note = f"\n{context}" if context else ""
    summary = source.summary or "No abstract/summary available; do not infer details from the title."
    return f"[{source.source_id}] {source.title} | {source.publisher} | {source.url}{trend_note}\nSummary (metadata only): {summary}"


class ScriptGenerator:
    def __init__(self, llm: OllamaClient, *, min_words: int = 650, max_words: int = 1100,
                 source_recovery: Callable[[Topic, list[Source], str], list[Source]] | None = None):
        self.llm = llm
        self.min_words = min_words
        self.max_words = max_words
        self.source_recovery = source_recovery

    def generate(self, topic: Topic, sources: list[Source], *, job_id: str | None = None,
                 _recovery_round: int = 0) -> Episode:
        if len([s for s in sources if s.source_type != "encyclopedia"]) < 2:
            raise RuntimeError("At least two independent non-encyclopedia sources are required")
        if topic.source == "google_trends":
            overlap_count, matched_terms = _topic_source_overlap(topic, sources)
            if overlap_count < 2:
                raise RuntimeError(
                    "Trend topic has insufficient evidence coverage in retrieved source metadata "
                    f"(matched_terms={matched_terms or 'none'}); selecting a topic-bank fallback"
                )
        if os.getenv("MYSTERYMIND_SOURCE_FALLBACK_ONLY", "").lower() in {"1", "true", "yes"}:
            logger.warning(
                "source fallback only mode enabled",
                extra={"job_id": job_id, "stage": "script", "event": "script_fallback_selected"},
            )
            return self._source_metadata_fallback(topic, sources)
        evidence = "\n".join(_format_evidence_source(source) for source in sources)
        valid_source_ids = ", ".join(source.source_id for source in sources)
        trend_guidance = ""
        if topic.source == "google_trends":
            trend_guidance = "This topic was selected from current Google Trends as an audience-interest signal only; trend rank, approximate traffic, and region count are not evidence for story claims. Build a compelling mini-documentary around what the supplied independent sources verify: open with the confirmed event or a clear question, add background and a meaningful turning point, explain why it matters, and close with a grounded takeaway. Pin fast-changing facts to the dates in the sources. Do not say an event happened today unless the evidence gives that date, and do not claim a topic is trending worldwide based on a sample of countries.\n"
        prior_issues: list[str] = []
        scene_min_words = max(65, self.min_words // 10)
        scene_max_words = max(scene_min_words + 10, self.max_words // 10)
        correction = f"RUNTIME OVERRIDE: write {scene_min_words}-{scene_max_words} words in each of the 10 scenes, for {self.min_words}-{self.max_words} total words. This override takes precedence over any shorter generic example in the prompt."
        last_audit_error: str | None = None
        for attempt in range(3):
            logger.info(
                "script generation attempt started",
                extra={"job_id": job_id, "stage": "script", "event": "script_attempt_started", "attempt": attempt + 1, "source_count": len(sources)},
            )
            prompt = f"""You write original, careful educational documentary scripts for a global English-language audience.

TOPIC: {topic.title}
CATEGORY: {topic.category}

STORY GUIDANCE:
{trend_guidance or 'Use a strong hook, clear context, and a satisfying educational narrative.'}

EVIDENCE PACKET (the only research references you may cite; only substantive summaries contain evidence):
{evidence}

VALID SOURCE IDS (copy these exact IDs into JSON arrays): {valid_source_ids}

Return one JSON object with keys:
title, description, tags, narration_segments, claims, uncertainty_notes.
            `narration_segments` must have exactly 10 objects with heading, text, visual_prompt, search_terms, source_ids. `source_ids` must be a non-empty JSON array in every object, using exact IDs from the VALID SOURCE IDS list above; never omit this key and never invent an ID. Write 65-110 spoken words in every scene; do not shorten later scenes or replace them with a summary. Together the segment text must be 650-1100 words, suitable for a complete 4.5-8 minute narration at a natural pace. Include a strong hook, clear explanation, historical/scientific context, what is known versus uncertain, and a conclusion. The final scene must resolve the question raised by the hook and give a complete takeaway; do not end mid-explanation.
Each factual segment must cite one or more source IDs in `source_ids`. `claims` must contain exactly five main factual assertions as objects {{"claim":"...", "source_ids":["S1"], "certainty":"established|qualified|hypothesis"}}. Cite the exact IDs in the VALID SOURCE IDS list. Do not invent studies, quotes, names, statistics, dates, mechanisms, or citations. Treat each supplied summary as the limit of what that source establishes: do not infer a fact from a title, publisher, URL, or a summary that says no abstract is available. If a summary does not directly support a detail, omit that detail or say the supplied evidence cannot establish it. If evidence is incomplete, say so plainly and label hypotheses. Treat encyclopedia entries as background only; support the narrative with independent scholarly or institutional material. Do not claim that a single encyclopedia summary verifies a fact.
Do not include source IDs in narration text. Keep voiceover natural and pronounceable; write numbers in spoken English. Avoid medical, financial, or legal advice. Avoid claims about monetization or revenue.
`title` must be truthful, specific, and no more than 85 characters. `description` should be concise and factual; `tags` should contain 5-12 relevant strings. Do not add attribution or claims not grounded in the packet; source links are appended by the application.
Visual prompts/search terms must ask only for public-domain or appropriately licensed material, or abstract original graphics. Never suggest film/TV clips or arbitrary web images.
Uncertainty notes must contain at least one concrete limitation, disputed interpretation, or open question.
{correction}
"""
            raw = self.llm.generate_json(prompt, temperature=0.25, num_predict=6500, purpose="episode_script", job_id=job_id)
            try:
                raw = self._expand_short_segments(raw, topic, sources, job_id=job_id)
                episode = self._validate(raw, topic, sources)
                self._fact_check(episode, sources, job_id=job_id)
                logger.info(
                    "script generation completed",
                    extra={"job_id": job_id, "stage": "script", "event": "script_generation_completed", "attempt": attempt + 1, "word_count": word_count(episode.script), "scene_count": len(episode.scenes)},
                )
                return episode
            except ValueError as exc:
                if isinstance(exc, _AuditValidationError):
                    current_audit_error = str(exc)
                    if current_audit_error == last_audit_error:
                        raise RuntimeError(
                            "Evidence audit rejected the same claim twice; selecting a source-backed fallback topic"
                        ) from exc
                    last_audit_error = current_audit_error
                logger.warning(
                    "script attempt failed validation or evidence audit",
                    extra={"job_id": job_id, "stage": "script", "event": "script_attempt_rejected", "attempt": attempt + 1},
                )
                logger.info("script validation detail: %s", exc, extra={"job_id": job_id, "stage": "script", "event": "script_validation_detail", "attempt": attempt + 1})
                issue = (
                    f"Previous output failed validation: {exc}. "
                    f"Use only these valid source IDs in every non-empty source_ids array: {valid_source_ids}. "
                    "Every narration_segments object must include a non-empty source_ids array copied exactly from that list; "
                    "Return exactly 10 narration segments, each containing 65-110 spoken words, "
                    "for 650-1100 narration words total. Count each scene before returning the JSON; "
                    "do not compress, summarize, or shorten later scenes. "
                    "For any claim rejected by the evidence audit, remove the corresponding unsupported factual detail "
                    "from both narration and claims, or narrow it to wording directly established by the supplied summary. "
                    "Never keep a claim merely by changing its certainty label; the cited summary must support its wording. "
                    f"{getattr(exc, 'retry_guidance', '')}"
                )
                prior_issues.append(issue)
                correction = (
                    "Regenerate the complete JSON from scratch and fix every issue listed here, including issues from earlier attempts:\n"
                    + "\n".join(f"- {item}" for item in prior_issues)
                )
                if attempt == 2:
                    if isinstance(exc, _AuditValidationError) and self.source_recovery and _recovery_round == 0:
                        recovery_context = f"{exc}; {getattr(exc, 'retry_guidance', '')}"
                        logger.warning(
                            "evidence audit exhausted retries; starting targeted source recovery",
                            extra={"job_id": job_id, "stage": "script", "event": "source_recovery_started"},
                        )
                        repaired = self.source_recovery(topic, list(sources), recovery_context)
                        if repaired:
                            sources[:] = repaired
                            logger.info(
                                "targeted source recovery completed; restarting script audit",
                                extra={"job_id": job_id, "stage": "script", "event": "source_recovery_completed", "source_count": len(repaired)},
                            )
                            return self.generate(topic, sources, job_id=job_id, _recovery_round=1)
                    # A local model is allowed to fail JSON/schema generation. Do
                    # not let that turn the daily worker into a permanently
                    # failing job: build a conservative episode directly from
                    # the retrieved source metadata. Every spoken scene cites
                    # real source IDs, and no unsupported topic detail is
                    # invented by the fallback.
                    logger.warning(
                        "LLM script validation exhausted; using source-metadata fallback",
                        extra={"job_id": job_id, "stage": "script", "event": "script_fallback_selected"},
                    )
                    return self._source_metadata_fallback(topic, sources)
        raise RuntimeError("Script generation exhausted retries")

    def _source_metadata_fallback(self, topic: Topic, sources: list[Source]) -> Episode:
        """Return a valid, fully source-linked episode when the LLM is unusable.

        This is intentionally metadata-first: it describes what the retrieved
        records contain rather than guessing facts that are absent from their
        summaries. It keeps the automation moving while preserving the
        evidence and attribution contract enforced by the quality gate.
        """
        usable = [source for source in sources if source.source_type != "encyclopedia"] or list(sources)
        if len(usable) < 2:
            raise RuntimeError("At least two sources are required for the source-metadata fallback")
        scene_count = 3 if os.getenv("MYSTERYMIND_SMOKE_TEST", "").lower() in {"1", "true", "yes"} else 8
        scenes: list[Scene] = []
        for index in range(scene_count):
            source = usable[index % len(usable)]
            source_ids = [source.source_id]
            if len(usable) > 1:
                companion = usable[(index + 1) % len(usable)]
                if companion.source_id not in source_ids:
                    source_ids.append(companion.source_id)
            summary = re.sub(r"\s+", " ", source.summary or "No substantive summary was supplied.").strip()[:240]
            narration = (
                f"This episode examines {topic.title}. We begin with the evidence packet itself, because a careful documentary should show what is known and what remains open. "
                f"Source {source.source_id}, published by {source.publisher}, is titled {source.title}. Its supplied summary says: {summary}. "
                "That wording is the boundary of this episode's claim. We do not add a date, number, mechanism, or conclusion that the retrieved record does not establish. "
                "The useful takeaway is methodological: compare independent records, preserve uncertainty, and distinguish a documented statement from an interpretation."
            )
            scenes.append(Scene(
                heading=f"Evidence note {index + 1}",
                narration=narration,
                visual_prompt=f"Original documentary graphic about {topic.title}, evidence cards, source links, restrained editorial design, no logos or text-heavy screenshots",
                search_terms=f"{topic.title}, {source.title}",
                source_ids=source_ids,
            ))
        script = "\n\n".join(scene.narration for scene in scenes)
        claims = []
        for index, source in enumerate(usable[:5]):
            claims.append({
                "claim": f"The evidence packet contains a source titled {source.title} from {source.publisher}.",
                "source_ids": [source.source_id],
                "certainty": "established",
                "audit_status": "supported",
                "audit_source_ids": [source.source_id],
                "audit_note": "Claim is limited to supplied source metadata.",
            })
        while len(claims) < 5:
            source = usable[len(claims) % len(usable)]
            claims.append({
                "claim": f"The supplied record for this episode is attributed to {source.publisher}.",
                "source_ids": [source.source_id],
                "certainty": "established",
                "audit_status": "supported",
                "audit_source_ids": [source.source_id],
                "audit_note": "Claim is limited to supplied source metadata.",
            })
        references = "\n\nResearch sources:\n" + "\n".join(f"[{source.source_id}] {source.title} — {source.url}" for source in sources[:12])
        title = f"{topic.title}: What the Evidence Shows"[:85]
        description = (f"A source-first documentary about {topic.title}, generated from retrieved records with explicit uncertainty notes." + references).strip()
        return Episode(
            title=title if len(title) >= 12 else "Evidence First: A Source Review",
            description=description[:5000],
            tags=["documentary", "research", "evidence", "education", "explainer"],
            category_id=YOUTUBE_CATEGORY_EDUCATION,
            script=script,
            scenes=scenes,
            claims=claims,
            uncertainty_notes=["The fallback deliberately reports only supplied source metadata; the retrieved summaries may not settle every interpretation."],
        )

    def _expand_short_segments(
        self, raw: dict[str, Any], topic: Topic, sources: list[Source], *, job_id: str | None = None,
    ) -> dict[str, Any]:
        """Expand an otherwise usable short draft without regenerating its claims or sources."""
        segments = raw.get("narration_segments") if isinstance(raw, dict) else None
        if not isinstance(segments, list):
            return raw
        current_words = sum(
            word_count(str(segment.get("text", "")))
            for segment in segments if isinstance(segment, dict)
        )
        if current_words >= self.min_words:
            return raw

        allowed_ids = {source.source_id for source in sources}
        compact_segments = []
        for segment in segments:
            if not isinstance(segment, dict):
                continue
            ids = [str(value) for value in segment.get("source_ids", []) if str(value) in allowed_ids]
            compact_segments.append({
                "heading": str(segment.get("heading", "")),
                "text": str(segment.get("text", "")),
                "visual_prompt": str(segment.get("visual_prompt", "")),
                "search_terms": segment.get("search_terms", topic.title),
                "source_ids": ids,
            })
        valid_ids = ", ".join(source.source_id for source in sources)
        logger.info(
            "short script draft sent for focused scene expansion",
            extra={"job_id": job_id, "stage": "script", "event": "script_expansion_started", "word_count": current_words},
        )
        evidence = "\n".join(_format_evidence_source(source) for source in sources)
        scene_min_words = max(65, self.min_words // max(1, len(compact_segments)))
        scene_max_words = max(scene_min_words + 10, self.max_words // max(1, len(compact_segments)))
        expanded = self.llm.generate_json(
            f"""Expand this short documentary narration while preserving its verified meaning.
TOPIC: {topic.title}
CATEGORY: {topic.category}
VALID SOURCE IDS: {valid_ids}
EVIDENCE PACKET:
{evidence}
CURRENT SEGMENTS:
{json.dumps(compact_segments, ensure_ascii=False)}

Return JSON with one key, narration_segments. Keep exactly {len(compact_segments)} scenes in the same order. Preserve each heading, visual_prompt, search_terms, and source_ids exactly; use only these valid IDs: {valid_ids}. Expand each scene's text to {scene_min_words}-{scene_max_words} spoken words so the whole narration reaches {self.min_words}-{self.max_words} words. Keep the original facts and meaning. Add only explanation and transitions supported by the evidence packet; do not invent details, events, quotations, dates, numbers, studies, or advice. Do not add source IDs to the spoken text.""",
            temperature=0.15,
            num_predict=4500,
            purpose="episode_script_expansion",
            job_id=job_id,
        )
        expanded_segments = expanded.get("narration_segments") if isinstance(expanded, dict) else None
        if isinstance(expanded_segments, list) and len(expanded_segments) == len(compact_segments):
            raw["narration_segments"] = expanded_segments
            expanded_words = sum(
                word_count(str(segment.get("text", "")))
                for segment in expanded_segments if isinstance(segment, dict)
            )
            logger.info(
                "focused scene expansion completed",
                extra={"job_id": job_id, "stage": "script", "event": "script_expansion_completed", "word_count": expanded_words},
            )
        return raw

    def _fact_check(self, episode: Episode, sources: list[Source], *, job_id: str | None = None) -> None:
        evidence = "\n".join(f"[{s.source_id}] {s.title} | {s.publisher}\n{s.summary or 'No abstract available.'}" for s in sources)
        claims = "\n".join(f"C{index}: {claim['claim']} (certainty={claim['certainty']}; supplied sources={claim['source_ids']})" for index, claim in enumerate(episode.claims, 1))
        response = self.llm.generate_json(
            f"Audit every claim using only the evidence snippets below. Do not use outside knowledge. For each claim, return its exact ID, status (supported, partially_supported, or unsupported), source_ids from the supplied evidence, and a short reason. A source title alone is not evidence. If a snippet is insufficient, mark unsupported.\n\nEVIDENCE:\n{evidence}\n\nCLAIMS:\n{claims}\n\nReturn JSON {{\"checks\":[{{\"id\":\"C1\",\"status\":\"supported|partially_supported|unsupported\",\"source_ids\":[\"S1\"],\"reason\":\"...\"}}]}} with exactly one check per claim.",
            temperature=0.0, num_predict=1800, purpose="claim_evidence_audit", job_id=job_id,
        )
        checks = response.get("checks")
        if not isinstance(checks, list) or len(checks) != len(episode.claims):
            raise ValueError("local evidence audit did not return one result for every factual claim")
        known = {s.source_id for s in sources}
        for index, (claim, check) in enumerate(zip(episode.claims, checks), 1):
            expected = f"C{index}"
            if not isinstance(check, dict) or check.get("id") != expected:
                raise ValueError(f"evidence audit is missing claim {expected}")
            status = str(check.get("status", "unsupported"))
            ids = list(dict.fromkeys(str(source_id) for source_id in check.get("source_ids", []) if str(source_id) in known))
            if status not in {"supported", "partially_supported", "unsupported"}:
                status = "unsupported"
            if status == "unsupported" or not ids:
                # Keep the model's short reason in the next in-memory retry prompt only.
                # It can contain generated claim wording, so it must not be copied to logs.
                reason = re.sub(r"\s+", " ", str(check.get("reason", ""))).strip()[:300]
                guidance = (
                    f"The evidence audit rejected {expected}. Its reason was: {reason or 'the supplied source summary did not support it'}. "
                    "Remove that factual detail from narration and claims, or rewrite it only to what a substantive supplied summary directly says."
                )
                raise _AuditValidationError(
                    f"claim {expected} was not supported by retrieved source metadata",
                    retry_guidance=guidance,
                )
            if status == "partially_supported" and claim["certainty"] == "established":
                raise _AuditValidationError(
                    f"claim {expected} needs qualified wording or stronger evidence",
                    retry_guidance=(
                        f"The evidence audit found {expected} only partially supported. Narrow its wording to the supplied evidence "
                        "or remove the detail from narration and claims; do not preserve an unsupported detail by changing labels alone."
                    ),
                )
            claim["audit_status"] = status
            claim["audit_source_ids"] = ids
            claim["audit_note"] = str(check.get("reason", ""))[:400]

    def _validate(self, raw: dict[str, Any], topic: Topic, sources: list[Source]) -> Episode:
        known = {source.source_id for source in sources}
        segments = raw.get("narration_segments")
        if not isinstance(segments, list) or not 7 <= len(segments) <= 12:
            raise ValueError("narration_segments must contain 7 to 12 scenes")
        scenes: list[Scene] = []
        for item in segments:
            if not isinstance(item, dict):
                raise ValueError("each narration segment must be an object")
            text = re.sub(r"\s+", " ", str(item.get("text", ""))).strip()
            source_ids = list(dict.fromkeys(str(source_id) for source_id in item.get("source_ids", []) if str(source_id) in known))
            if not text or not source_ids:
                raise ValueError("every narration scene must contain text and valid evidence IDs")
            raw_search_terms = item.get("search_terms", topic.title)
            if isinstance(raw_search_terms, list):
                search_terms = ", ".join(
                    re.sub(r"\s+", " ", str(term)).strip()
                    for term in raw_search_terms
                    if str(term).strip()
                )
            else:
                search_terms = re.sub(r"\s+", " ", str(raw_search_terms)).strip()
            scenes.append(Scene(
                heading=str(item.get("heading", ""))[:100].strip() or "The story",
                narration=text,
                visual_prompt=str(item.get("visual_prompt", "Original, non-photorealistic educational graphic"))[:350],
                search_terms=(search_terms or topic.title)[:160],
                source_ids=source_ids,
            ))
        script = "\n\n".join(scene.narration for scene in scenes)
        count = word_count(script)
        if not self.min_words <= count <= self.max_words:
            scene_counts = [word_count(scene.narration) for scene in scenes]
            raise ValueError(f"narration contains {count} words; required {self.min_words}-{self.max_words}; scene word counts={scene_counts}")

        claims = raw.get("claims")
        if not isinstance(claims, list) or len(claims) < 5:
            raise ValueError("claims must include at least 5 source-linked factual assertions")
        valid_claims: list[dict[str, Any]] = []
        referenced: set[str] = set()
        for item in claims:
            if not isinstance(item, dict) or not str(item.get("claim", "")).strip():
                continue
            ids = list(dict.fromkeys(str(source_id) for source_id in item.get("source_ids", []) if str(source_id) in known))
            if not ids:
                raise ValueError("each factual claim must cite a supplied source ID")
            referenced.update(ids)
            certainty = str(item.get("certainty", "qualified")).lower()
            if certainty not in {"established", "qualified", "hypothesis"}:
                certainty = "qualified"
            valid_claims.append({"claim": str(item["claim"]).strip(), "source_ids": ids, "certainty": certainty})
        non_encyclopedia = {s.source_id for s in sources if s.source_type != "encyclopedia"}
        scholarly = {s.source_id for s in sources if s.source_type == "scholarly"}
        if len(referenced & non_encyclopedia) < 2:
            raise ValueError("factual claims must use at least two independent non-encyclopedia sources")
        if not (referenced & scholarly):
            raise ValueError("at least one factual claim must cite a scholarly source")

        title = re.sub(r"\s+", " ", str(raw.get("title", ""))).strip()
        if not 12 <= len(title) <= 85:
            raise ValueError("title must be 12-85 characters")
        description = re.sub(r"\s+", " ", str(raw.get("description", ""))).strip()
        if len(description) > 4000:
            raise ValueError("description is too long")
        tags = [re.sub(r"\s+", " ", str(tag)).strip()[:50] for tag in raw.get("tags", []) if str(tag).strip()]
        tags = list(dict.fromkeys(tags))[:12]
        if len(tags) < 5 or sum(len(tag) for tag in tags) + len(tags) - 1 > 480:
            raise ValueError("provide 5-12 tags within YouTube's combined tag limit")
        uncertainty = [str(note).strip()[:300] for note in raw.get("uncertainty_notes", []) if str(note).strip()]
        if not uncertainty:
            raise ValueError("include at least one explicit uncertainty note")

        references = "\n\nResearch sources:\n" + "\n".join(f"[{source.source_id}] {source.title} — {source.url}" for source in sources[:12])
        description = (description + references).strip()
        if len(description.encode("utf-8")) > 5000:
            raise ValueError("description and source references exceed YouTube's 5000-byte limit")
        return Episode(title, description, tags, YOUTUBE_CATEGORY_EDUCATION, script, scenes, valid_claims, uncertainty)


class _AuditValidationError(ValueError):
    def __init__(self, message: str, *, retry_guidance: str):
        super().__init__(message)
        self.retry_guidance = retry_guidance
