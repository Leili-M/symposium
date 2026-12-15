"""Search tools for the Researcher: Wikipedia (search, page sections) and arXiv (search).

Every request is cached on disk with its URL and date, so a run can be repeated with the
same sources. OfflineSearch returns a small made-up corpus for --fake-llm runs and tests.
"""

from __future__ import annotations

import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import httpx

from symposium.cache import DiskCache, request_key
from symposium.config import ROOT

WIKI_API = "https://en.wikipedia.org/w/api.php"
WIKI_PAGE = "https://en.wikipedia.org/wiki/"
ARXIV_API = "https://export.arxiv.org/api/query"
USER_AGENT = "Symposium/0.1 (https://github.com/Leili-M/symposium; university course project)"
ATOM = {"a": "http://www.w3.org/2005/Atom"}


@dataclass
class SearchHit:
    title: str
    url: str
    snippet: str = ""
    source: str = "wikipedia"


@dataclass
class Section:
    heading: str
    text: str


@dataclass
class Page:
    title: str
    url: str
    sections: list[Section] = field(default_factory=list)
    source: str = "wikipedia"

    @property
    def toc(self) -> list[str]:
        return [s.heading for s in self.sections if s.heading]


@dataclass
class Passage:
    text: str
    url: str
    title: str
    source: str


class SearchBackend(Protocol):
    def wiki_search(self, query: str, limit: int = 5) -> list[SearchHit]: ...
    def wiki_page(self, title: str) -> Page: ...
    def arxiv_search(self, query: str, limit: int = 3) -> list[Page]: ...


def clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", text).strip()


def split_sections(extract: str) -> list[Section]:
    """Split a plain-text Wikipedia extract on its == Heading == lines."""
    sections: list[Section] = []
    heading, buf = "", []
    skip = {"see also", "references", "external links", "further reading", "notes", "bibliography"}
    for line in extract.splitlines():
        m = re.match(r"^(=+)\s*(.*?)\s*\1\s*$", line)
        if m:
            if buf and heading.lower() not in skip:
                sections.append(Section(heading, "\n".join(buf).strip()))
            heading, buf = m.group(2), []
        elif line.strip():
            buf.append(line.strip())
    if buf and heading.lower() not in skip:
        sections.append(Section(heading, "\n".join(buf).strip()))
    return [s for s in sections if s.text]


def passages(page: Page, max_chars: int = 700, min_chars: int = 80) -> list[Passage]:
    """Paragraph-sized chunks of a page, trimmed at a sentence boundary."""
    out = []
    for sec in page.sections:
        for para in sec.text.split("\n"):
            para = para.strip()
            if len(para) < min_chars:
                continue
            if len(para) > max_chars:
                cut = para[:max_chars]
                end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
                para = cut[: end + 1] if end > min_chars else cut.rstrip() + "..."
            title = f"{page.title} - {sec.heading}" if sec.heading else page.title
            out.append(Passage(text=para, url=page.url, title=title, source=page.source))
    return out


ARXIV_STOP = set("a an and the of in on for to with from by about how what why is are history".split())


def arxiv_query(query: str) -> str:
    """arXiv matches `all:` terms one by one, so "history of coffee" finds unrelated papers.
    Require every content word instead: all:coffee (stop words and 'history' dropped)."""
    words = [w for w in re.findall(r"[A-Za-z0-9-]+", query.lower()) if w not in ARXIV_STOP]
    return " AND ".join(f"all:{w}" for w in words) or f"all:{query}"


