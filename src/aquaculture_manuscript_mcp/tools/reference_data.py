"""Public reference data from the Aquaculture_Data project.

Aquaculture_Data (https://github.com/oceanfarm1992-design/Aquaculture_Data)
is a bot that collects OPEN public data: FAO aquaculture production, World
Bank capture fisheries, OpenAlex research publications, Norwegian salmon
prices, UN Comtrade trade and (when the monthly species run is archived)
WoRMS/FishBase species tables. It stores weekly snapshots as GitHub
Releases. No private farm data is in it.

This module downloads the tables from those releases into a local cache
OUTSIDE this repository (default ``~/.aquaculture-manuscript-mcp/reference-data``,
override with AQUA_REFERENCE_DATA_DIR) and answers lookups from the cache.
Every answer carries its source, citation page and licence, because FAO
and FishBase data are licensed for non-commercial use with attribution.

The archive is incremental: each release's manifest.json names, for every
table, the release that holds its latest version. Sync follows that, and
skips tables whose fingerprint has not changed since the last sync.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd

DEFAULT_REPO = "oceanfarm1992-design/Aquaculture_Data"
_API = "https://api.github.com"
_HEADERS = {"User-Agent": "aquaculture-manuscript-mcp/0.1", "Accept": "application/vnd.github+json"}
_TIMEOUT = httpx.Timeout(30.0, read=300.0)

# Tables synced when none are named. eurostat_aquaculture_production (~190 MB),
# facilities_europe (~60 MB) and companies/facilities_norway are left out:
# they are big or farm-site registers that a manuscript rarely needs. Name
# them in `tables` to sync them anyway.
DEFAULT_TABLES = [
    "fao_aquaculture_production",
    "production_by_country",
    "research_publications",
    "prices_norway_salmon_export",
    "trade_fish_by_country",
]
SPECIES_TABLES = ["species_taxonomy", "species_common_names", "species_profile", "fishbase_records", "species_gbif_summary"]

LICENCES = {
    "fao_aquaculture_production": "FAO FishStat, CC BY-NC-SA 3.0 IGO: non-commercial use, with attribution",
    "production_by_country": "World Bank (FAO data), CC BY 4.0",
    "research_publications": "OpenAlex, CC0",
    "prices_norway_salmon_export": "Statistics Norway, NLOD",
    "trade_fish_by_country": "UN Comtrade terms of use",
    "eurostat_aquaculture_production": "Eurostat, CC BY 4.0",
    "facilities_europe": "EMODnet, CC BY 4.0",
    "facilities_norway": "Fiskeridirektoratet, NLOD",
    "companies_norway": "Brønnøysund Register Centre, NLOD",
    "species_taxonomy": "WoRMS, CC BY 4.0",
    "species_common_names": "WoRMS, CC BY 4.0",
    "species_profile": "FishBase, CC BY-NC: non-commercial use, with attribution",
    "fishbase_records": "FishBase, CC BY-NC: non-commercial use, with attribution",
    "species_gbif_summary": "GBIF, per-dataset licences (CC0, CC BY or CC BY-NC)",
}

CITATION_PAGES = {
    "fao_aquaculture_production": "https://www.fao.org/fishery/en/collection/aquaculture",
    "production_by_country": "https://data.worldbank.org/indicator/ER.FSH.CAPT.MT",
    "research_publications": "https://openalex.org/",
    "prices_norway_salmon_export": "https://www.ssb.no/en/statbank/table/03024",
    "trade_fish_by_country": "https://comtradeplus.un.org/",
    "species_taxonomy": "https://www.marinespecies.org/",
    "species_profile": "https://www.fishbase.se/",
    "fishbase_records": "https://www.fishbase.se/",
}

# FAO FishStat uses the SDMX observation-status codes.
_FAO_FLAGS = {
    "A": "normal value",
    "B": "time series break",
    "E": "estimated value",
    "F": "forecast value",
    "I": "imputed value (FAO estimate where the country did not report)",
    "L": "missing value: data exist but were not collected",
    "M": "missing value: data cannot exist",
    "N": "not significant (below 0.5 of the unit)",
    "O": "missing value",
    "P": "provisional value",
    "Q": "missing value: suppressed",
    "U": "low reliability",
    "X": "from an international organisation",
}

_MEASURES = {
    "Q_tlw": "tonnes live weight",
    "V_USD_1000": "thousand USD",
}


# ---------------------------------------------------------------------------
# Cache location and state
# ---------------------------------------------------------------------------


def cache_dir() -> Path:
    return Path(os.environ.get("AQUA_REFERENCE_DATA_DIR") or Path.home() / ".aquaculture-manuscript-mcp" / "reference-data")


def _repo() -> str:
    return os.environ.get("AQUA_REFERENCE_DATA_REPO", DEFAULT_REPO)


def _state_path() -> Path:
    return cache_dir() / "state.json"


def _load_state() -> dict:
    p = _state_path()
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"repo": _repo(), "tables": {}}


def _save_state(state: dict) -> None:
    p = _state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(p)


def _table_path(table: str) -> Path:
    return cache_dir() / "tables" / f"{table}.csv"


# ---------------------------------------------------------------------------
# GitHub access
# ---------------------------------------------------------------------------


def _client() -> httpx.Client:
    headers = dict(_HEADERS)
    # Optional: a token only raises GitHub's rate limit (60 requests/hour without
    # one). It is read from the environment, never passed through chat.
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.Client(headers=headers, timeout=_TIMEOUT, follow_redirects=True)


def _get_json(client: httpx.Client, url: str) -> dict:
    r = client.get(url)
    if r.status_code == 403 and r.headers.get("x-ratelimit-remaining") == "0":
        raise RuntimeError("GitHub rate limit reached (60 requests/hour without a token). "
                           "Try again later, or set GITHUB_TOKEN in the server's environment.")
    r.raise_for_status()
    return r.json()


def _asset(release: dict, predicate) -> dict | None:
    return next((a for a in release.get("assets", []) if predicate(a["name"])), None)


def _download(client: httpx.Client, url: str, dest: Path) -> None:
    with client.stream("GET", url, headers={"Accept": "application/octet-stream"}) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)


# ---------------------------------------------------------------------------
# Sync and status
# ---------------------------------------------------------------------------


def sync_reference_data(tables: list[str] | None = None, force: bool = False) -> dict:
    """Download the latest version of each table into the local cache.
    Tables whose fingerprint matches the cached copy are skipped unless force."""
    repo = _repo()
    state = _load_state()
    if state.get("repo") != repo:
        state = {"repo": repo, "tables": {}}

    with _client() as client:
        latest = _get_json(client, f"{_API}/repos/{repo}/releases/latest")
        man_asset = _asset(latest, lambda n: n == "manifest.json")
        if man_asset is None:
            raise RuntimeError(f"Release {latest.get('tag_name')} of {repo} has no manifest.json")
        man_resp = client.get(man_asset["browser_download_url"])
        man_resp.raise_for_status()
        manifest = man_resp.json()
        available = manifest.get("tables", {})

        if tables:
            wanted = list(dict.fromkeys(tables))
        else:
            wanted = [t for t in DEFAULT_TABLES + SPECIES_TABLES if t in available]

        report: list[dict] = []
        # Group by the release that holds each table, so each zip is fetched once.
        by_release: dict[str, list[str]] = {}
        for t in wanted:
            info = available.get(t)
            if info is None:
                report.append({"table": t, "status": "not_in_archive",
                               "note": "This table is not in the latest manifest (for species tables: the monthly "
                                       "species run has not been archived yet)."})
                continue
            cached = state["tables"].get(t)
            if not force and cached and cached.get("fingerprint") == info["fingerprint"] and _table_path(t).exists():
                report.append({"table": t, "status": "unchanged", "rows": info.get("rows"), "release": info["release"]})
                continue
            by_release.setdefault(info["release"], []).append(t)

        for tag, tbls in by_release.items():
            rel = _get_json(client, f"{_API}/repos/{repo}/releases/tags/{tag}")
            zip_asset = _asset(rel, lambda n: n.endswith(".zip"))
            if zip_asset is None:
                for t in tbls:
                    report.append({"table": t, "status": "error", "note": f"release {tag} has no zip asset"})
                continue
            (cache_dir() / "tables").mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=cache_dir()) as tmp:
                zpath = Path(tmp) / "release.zip"
                _download(client, zip_asset["browser_download_url"], zpath)
                with zipfile.ZipFile(zpath) as zf:
                    names = set(zf.namelist())
                    for t in tbls:
                        member = f"{t}.csv"
                        if member not in names:
                            report.append({"table": t, "status": "error", "note": f"{member} missing from {tag}"})
                            continue
                        out = _table_path(t)
                        part = out.with_suffix(".part")
                        with zf.open(member) as src, open(part, "wb") as dst:
                            while chunk := src.read(1 << 20):
                                dst.write(chunk)
                        part.replace(out)
                        info = available[t]
                        state["tables"][t] = {"fingerprint": info["fingerprint"], "rows": info.get("rows"),
                                              "release": tag, "synced_at": _now()}
                        _load_table.cache_clear()
                        report.append({"table": t, "status": "downloaded", "rows": info.get("rows"), "release": tag})

    state["latest_release"] = manifest.get("release")
    state["manifest_created"] = manifest.get("created")
    state["synced_at"] = _now()
    _save_state(state)
    return {
        "repo": repo,
        "latest_release": manifest.get("release"),
        "cache_dir": str(cache_dir()),
        "tables": report,
        "available_in_archive": sorted(available),
    }


def reference_data_status() -> dict:
    """What is cached locally, from which release, and its licence."""
    state = _load_state()
    tables = []
    for t, info in sorted(state.get("tables", {}).items()):
        tables.append({"table": t, "rows": info.get("rows"), "release": info.get("release"),
                       "synced_at": info.get("synced_at"), "present": _table_path(t).exists(),
                       "licence": LICENCES.get(t)})
    return {
        "repo": state.get("repo", _repo()),
        "cache_dir": str(cache_dir()),
        "latest_release_at_last_sync": state.get("latest_release"),
        "last_sync": state.get("synced_at"),
        "tables": tables,
        "note": None if tables else "Nothing cached yet. Run sync_reference_data first.",
    }


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

_STR_COLS = {"country_un_code", "species_code", "area_code", "environment_code", "status", "doi", "aphia_id",
             "valid_aphia_id", "spec_code", "fao_code"}


class _TableCache:
    """Tiny cache keyed on (table, file mtime) so a re-sync is picked up."""

    def __init__(self):
        self._store: dict[tuple[str, float], pd.DataFrame] = {}

    def __call__(self, table: str) -> pd.DataFrame:
        path = _table_path(table)
        if not path.exists():
            hint = "" if table in DEFAULT_TABLES else f' with tables=["{table}"]'
            raise FileNotFoundError(f"Reference table '{table}' is not cached. Run sync_reference_data first{hint}.")
        key = (str(path), path.stat().st_mtime)
        if key not in self._store:
            self._store = {k: v for k, v in self._store.items() if k[0] != str(path)}
            header = pd.read_csv(path, nrows=0).columns
            dtypes = {c: "string" for c in header if c in _STR_COLS}
            self._store[key] = pd.read_csv(path, dtype=dtypes, low_memory=False)
        return self._store[key]

    def cache_clear(self) -> None:
        self._store.clear()


_load_table = _TableCache()


def _provenance(table: str, df: pd.DataFrame | None = None) -> dict:
    state = _load_state().get("tables", {}).get(table, {})
    retrieved = None
    if df is not None and "retrieved_at" in df.columns and len(df):
        retrieved = str(df["retrieved_at"].dropna().max()) if df["retrieved_at"].notna().any() else None
    source_release = None
    if df is not None and "source_url" in df.columns and df["source_url"].notna().any():
        m = re.search(r"Aquaculture_(\d{4}\.\d+\.\d+)\.zip", str(df["source_url"].dropna().iloc[0]))
        source_release = f"FAO FishStat Global Aquaculture Production, release {m.group(1)}" if m else None
    return {
        "table": table,
        "source": str(df["source"].dropna().iloc[0]) if df is not None and "source" in df.columns and df["source"].notna().any() else None,
        "source_release": source_release,
        "cite": CITATION_PAGES.get(table),
        "licence": LICENCES.get(table),
        "archive_release": state.get("release"),
        "retrieved_at": retrieved,
        "via": f"https://github.com/{_repo()}",
    }


def _contains(series: pd.Series, text: str) -> pd.Series:
    return series.fillna("").str.contains(re.escape(text.strip()), case=False, regex=True)


# ---------------------------------------------------------------------------
# FAO aquaculture production
# ---------------------------------------------------------------------------


def lookup_aquaculture_production(
    species: str | None = None,
    country: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    measure: str = "Q_tlw",
    environment: str | None = None,
    group_by: str = "year",
    limit: int = 50,
) -> dict:
    """Totals from FAO FishStat aquaculture production.

    species: common or scientific name, or FAO 3-alpha code (partial match on
    names, e.g. "salmo salar", "tilapia", "seaweed" via species_group).
    country: name (partial) or ISO3 code. measure: "Q_tlw" (tonnes live
    weight) or "V_USD_1000". environment: Marine, Brackishwater or Freshwater.
    group_by: year, country, species, environment or country_year.
    """
    group_cols = {
        "year": ["year"],
        "country": ["country"],
        "species": ["scientific_name", "species"],
        "environment": ["environment"],
        "country_year": ["country", "year"],
    }
    if group_by not in group_cols:
        raise ValueError(f"group_by must be one of {sorted(group_cols)}")
    if measure not in _MEASURES:
        raise ValueError(f"measure must be one of {sorted(_MEASURES)}")

    df = _load_table("fao_aquaculture_production")
    mask = df["measure"] == measure
    if species:
        s = species.strip()
        mask &= (_contains(df["species"], s) | _contains(df["scientific_name"], s)
                 | _contains(df["species_group"], s) | (df["species_code"].fillna("").str.upper() == s.upper()))
    if country:
        c = country.strip()
        mask &= (df["country_iso3"].fillna("").str.upper() == c.upper()) | _contains(df["country"], c)
    if environment:
        mask &= _contains(df["environment"], environment)
    if year_from is not None:
        mask &= df["year"] >= year_from
    if year_to is not None:
        mask &= df["year"] <= year_to
    sub = df[mask]

    matched_species = (sub[["species_code", "species", "scientific_name", "species_group"]]
                       .drop_duplicates().sort_values("species").head(25).to_dict("records"))
    matched_countries = sorted(sub["country"].dropna().unique().tolist())

    if sub.empty:
        return {"measure": measure, "unit": _MEASURES[measure], "rows": [], "matched_species": [],
                "matched_countries": [], "note": "No FAO rows match these filters.",
                "provenance": _provenance("fao_aquaculture_production", df)}

    g = group_cols[group_by]
    sub = sub.assign(_flagged=sub["status"].fillna("A").str.upper().ne("A"),
                     _flagged_value=lambda d: d["value"].where(d["_flagged"], 0))
    agg = (sub.groupby(g, dropna=False)
           .agg(value=("value", "sum"), cells=("value", "size"), flagged_cells=("_flagged", "sum"),
                flagged_value=("_flagged_value", "sum"))
           .reset_index())
    if group_by in ("year", "country_year"):
        agg = agg.sort_values(g)
        if group_by == "year":
            agg = agg.tail(limit)
    else:
        agg = agg.sort_values("value", ascending=False).head(limit)
    rows = [{k: _plain(v) for k, v in r.items()} for r in agg.to_dict("records")]

    flags = sub["status"].fillna("A").str.upper().value_counts().to_dict()
    return {
        "measure": measure,
        "unit": _MEASURES[measure],
        "group_by": group_by,
        "year_range": [int(sub["year"].min()), int(sub["year"].max())],
        "rows": rows,
        "total": _plain(sub["value"].sum()),
        "matched_species": matched_species,
        "matched_species_truncated": sub["species_code"].nunique() > 25,
        "matched_countries": matched_countries[:50],
        "status_flags": {str(k): {"cells": int(v), "meaning": _FAO_FLAGS.get(str(k), "unknown code")}
                         for k, v in flags.items()},
        "note": ("Check matched_species before quoting a total: a partial name, or a group such as 'tilapia', can "
                 "match several species. flagged_cells / flagged_value count cells FAO did not mark as normal "
                 "(e.g. imputed or estimated); say so in the text when they are a large share. Cite FAO FishStat "
                 "with the release year (in provenance.source_release)."),
        "provenance": _provenance("fao_aquaculture_production", df),
    }


def _plain(v):
    """numpy/pandas scalars to plain JSON types."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if hasattr(v, "item"):
        v = v.item()
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, float):
        return round(v, 3)
    return v


