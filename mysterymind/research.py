from __future__ import annotations

import html
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlparse

from .config import Settings
from .models import Source
from .utils import normalize_key, retry_call

_UA = "MysteryMindAI/0.1 (source-aware local documentary research)"
logger = logging.getLogger("mysterymind.research")


def _get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 15) -> dict:
    def fetch() -> dict:
        request = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "application/json", **(headers or {})})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read(3_000_000).decode("utf-8"))
    return retry_call(fetch, attempts=3, base_seconds=0.5)


def _get_bytes(url: str, timeout: float = 15) -> bytes:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError("Research source must use HTTPS")
    def fetch() -> bytes:
        request = urllib.request.Request(url, headers={"User-Agent": _UA})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read(1_000_000)
    return retry_call(fetch, attempts=3, base_seconds=0.5)


class _TextOnly(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.parts.append(data.strip())


def _plain(value: str | None, limit: int = 900) -> str:
    parser = _TextOnly()
    parser.feed(value or "")
    return re.sub(r"\s+", " ", html.unescape(" ".join(parser.parts))).strip()[:limit]


def _abstract_from_inverted(index: dict | None) -> str:
    if not isinstance(index, dict):
        return ""
    words: list[tuple[int, str]] = []
    for word, positions in index.items():
        if isinstance(positions, list):
            words.extend((int(position), word) for position in positions if isinstance(position, int))
    return " ".join(word for _, word in sorted(words))[:1200]


def _source(source_id: str, title: str, url: str, publisher: str, source_type: str, summary: str, retrieved: str, attribution: dict | None = None) -> Source:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Research adapter produced an invalid source URL")
    return Source(source_id, title.strip()[:240] or "Untitled source", url, publisher.strip()[:120], retrieved, source_type, _plain(summary), attribution)


class Researcher:
    """Fetch metadata from explicit APIs and operator-configured academic/public feeds; never scrapes arbitrary pages."""

    def __init__(self, settings: Settings, per_adapter: int = 5):
        self.settings = settings
        self.per_adapter = per_adapter

    def search(self, topic: str, *, job_id: str | None = None, supplemental: list[Source] | None = None) -> list[Source]:
        retrieved = datetime.now(timezone.utc).isoformat()
        results: list[Source] = []
        adapters = (self._openalex, self._crossref, self._monetary_policy_basics, self._nasa, self._smithsonian, self._wikipedia, self._rss)
        for adapter in adapters:
            adapter_name = adapter.__name__.lstrip("_")
            started = time.monotonic()
            logger.info("research adapter started", extra={"job_id": job_id, "stage": "research", "event": "research_adapter_started", "adapter": adapter_name})
            try:
                found = adapter(topic, retrieved)
                results.extend(found)
                logger.info("research adapter completed", extra={"job_id": job_id, "stage": "research", "event": "research_adapter_completed", "adapter": adapter_name, "source_count": len(found), "elapsed_seconds": round(time.monotonic() - started, 1)})
            except (OSError, urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError, json.JSONDecodeError, ET.ParseError) as exc:
                logger.warning("research adapter failed", extra={"job_id": job_id, "stage": "research", "event": "research_adapter_failed", "adapter": adapter_name, "error_type": type(exc).__name__, "elapsed_seconds": round(time.monotonic() - started, 1)})
                continue

        results.extend(supplemental or [])

        deduped: list[Source] = []
        seen: set[str] = set()
        # Prefer independent research and primary institution sources to encyclopedia context.
        order = {"scholarly": 0, "institutional": 1, "rss": 2, "encyclopedia": 3}
        for source in sorted(results, key=lambda item: order.get(item.source_type, 4)):
            key = source.url.rstrip("/").lower()
            if key in seen:
                continue
            seen.add(key)
            source.source_id = f"S{len(deduped) + 1}"
            deduped.append(source)
            if len(deduped) >= 15:
                break

        independent = [source for source in deduped if source.source_type != "encyclopedia"]
        if len({source.url for source in deduped}) < 2 or len(independent) < 2:
            raise RuntimeError("Research found fewer than two independent non-encyclopedia sources. This episode is held; configure trusted RSS feeds or try again later.")
        logger.info("research sources selected", extra={"job_id": job_id, "stage": "research", "event": "research_completed", "source_count": len(deduped)})
        return deduped

    def _openalex(self, topic: str, retrieved: str) -> list[Source]:
        params = urllib.parse.urlencode({"search": topic, "per-page": self.per_adapter, "select": "id,doi,title,publication_year,authorships,primary_location,abstract_inverted_index"})
        headers = {"mailto": self.settings.research_email} if self.settings.research_email else None
        data = _get_json("https://api.openalex.org/works?" + params, headers=headers)
        output = []
        for item in data.get("results", []):
            title = item.get("title") or ""
            if not title:
                continue
            location = item.get("primary_location") or {}
            landing = (location.get("landing_page_url") or "").strip()
            doi = (item.get("doi") or "").strip()
            url = landing if landing.startswith("https://") else (doi if doi.startswith("https://") else item.get("id", ""))
            if not url.startswith("https://"):
                continue
            venue = ((location.get("source") or {}).get("display_name") or "OpenAlex-indexed scholarly work")
            summary = _abstract_from_inverted(item.get("abstract_inverted_index")) or f"Scholarly work published in {item.get('publication_year') or 'an unspecified year'}. Consult the linked work for the full text and methods."
            output.append(_source("", title, url, venue, "scholarly", summary, retrieved))
        return output

    def _crossref(self, topic: str, retrieved: str) -> list[Source]:
        params = urllib.parse.urlencode({"query.title": topic, "rows": self.per_adapter, "select": "DOI,title,author,container-title,published,URL,abstract"})
        headers = {"mailto": self.settings.research_email} if self.settings.research_email else None
        data = _get_json("https://api.crossref.org/works?" + params, headers=headers)
        output = []
        for item in data.get("message", {}).get("items", []):
            title = (item.get("title") or [""])[0]
            doi = item.get("DOI")
            url = f"https://doi.org/{doi}" if doi else item.get("URL", "")
            if not title or not url.startswith("https://"):
                continue
            publisher = (item.get("container-title") or ["Crossref-indexed publication"])[0]
            output.append(_source("", title, url, publisher, "scholarly", item.get("abstract", ""), retrieved))
        return output

    def _monetary_policy_basics(self, topic: str, retrieved: str) -> list[Source]:
        """Add directly relevant central-bank explainers for policy-rate transmission topics."""
        key = normalize_key(topic)
        rate_terms = ("interest rate", "policy rate", "bank rate", "federal funds", "monetary policy")
        household_terms = ("household", "mortgage", "borrowing", "consumer loan", "loan cost")
        if not any(term in key for term in rate_terms) or not any(term in key for term in household_terms):
            return []

        records = (
            (
                "How does the Federal Reserve affect inflation and employment?",
                "https://www.federalreserve.gov/faqs/money_12856.htm",
                "Board of Governors of the Federal Reserve System",
                "The Federal Reserve explains that changes in its policy rate influence other interest rates and financial conditions, which in turn affect borrowing costs for households and businesses. The effects are indirect and do not happen immediately.",
            ),
            (
                "Transmission mechanism of monetary policy",
                "https://www.ecb.europa.eu/mopo/intro/transmission/html/index.en.html",
                "European Central Bank",
                "The ECB explains that official rate changes directly affect money-market rates and indirectly affect the lending and deposit rates banks set for customers. Monetary policy transmission has long, variable and uncertain lags.",
            ),
            (
                "About a rate of (general) interest: how monetary policy transmits",
                "https://www.bankofengland.co.uk/quarterly-bulletin/2024/2024/about-a-rate-of-general-interest-how-monetary-policy-transmits",
                "Bank of England",
                "The Bank of England explains that households face market and bank-set mortgage and borrowing rates rather than Bank Rate directly. Longer-term rates reflect expectations and credit spreads; fixed-rate loans may not reprice immediately, and borrowers and savers can experience different cash-flow effects.",
            ),
            (
                "The transmission of monetary policy",
                "https://www.ecb.europa.eu/press/key/date/2022/html/ecb.sp221011~5062b44330.en.html",
                "European Central Bank",
                "The ECB describes how policy-rate changes pass through bank funding costs to lending rates on new loans and can reprice existing flexible-rate debt. The transmission to bank lending rates is slower than the response of market rates, and credit standards can also change.",
            ),
        )
        return [_source("", title, url, publisher, "institutional", summary, retrieved) for title, url, publisher, summary in records]

    def _nasa(self, topic: str, retrieved: str) -> list[Source]:
        params = urllib.parse.urlencode({"q": topic, "media_type": "image", "page_size": self.per_adapter})
        data = _get_json("https://images-api.nasa.gov/search?" + params)
        output = []
        for item in data.get("collection", {}).get("items", []):
            meta = (item.get("data") or [{}])[0]
            nasa_id = meta.get("nasa_id")
            if not nasa_id:
                continue
            title = meta.get("title", "NASA image record")
            url = f"https://images.nasa.gov/details/{urllib.parse.quote(nasa_id, safe='')}"
            summary = meta.get("description", "")
            output.append(_source("", title, url, meta.get("center", "NASA"), "institutional", summary, retrieved, {"credit": meta.get("center", "NASA"), "nasa_id": nasa_id, "asset_type": "image metadata only"}))
        return output

    def _smithsonian(self, topic: str, retrieved: str) -> list[Source]:
        if not self.settings.smithsonian_api_key:
            return []
        params = urllib.parse.urlencode({"q": topic, "api_key": self.settings.smithsonian_api_key, "rows": self.per_adapter})
        data = _get_json("https://api.si.edu/openaccess/api/v1.0/search?" + params)
        output = []
        for item in data.get("response", {}).get("rows", []):
            content = item.get("content", {})
            descriptive = content.get("descriptiveNonRepeating", {})
            record_link = descriptive.get("record_link")
            title = content.get("freetext", {}).get("title", [{}])[0].get("content", "Smithsonian collection record")
            summary = content.get("freetext", {}).get("notes", [{}])[0].get("content", "")
            if record_link:
                output.append(_source("", title, record_link, "Smithsonian Institution", "institutional", summary, retrieved, {"credit": "Smithsonian Institution", "id": item.get("id")}))
        return output

    def _wikipedia(self, topic: str, retrieved: str) -> list[Source]:
        params = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": topic, "format": "json", "srlimit": self.per_adapter, "utf8": 1})
        data = _get_json("https://en.wikipedia.org/w/api.php?" + params)
        output = []
        for item in data.get("query", {}).get("search", []):
            title = item.get("title", "")
            if not title:
                continue
            url = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"), safe="()")
            output.append(_source("", title, url, "Wikipedia contributors", "encyclopedia", item.get("snippet", ""), retrieved))
        return output

    def _rss(self, topic: str, retrieved: str) -> list[Source]:
        if not self.settings.research_rss_feeds:
            return []
        output: list[Source] = []
        terms = [term for term in normalize_key(topic).split() if len(term) > 3]
        trusted_suffixes = (".gov", ".edu", ".nasa.gov", ".esa.int", ".noaa.gov", ".si.edu", ".smithsonianmag.com")
        for feed_url in self.settings.research_rss_feeds:
            host = (urlparse(feed_url).hostname or "").lower()
            if urlparse(feed_url).scheme != "https" or not any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in trusted_suffixes):
                continue
            root = ET.fromstring(_get_bytes(feed_url))
            items = root.findall(".//item") + root.findall(".//{*}entry")
            for item in items:
                title = item.findtext("title") or item.findtext("{*}title") or ""
                link = item.findtext("link") or item.findtext("{*}link")
                if not link:
                    link_el = item.find("{*}link")
                    link = link_el.attrib.get("href") if link_el is not None else None
                description = item.findtext("description") or item.findtext("{*}summary") or ""
                searchable = normalize_key(title + " " + _plain(description))
                score = sum(1 for term in terms if term in searchable)
                if score >= min(2, len(terms)) and link and link.startswith("https://"):
                    publisher = (urlparse(feed_url).hostname or "Trusted RSS feed")
                    output.append(_source("", title, link, publisher, "rss", description, retrieved))
            if len(output) >= self.per_adapter:
                break
        return output


def citations_markdown(sources: list[Source]) -> str:
    lines = ["# Research sources", "", "Retrieved on the dates shown below. Wikipedia appears only as background context; it is not considered sufficient source support by itself.", ""]
    for source in sources:
        lines.append(f"- **[{source.source_id}] {source.title}** — {source.publisher}; retrieved {source.retrieved_at[:10]}. [{source.url}]({source.url})")
        if source.summary:
            lines.append(f"  - Source summary: {source.summary}")
        if source.attribution:
            lines.append(f"  - Asset/source credit: {json.dumps(source.attribution, ensure_ascii=False)}")
    return "\n".join(lines) + "\n"