class WebSearch:
    """Wikipedia and arXiv over HTTP, with a disk cache."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
        arxiv_delay: float = 3.0,
    ):
        self.cache = DiskCache(cache_dir or ROOT / ".cache" / "search")
        self.client = httpx.Client(
            headers={"User-Agent": USER_AGENT}, timeout=timeout, transport=transport, follow_redirects=True
        )
        self.arxiv_delay = arxiv_delay
        self._arxiv_lock = threading.Lock()
        self._arxiv_last = 0.0

    def _get(self, url: str, params: dict, kind: str) -> str:
        key = request_key({"url": url, "params": params})
        hit = self.cache.get(key)
        if hit is not None:
            return hit["body"]
        for attempt in range(3):
            try:
                r = self.client.get(url, params=params)
                if r.status_code == 200:
                    break
                if r.status_code not in (429, 500, 502, 503, 504):
                    r.raise_for_status()
            except httpx.TransportError:
                if attempt == 2:
                    raise
            time.sleep(2 * (attempt + 1))
        else:
            r.raise_for_status()
        self.cache.set(key, {"url": str(r.url), "kind": kind, "retrieved": time.time(), "body": r.text})
        return r.text

    def wiki_search(self, query: str, limit: int = 5) -> list[SearchHit]:
        params = {
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srlimit": limit,
            "format": "json",
            "formatversion": 2,
        }
        data = json.loads(self._get(WIKI_API, params, "wiki_search"))
        return [
            SearchHit(
                title=h["title"],
                url=WIKI_PAGE + quote(h["title"].replace(" ", "_")),
                snippet=clean(h.get("snippet", "")),
            )
            for h in data.get("query", {}).get("search", [])
        ]

    def wiki_page(self, title: str) -> Page:
        params = {
            "action": "query",
            "prop": "extracts",
            "explaintext": 1,
            "exsectionformat": "wiki",
            "redirects": 1,
            "titles": title,
            "format": "json",
            "formatversion": 2,
        }
        data = json.loads(self._get(WIKI_API, params, "wiki_page"))
        pages = data.get("query", {}).get("pages", [])
        if not pages or pages[0].get("missing"):
            return Page(title=title, url=WIKI_PAGE + quote(title.replace(" ", "_")))
        p = pages[0]
        real = p.get("title", title)
        return Page(
            title=real,
            url=WIKI_PAGE + quote(real.replace(" ", "_")),
            sections=split_sections(p.get("extract", "")),
        )

    def arxiv_search(self, query: str, limit: int = 3) -> list[Page]:
        with self._arxiv_lock:  # arXiv asks for one request every 3 seconds
            wait = self.arxiv_delay - (time.time() - self._arxiv_last)
            params = {"search_query": arxiv_query(query), "start": 0, "max_results": limit}
            key = request_key({"url": ARXIV_API, "params": params})
            if wait > 0 and self.cache.get(key) is None:
                time.sleep(wait)
            body = self._get(ARXIV_API, params, "arxiv_search")
            self._arxiv_last = time.time()
        root = ET.fromstring(body)
        out = []
        for e in root.findall("a:entry", ATOM):
            title = clean(e.findtext("a:title", "", ATOM))
            summary = clean(e.findtext("a:summary", "", ATOM))
            url = (e.findtext("a:id", "", ATOM) or "").strip().replace("http://", "https://")
            if title and summary and url:
                out.append(
                    Page(title=title, url=url, sections=[Section("Abstract", summary)], source="arxiv")
                )
        return out


class OfflineSearch:
    """Made-up sources for offline runs: same shapes as WebSearch, no network."""

    ANGLES = ["Overview", "History", "How it works", "Applications", "Open questions", "Criticism"]

    def __init__(self, topic: str):
        self.topic = topic

    def wiki_search(self, query: str, limit: int = 5) -> list[SearchHit]:
        titles = [self.topic] + [f"{self.topic} ({a.lower()})" for a in self.ANGLES[1:]]
        return [
            SearchHit(t, f"https://example.org/wiki/{quote(t.replace(' ', '_'))}") for t in titles[:limit]
        ]

    def wiki_page(self, title: str) -> Page:
        sections = [
            Section(
                a,
                "\n".join(
                    f"Offline fact {i + 1} about {a.lower()} of {title}: this paragraph stands in for "
                    f"a real encyclopedia passage so that the research step can run without a network."
                    for i in range(2)
                ),
            )
            for a in self.ANGLES
        ]
        return Page(
            title=title, url=f"https://example.org/wiki/{quote(title.replace(' ', '_'))}", sections=sections
        )

    def arxiv_search(self, query: str, limit: int = 3) -> list[Page]:
        return [
            Page(
                title=f"A study of {query} ({i + 1})",
                url=f"https://example.org/arxiv/{i + 1}",
                sections=[
                    Section(
                        "Abstract",
                        f"Offline abstract {i + 1}: researchers examined {query} and report findings.",
                    )
                ],
                source="arxiv",
            )
            for i in range(min(limit, 1))
        ]
