"""Real citation lookups against the CrossRef public registry (api.crossref.org).

This exists specifically to back the literature-agent's "never fabricate a
citation" rule with an actual external source instead of model memory. A
result from here is a real, registered work; anything the model can't find
here should be treated as unverified, not cited as fact.
"""

from __future__ import annotations

import html
import re

import httpx

CROSSREF_BASE = "https://api.crossref.org"
# CrossRef asks polite-pool users to identify themselves via User-Agent.
_HEADERS = {"User-Agent": "aquaculture-manuscript-mcp/0.1 (https://github.com/oceanfarm1992-design/aquaculture-manuscript-mcp)"}
_TIMEOUT = 20.0


def clean_title(title: str | None) -> str | None:
    """Strip the inline HTML/JATS markup CrossRef sometimes returns in titles
    (e.g. "bream,<i>Acanthopagrus latus,</i>at") and fix the spacing it leaves."""
    if not title:
        return title
    t = re.sub(r"\s*<[^>]+>\s*", " ", title)
    t = html.unescape(t)
    t = re.sub(r"\s+([,.;:)\]])", r"\1", t)
    t = re.sub(r"([(\[])\s+", r"\1", t)
    return re.sub(r"\s{2,}", " ", t).strip()


def resolve_doi_metadata(doi: str) -> dict:
    """Fetch real metadata for a DOI from CrossRef. Raises if the DOI isn't
    registered — that means the citation could not be verified, not that it's
    safe to cite anyway.
    """
    doi = doi.strip().removeprefix("https://doi.org/").removeprefix("doi:")
    response = httpx.get(f"{CROSSREF_BASE}/works/{doi}", headers=_HEADERS, timeout=_TIMEOUT)
    if response.status_code == 404:
        raise ValueError(f"DOI '{doi}' is not registered in CrossRef — cannot verify this citation")
    response.raise_for_status()
    message = response.json()["message"]

    authors = [
        f"{a.get('family', '')}, {a.get('given', '')}".strip(", ")
        for a in message.get("author", [])
    ]
    return {
        "doi": message.get("DOI"),
        "title": clean_title((message.get("title") or [None])[0]),
        "authors": authors,
        "container_title": (message.get("container-title") or [None])[0],
        "year": _extract_year(message),
        "volume": message.get("volume"),
        "issue": message.get("issue"),
        "page": message.get("page"),
        "publisher": message.get("publisher"),
        "type": message.get("type"),
        "url": message.get("URL"),
    }


