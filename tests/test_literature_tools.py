"""Offline tests for the literature-review additions: CrossRef filters,
abstract lookup with its fallbacks, the annotated-bibliography export, and
the technique-log signals they feed. HTTP is replaced with fakes."""

import json

import pytest
from docx import Document

from aquaculture_manuscript_mcp import onboarding, technique_log
from aquaculture_manuscript_mcp.tools import citations, docx_export


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def _crossref_items(titles):
    return {"message": {"items": [
        {"DOI": f"10.1/{i}", "title": [t], "author": [], "container-title": ["J"], "type": "journal-article",
         "issued": {"date-parts": [[2010]]}, "score": 1.0}
        for i, t in enumerate(titles)
    ]}}


def test_search_title_terms_filter_and_params(monkeypatch):
    seen = {}

    def fake_get(url, params=None, headers=None, timeout=None):
        seen.update(params or {})
        return FakeResponse(payload=_crossref_items([
            "First record of Eocene brachiopods from the United Arab Emirates",
            "Growth of Siganus rivulatus reared in sea cages",
            "Breeding biology of rabbitfish Siganus canaliculatus",
        ]))

    monkeypatch.setattr(citations.httpx, "get", fake_get)
    results = citations.search_works(
        "rabbitfish aquaculture UAE", rows=5, title_terms=["siganus"], from_year=1990, until_year=2020,
        work_type="journal-article",
    )
    assert [r["title"] for r in results] == [
        "Growth of Siganus rivulatus reared in sea cages",
        "Breeding biology of rabbitfish Siganus canaliculatus",
    ]
    assert seen["rows"] == 50  # over-fetch so the filter still has enough to return
    assert seen["query"] == "rabbitfish aquaculture UAE siganus"
    assert seen["filter"] == "from-pub-date:1990,until-pub-date:2020,type:journal-article"


def test_search_without_filters_unchanged(monkeypatch):
    seen = {}

    def fake_get(url, params=None, headers=None, timeout=None):
        seen.update(params or {})
        return FakeResponse(payload=_crossref_items(["A", "B"]))

    monkeypatch.setattr(citations.httpx, "get", fake_get)
    assert len(citations.search_works("q", rows=2)) == 2
    assert seen == {"query": "q", "rows": 2}


def _router(openalex=None, s2=None):
    def fake_get(url, params=None, headers=None, timeout=None):
        if "openalex" in url:
            return openalex or FakeResponse(404)
        return s2 or FakeResponse(404)
    return fake_get


def test_fetch_abstract_prefers_openalex(monkeypatch):
    payload = {"abstract_inverted_index": {"Safi": [0], "grew": [1], "fast.": [2]}}
    monkeypatch.setattr(citations.httpx, "get", _router(openalex=FakeResponse(payload=payload)))
    result = citations.fetch_abstract("https://doi.org/10.1/x")
    assert result == {**result, "doi": "10.1/x", "abstract": "Safi grew fast.", "source": "openalex", "auto_generated": False}


def test_fetch_abstract_rejects_reference_list_and_falls_back(monkeypatch):
    refs = "Smith J, 2001, AQUACULTURE, V1, P2, DOI 10.1/a; Lee K, 2003, J FISH, V3, P4, DOI 10.1/b; Ono T, 2005, X, V5, P6, DOI 10.1/c"
    inverted = {w: [i] for i, w in enumerate(refs.split(" "))}
    monkeypatch.setattr(citations.httpx, "get", _router(
        openalex=FakeResponse(payload={"abstract_inverted_index": inverted}),
        s2=FakeResponse(payload={"abstract": "Real abstract text."}),
    ))
    result = citations.fetch_abstract("10.1/y")
    assert result["source"] == "semantic_scholar"
    assert result["abstract"] == "Real abstract text."


def test_fetch_abstract_flags_tldr_as_auto_generated(monkeypatch):
    monkeypatch.setattr(citations.httpx, "get", _router(
        s2=FakeResponse(payload={"abstract": None, "tldr": {"text": "Fish spawned after hCG."}}),
    ))
    result = citations.fetch_abstract("10.1/z")
    assert result["auto_generated"] is True
    assert result["source"] == "semantic_scholar_tldr"
    assert "Machine-generated" in result["note"]