# ---------------------------------------------------------------------------
# Research publications (OpenAlex)
# ---------------------------------------------------------------------------


def search_reference_publications(
    query: str,
    year_from: int | None = None,
    open_access_only: bool = False,
    work_type: str | None = None,
    limit: int = 10,
) -> dict:
    """Search cached OpenAlex works by words in title and topics (all words
    must appear). Results are candidates: verify each DOI with
    resolve_doi_metadata and read the paper before citing it."""
    df = _load_table("research_publications")
    words = [w for w in re.split(r"\s+", query.strip()) if w]
    if not words:
        raise ValueError("query is empty")
    text = df["title"].fillna("") + " " + df["topics"].fillna("")
    mask = pd.Series(True, index=df.index)
    for w in words:
        mask &= text.str.contains(re.escape(w), case=False, regex=True)
    if year_from is not None:
        mask &= pd.to_numeric(df["publication_year"], errors="coerce") >= year_from
    if open_access_only:
        mask &= df["is_open_access"].astype(str).str.lower() == "true"
    if work_type:
        mask &= df["type"].fillna("").str.lower() == work_type.lower()
    sub = df[mask].sort_values(["cited_by_count", "publication_date"], ascending=[False, False])

    cols = ["doi", "title", "publication_year", "type", "journal", "authors", "cited_by_count",
            "is_open_access", "open_access_url"]
    results = [{k: _plain(v) for k, v in r.items()} for r in sub[cols].head(limit).to_dict("records")]
    return {
        "query": query,
        "matches": int(len(sub)),
        "results": results,
        "note": ("The archive holds recent works only (it is filled from a rolling window each day), so this is "
                 "not a full literature search; use search_citations for older work. Verify each DOI with "
                 "resolve_doi_metadata, and read the paper, before citing it."),
        "provenance": _provenance("research_publications", df),
    }


