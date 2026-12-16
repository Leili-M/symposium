"""Researcher and search tools, offline: mocked Wikipedia/arXiv and canned LLM answers."""

import json

import httpx

from symposium.agents.researcher import agent as researcher
from symposium.config import Config
from symposium.llm import LLM
from symposium.schemas import Brief, Note, Outline, read_json, read_jsonl, write_json
from symposium.tools.search import Page, SearchHit, Section, WebSearch, passages, split_sections

EXTRACT = """Intro paragraph about black holes that is long enough to be kept as a passage by the splitter.
== Formation ==
Stellar black holes form when a massive star collapses at the end of its life, which is a long sentence.
== See also ==
Something we should skip because it is only a list of links and not useful text at all.
"""

ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>http://arxiv.org/abs/1234.5678v1</id><title>Black hole  mergers</title>
<summary>We study black hole mergers observed by gravitational wave detectors.</summary></entry>
</feed>"""


def test_split_sections_skips_reference_sections():
    secs = split_sections(EXTRACT)
    assert [s.heading for s in secs] == ["", "Formation"]


def test_passages_are_trimmed_with_titles():
    page = Page("Black hole", "https://en.wikipedia.org/wiki/Black_hole", [Section("Formation", "A. " * 500)])
    ps = passages(page, max_chars=300)
    assert ps and all(len(p.text) <= 303 for p in ps)
    assert ps[0].title == "Black hole - Formation"


def test_web_search_parses_and_caches(tmp_path):
    calls = []

    def handler(request: httpx.Request):
        calls.append(str(request.url))
        assert "Symposium" in request.headers["user-agent"]
        if request.url.host == "export.arxiv.org":
            return httpx.Response(200, text=ATOM)
        q = dict(request.url.params)
        if q.get("list") == "search":
            return httpx.Response(
                200, json={"query": {"search": [{"title": "Black hole", "snippet": "<b>x</b> y"}]}}
            )
        return httpx.Response(200, json={"query": {"pages": [{"title": "Black hole", "extract": EXTRACT}]}})

    ws = WebSearch(cache_dir=tmp_path, transport=httpx.MockTransport(handler), arxiv_delay=0)
    hits = ws.wiki_search("black holes")
    assert hits[0].url == "https://en.wikipedia.org/wiki/Black_hole" and hits[0].snippet == "x y"
    page = ws.wiki_page("Black hole")
    assert page.toc == ["Formation"]
    ax = ws.arxiv_search("black hole")
    assert ax[0].url == "https://arxiv.org/abs/1234.5678v1" and ax[0].source == "arxiv"
    n = len(calls)
    ws.wiki_page("Black hole")  # cached
    assert len(calls) == n


class RichSearch:
    """Many distinct pages, so the canned research can reach Gate 2 sizes."""

    def wiki_search(self, query, limit=5):
        base = abs(hash(query)) % 1000
        return [
            SearchHit(f"Page {base + i}", f"https://en.wikipedia.org/wiki/Page_{base + i}")
            for i in range(limit)
        ]

    def wiki_page(self, title):
        secs = [
            Section(f"S{j}", f"{title} section {j}: black holes form when massive stars collapse, " * 3)
            for j in range(6)
        ]
        return Page(title, f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}", secs)

    def arxiv_search(self, query, limit=3):
        return []  # some topics have no arXiv hits


def brief_in(tmp_path):
    b = Brief(episode_id="x", topic="Black holes", target_minutes=8, segments=4)
    write_json(tmp_path / "brief.json", b)
    return b


def test_research_meets_gate_2_shape(tmp_path):
    brief_in(tmp_path)
    cfg = Config.load(fake_llm=True)
    res = researcher.run(tmp_path, cfg, LLM(cfg), search=RichSearch())
    assert res.status == "ok"
    notes = read_jsonl(tmp_path / "notes.jsonl", Note)
    outline = read_json(tmp_path / "outline.json", Outline)
    assert len(notes) >= 25
    assert all(n.source_url.startswith("https://") for n in notes)
    assert len({n.perspective for n in notes}) == cfg.research.perspectives
    ids = {n.note_id for n in notes}
    assert all(len(s.note_ids) >= 2 and set(s.note_ids) <= ids for s in outline.segments)


def test_fix_outline_repairs_bad_ids():
    cfg = Config.load(fake_llm=True)
    brief = Brief(episode_id="x", topic="t", target_minutes=8, segments=2)
    notes = [
        Note(
            note_id=f"n00{i}",
            perspective="p",
            question="q",
            text=f"fact {i} about stars",
            source_url="https://x",
            source_title="x",
            retrieved_at="2026-12-15T00:00:00Z",
        )
        for i in range(1, 5)
    ]
    raw = {
        "title": "t",
        "hook": "h",
        "segments": [
            {"seg_id": "a", "title": "stars", "goal": "g", "note_ids": ["n999"], "takeaway": "t"},
            {
                "seg_id": "b",
                "title": "more",
                "goal": "g",
                "note_ids": ["n001", "n001", "n002"],
                "takeaway": "t",
            },
            {"seg_id": "c", "title": "extra", "goal": "g", "note_ids": [], "takeaway": "t"},
        ],
    }
    out = researcher.fix_outline(researcher.RawOutline.model_validate(raw), notes, brief, LLM(cfg))
    assert [s.seg_id for s in out.segments] == ["s1", "s2"]
    assert len(out.segments[0].note_ids) == 3 and "n999" not in out.segments[0].note_ids
    assert out.segments[1].note_ids[:2] == ["n001", "n002"] and len(out.segments[1].note_ids) == 3


def test_rerank_falls_back_to_overlap_when_server_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("LEHMUS_API_KEY", "k")
    monkeypatch.setenv("LEHMUS_BASE_URL", "https://lehmus.test/v1")
    monkeypatch.setattr("symposium.llm.time.sleep", lambda s: None)
    llm = LLM(Config.load(), cache_dir=tmp_path, transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    s = llm.rerank("black hole formation", ["black hole formation explained", "coffee history"])
    assert s[0] > s[1]


def test_rerank_uses_server_scores(tmp_path, monkeypatch):
    monkeypatch.setenv("LEHMUS_API_KEY", "k")
    monkeypatch.setenv("LEHMUS_BASE_URL", "https://lehmus.test/v1")

    def handler(request):
        assert request.url.path == "/v1/rerank"
        body = json.loads(request.content)
        assert body["model"] == Config.load().models.reranker_model
        return httpx.Response(
            200,
            json={"results": [{"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.1}]},
        )

    llm = LLM(Config.load(), cache_dir=tmp_path, transport=httpx.MockTransport(handler))
    assert llm.rerank("q", ["a", "b"]) == [0.1, 0.9]


def test_arxiv_query_requires_every_content_word():
    from symposium.tools.search import arxiv_query

    assert arxiv_query("Black hole formation") == "all:black AND all:hole AND all:formation"
    assert arxiv_query("history of coffee") == "all:coffee"