def test_fetch_abstract_none_found(monkeypatch):
    monkeypatch.setattr(citations.httpx, "get", _router())
    result = citations.fetch_abstract("10.1/none")
    assert result["abstract"] is None
    assert "never summarise from the title" in result["note"]


def test_export_annotated_bibliography(tmp_path):
    out = tmp_path / "bib.docx"
    entries = [
        {"section": "Culture", "citation": "Yousif, O. (2005). Stocking density trial. *Emir. J. Food Agric., 17*(2), 14–22.",
         "doi": "10.9755/ejfa.v12i1.5086", "finding": "No significant difference between densities.",
         "relevance": "UAE cage trial."},
        {"section": "Breeding", "citation": "Lam, T. J., & Soh, C. L. (1975). Photoperiod. *Aquaculture, 5*, 407–410.",
         "doi": "https://doi.org/10.1016/0044-8486(75)90059-9", "finding": "Long days slowed maturation.",
         "relevance": "", "auto_summary": True},
    ]
    result = docx_export.export_annotated_bibliography_docx(
        str(out), "Safi *Siganus canaliculatus* bibliography", entries,
        intro=["Scope: test."], gaps=["No Gulf heat limits."], unannotated=["Someone (2010). Missing abstract."],
    )
    assert result["entry_count"] == 2
    assert result["sections"] == ["Culture", "Breeding"]
    assert result["auto_summary_count"] == 1

    doc = Document(str(out))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "Finding (auto-summary): Long days slowed maturation." in text
    assert "Relevance: " not in text.split("Long days slowed maturation.")[1].split("Research gaps")[0]  # empty relevance left out
    assert "No Gulf heat limits." in text and "Found but not annotated" in text
    rels = [r.target_ref for r in doc.part.rels.values() if "hyperlink" in r.reltype]
    assert "https://doi.org/10.1016/0044-8486(75)90059-9" in rels
    assert any(r.italic and "Siganus canaliculatus" in r.text for r in doc.paragraphs[0].runs)


def test_export_rejects_empty_or_uncited(tmp_path):
    with pytest.raises(ValueError):
        docx_export.export_annotated_bibliography_docx(str(tmp_path / "a.docx"), "t", [])
    with pytest.raises(ValueError):
        docx_export.export_annotated_bibliography_docx(str(tmp_path / "a.docx"), "t", [{"citation": " "}])


def test_literature_objective_recommends_new_tools():
    result = onboarding.set_objective("literature_review", technique_learning=False)
    for tool in ("fetch_abstract", "lookup_species_reference", "export_annotated_bibliography_docx"):
        assert tool in result["recommended_agents_and_tools"]
    assert any("title_terms" in tip for tip in result["tips"])


@pytest.mark.asyncio
async def test_technique_log_flags_unfiltered_search_without_abstracts(isolated_aqua_home, monkeypatch):
    from aquaculture_manuscript_mcp.server import mcp

    onboarding.set_objective("literature_review", technique_learning=True)
    monkeypatch.setattr(citations.httpx, "get", lambda *a, **k: FakeResponse(payload=_crossref_items(["Siganus x"])))
    for _ in range(10):
        await mcp.call_tool("search_citations", {"query": "secret topic words", "rows": 1})
    summary = technique_log.review_summary()
    joined = " ".join(summary["improvement_insights"])
    assert "without fetching any abstract" in joined
    assert "without title_terms" in joined
    raw = (isolated_aqua_home / "technique_log.jsonl").read_text(encoding="utf-8")
    assert "secret topic words" not in raw
    assert json.loads(raw.splitlines()[0])["choices"]["title_filter"] is False


def test_long_feedback_not_truncated_at_500():
    onboarding.set_objective("literature_review", technique_learning=True)
    note = "point " * 150  # 900 characters
    stored = technique_log.record_feedback(what_to_improve=note)["stored"]
    assert len(stored["what_to_improve"]) > 800