# ---------------------------------------------------------------------------
# Species reference (WoRMS / FishBase), when the species tables are archived
# ---------------------------------------------------------------------------

_PROFILE_KEYS = ["Length", "LTypeMaxM", "Weight", "LongevityWild", "DepthRangeShallow", "DepthRangeDeep",
                 "Fresh", "Brack", "Saltwater", "UsedforAquaculture", "Vulnerability"]


def lookup_species_reference(scientific_name: str) -> dict:
    """Taxonomy (WoRMS) and biology (FishBase growth and length-weight
    parameters, maximum size) for one species, from the monthly species
    tables of the archive."""
    name = scientific_name.strip()
    missing = [t for t in ("species_taxonomy", "species_profile", "fishbase_records") if not _table_path(t).exists()]
    if "species_taxonomy" in missing:
        return {"scientific_name": name, "found": False,
                "note": ("The species tables are not cached. They come from Aquaculture_Data's monthly species run; "
                         "run sync_reference_data and check its report. If they show not_in_archive, run the "
                         "'Scrape data' workflow there with the tables box set to 'species' so they get archived.")}

    tax = _load_table("species_taxonomy")
    name_col = next(c for c in ("scientific_name", "valid_name", "name") if c in tax.columns)
    hit = tax[tax[name_col].fillna("").str.lower() == name.lower()]
    if hit.empty:
        hit = tax[_contains(tax[name_col], name)]
    if hit.empty:
        return {"scientific_name": name, "found": False,
                "note": "Not in the archive's species list. Add it to species.txt in Aquaculture_Data to collect it."}
    row = hit.iloc[0]
    out: dict = {
        "scientific_name": name,
        "found": True,
        "taxonomy": {k: _plain(v) for k, v in row.drop(labels=[c for c in row.index if c in
                     ("source", "source_url", "record_url", "reference_url", "retrieved_at", "row_hash")],
                     errors="ignore").items()},
        "provenance": [_provenance("species_taxonomy", tax)],
    }

    spec_code = row.get("fishbase_id")
    if spec_code is not None and not pd.isna(spec_code) and "species_profile" not in missing:
        spec_code = str(spec_code).split(".")[0]
        prof = _load_table("species_profile")
        p = prof[prof["spec_code"].astype(str).str.split(".").str[0] == spec_code]
        if not p.empty:
            data = _json(p.iloc[0].get("data"))
            out["profile"] = {k: data.get(k) for k in _PROFILE_KEYS if k in data}
            out["provenance"].append(_provenance("species_profile", prof))
        if "fishbase_records" not in missing:
            fb = _load_table("fishbase_records")
            recs = fb[fb["spec_code"].astype(str).str.split(".").str[0] == spec_code]
            for table, keys in (("popgrowth", ["Loo", "K", "to", "M", "TempPreferred", "Locality"]),
                                ("poplw", ["a", "b", "LengthMin", "LengthMax", "Type", "Locality"])):
                rows = [_json(d) for d in recs[recs["fb_table"] == table]["data"].head(20)]
                out[table] = [{k: r.get(k) for k in keys if k in r} for r in rows]
            out["provenance"].append(_provenance("fishbase_records", fb))
    out["note"] = ("FishBase values are population-specific estimates: quote the locality and cite FishBase "
                   "(Froese & Pauly, version and date) when comparing your own growth figures to them.")
    return out


def _json(v) -> dict:
    if isinstance(v, dict):
        return v
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return {}
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return {}