def search_works(
    query: str,
    rows: int = 5,
    title_terms: list[str] | None = None,
    from_year: int | None = None,
    until_year: int | None = None,
    work_type: str | None = None,
) -> list[dict]:
    """Search CrossRef for candidate works matching a free-text query (title/
    author/topic). Use this to find a real DOI before citing something you
    only recall the gist of — never cite from this list without confirming
    the result actually supports the claim you're making.

    CrossRef's keyword ranking is loose: a query like "rabbitfish aquaculture
    United Arab Emirates" mostly returns papers about the UAE, not rabbitfish.
    To cut that noise:
    - title_terms: keep only results whose title contains EVERY one of these
      words (case-insensitive), e.g. ["Siganus"]. The terms are also added
      to the query, and more candidates are fetched so the filter has enough.
    - from_year / until_year: publication-year range (inclusive).
    - work_type: a CrossRef type such as "journal-article" to drop theses,
      book front matter, peer-review reports and datasets.
    """
    if rows < 1 or rows > 20:
        raise ValueError("rows must be between 1 and 20")
    terms = [t.strip().lower() for t in (title_terms or []) if t and t.strip()]
    filters = []
    if from_year is not None:
        filters.append(f"from-pub-date:{int(from_year)}")
    if until_year is not None:
        filters.append(f"until-pub-date:{int(until_year)}")
    if work_type:
        filters.append(f"type:{work_type.strip()}")
    # Title terms also go into the query itself so CrossRef ranks matching
    # titles first, then over-fetch so the strict title filter has enough.
    full_query = " ".join([query, *[t for t in (title_terms or []) if t.strip().lower() not in query.lower()]])
    params: dict = {"query": full_query, "rows": min(100, rows * 10) if terms else rows}
    if filters:
        params["filter"] = ",".join(filters)
    response = httpx.get(
        f"{CROSSREF_BASE}/works",
        params=params,
        headers=_HEADERS,
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    items = response.json()["message"]["items"]

    results = []
    for message in items:
        title = clean_title((message.get("title") or [None])[0])
        if terms and not (title and all(t in title.lower() for t in terms)):
            continue
        authors = [
            f"{a.get('family', '')}, {a.get('given', '')}".strip(", ")
            for a in message.get("author", [])
        ]
        results.append(
            {
                "doi": message.get("DOI"),
                "title": title,
                "authors": authors,
                "container_title": (message.get("container-title") or [None])[0],
                "year": _extract_year(message),
                "type": message.get("type"),
                "score": message.get("score"),
            }
        )
        if len(results) >= rows:
            break
    return results


OPENALEX_BASE = "https://api.openalex.org"
SEMANTIC_SCHOLAR_BASE = "https://api.semanticscholar.org/graph/v1"


def _normalise_doi(doi: str) -> str:
    return doi.strip().removeprefix("https://doi.org/").removeprefix("http://doi.org/").removeprefix("doi:").strip()


def _from_inverted_index(index: dict | None) -> str | None:
    if not index:
        return None
    positioned = sorted((pos, word) for word, positions in index.items() for pos in positions)
    text = " ".join(word for _, word in positioned).strip()
    return text or None


def _looks_like_reference_list(text: str) -> bool:
    """Some indexed 'abstracts' are really the paper's reference list."""
    return text.count(" DOI ") >= 3 or len(re.findall(r", V\d+, P\d+", text)) >= 3


def fetch_abstract(doi: str) -> dict:
    """Get a paper's abstract so a finding can be summarised from the paper,
    not from its title. Tries OpenAlex, then Semantic Scholar's abstract,
    then Semantic Scholar's machine-written TLDR (flagged auto_generated).
    Never raises for a missing abstract: returns abstract=None and says so.
    """
    doi = _normalise_doi(doi)
    if not doi:
        raise ValueError("doi is required")
    tried: list[str] = []

    try:
        r = httpx.get(f"{OPENALEX_BASE}/works/doi:{doi}", headers=_HEADERS, timeout=_TIMEOUT)
        tried.append("openalex")
        if r.status_code == 200:
            text = _from_inverted_index(r.json().get("abstract_inverted_index"))
            if text and not _looks_like_reference_list(text):
                return {"doi": doi, "abstract": text, "source": "openalex", "auto_generated": False,
                        "note": "Publisher abstract as indexed by OpenAlex. Confirm key numbers in the paper."}
    except httpx.HTTPError:
        tried.append("openalex (failed)")

    try:
        r = httpx.get(
            f"{SEMANTIC_SCHOLAR_BASE}/paper/DOI:{doi}",
            params={"fields": "abstract,tldr"},
            headers=_HEADERS,
            timeout=_TIMEOUT,
        )
        tried.append("semantic_scholar")
        if r.status_code == 200:
            data = r.json()
            if data.get("abstract"):
                return {"doi": doi, "abstract": data["abstract"], "source": "semantic_scholar", "auto_generated": False,
                        "note": "Publisher abstract as indexed by Semantic Scholar. Confirm key numbers in the paper."}
            tldr = (data.get("tldr") or {}).get("text")
            if tldr:
                return {"doi": doi, "abstract": tldr, "source": "semantic_scholar_tldr", "auto_generated": True,
                        "note": ("Machine-generated one-sentence summary, not the authors' abstract. "
                                 "Flag any finding taken from it and check it against the full paper before citing.")}
    except httpx.HTTPError:
        tried.append("semantic_scholar (failed)")

    return {"doi": doi, "abstract": None, "source": None, "auto_generated": False, "tried": tried,
            "note": ("No abstract could be retrieved. Read the paper itself before summarising its "
                     "finding; never summarise from the title alone.")}


def _extract_year(message: dict) -> int | None:
    for key in ("published-print", "published-online", "published", "issued"):
        parts = message.get(key, {}).get("date-parts")
        if parts and parts[0]:
            return parts[0][0]
    return None
