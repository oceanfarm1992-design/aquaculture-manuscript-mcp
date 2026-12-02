"""Offline tests for the Aquaculture_Data reference-data tools.

GitHub is replaced by an httpx MockTransport that serves two fake releases:
the latest one holds research_publications and a manifest that points to an
older release for fao_aquaculture_production, as the real incremental
archive does."""

import io
import json
import zipfile

import httpx
import pandas as pd
import pytest

from aquaculture_manuscript_mcp.tools import reference_data as rd

REPO = "oceanfarm1992-design/Aquaculture_Data"

FAO_CSV = """country_un_code,country_iso3,country,species_code,species,scientific_name,species_group,area_code,area,environment_code,environment,measure,year,value,status,cell_key,source,source_url,record_url,reference_url,retrieved_at
578,NOR,Norway,SAL,Atlantic salmon,Salmo salar,"Salmons, trouts, smelts",27,"Atlantic, Northeast",MA,Marine,Q_tlw,2021,1500000,,k1,FAO FishStat Global Aquaculture Production,u,,https://www.fao.org/fishery/en/collection/aquaculture,2026-11-09T11:43:51Z
578,NOR,Norway,SAL,Atlantic salmon,Salmo salar,"Salmons, trouts, smelts",27,"Atlantic, Northeast",MA,Marine,Q_tlw,2022,1600000,E,k2,FAO FishStat Global Aquaculture Production,u,,https://www.fao.org/fishery/en/collection/aquaculture,2026-11-09T11:43:51Z
152,CHL,Chile,SAL,Atlantic salmon,Salmo salar,"Salmons, trouts, smelts",87,"Pacific, Southeast",MA,Marine,Q_tlw,2022,700000,,k3,FAO FishStat Global Aquaculture Production,u,,https://www.fao.org/fishery/en/collection/aquaculture,2026-11-09T11:43:51Z
578,NOR,Norway,SAL,Atlantic salmon,Salmo salar,"Salmons, trouts, smelts",27,"Atlantic, Northeast",MA,Marine,V_USD_1000,2022,9000000,,k4,FAO FishStat Global Aquaculture Production,u,,https://www.fao.org/fishery/en/collection/aquaculture,2026-11-09T11:43:51Z
360,IDN,Indonesia,SWX,Seaweeds nei,Algae,Red seaweeds,71,"Pacific, Western Central",MA,Marine,Q_tlw,2022,9000000,,k5,FAO FishStat Global Aquaculture Production,u,,https://www.fao.org/fishery/en/collection/aquaculture,2026-11-09T11:43:51Z
"""

PUBS_CSV = """openalex_id,doi,title,publication_year,publication_date,type,language,journal,authors,institutions,countries,topics,cited_by_count,is_open_access,open_access_url,landing_page_url,source,source_url,record_url,reference_url,retrieved_at
W1,https://doi.org/10.1/a,Sea lice control in Atlantic salmon farms,2026,2026-10-01,article,en,Aquaculture,A B,,NO,Parasites,12,True,https://x,https://x,OpenAlex (scholarly works),u,,https://openalex.org/,2026-11-23T12:57:22Z
W2,https://doi.org/10.1/b,Tilapia growth on insect meal,2026,2026-10-02,article,en,Aquaculture Reports,C D,,EG,Feed; nutrition,3,False,,https://y,OpenAlex (scholarly works),u,,https://openalex.org/,2026-11-23T12:57:22Z
W3,https://doi.org/10.1/c,Salmon lice counts dataset,2025,2025-09-02,dataset,en,Zenodo,E F,,NO,Parasites,0,True,https://z,https://z,OpenAlex (scholarly works),u,,https://openalex.org/,2026-11-23T12:57:22Z
"""


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return buf.getvalue()


def _archive(fao_fingerprint="f1"):
    manifest = {
        "release": "data-new",
        "created": "2026-11-23T13:12:54Z",
        "tables": {
            "fao_aquaculture_production": {"fingerprint": fao_fingerprint, "rows": 5, "release": "data-old"},
            "research_publications": {"fingerprint": "p1", "rows": 3, "release": "data-new"},
        },
    }
    files = {
        "/manifest.json": json.dumps(manifest).encode(),
        "/new.zip": _zip({"research_publications.csv": PUBS_CSV}),
        "/old.zip": _zip({"fao_aquaculture_production.csv": FAO_CSV}),
    }
    base = "https://dl.example"
    releases = {
        "data-new": {"tag_name": "data-new", "assets": [
            {"name": "manifest.json", "browser_download_url": f"{base}/manifest.json"},
            {"name": "aquaculture-data-new.zip", "browser_download_url": f"{base}/new.zip"}]},
        "data-old": {"tag_name": "data-old", "assets": [
            {"name": "aquaculture-data-old.zip", "browser_download_url": f"{base}/old.zip"}]},
    }
    return releases, files


@pytest.fixture
def github(monkeypatch, tmp_path):
    """Serve the fake archive; returns the list of requested URLs."""
    monkeypatch.setenv("AQUA_REFERENCE_DATA_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("AQUA_REFERENCE_DATA_REPO", raising=False)
    rd._load_table.cache_clear()
    state = {"archive": _archive(), "requests": []}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        state["requests"].append(url)
        releases, files = state["archive"]
        if url == f"{rd._API}/repos/{REPO}/releases/latest":
            return httpx.Response(200, json=releases["data-new"])
        prefix = f"{rd._API}/repos/{REPO}/releases/tags/"
        if url.startswith(prefix):
            return httpx.Response(200, json=releases[url[len(prefix):]])
        if url.startswith("https://dl.example"):
            return httpx.Response(200, content=files[request.url.path])
        return httpx.Response(404)

    monkeypatch.setattr(rd, "_client", lambda: httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True))
    return state


def test_sync_follows_manifest_to_older_release(github):
    out = rd.sync_reference_data()
    status = {t["table"]: t["status"] for t in out["tables"]}
    assert status == {"fao_aquaculture_production": "downloaded", "research_publications": "downloaded"}
    assert any(u.endswith("/releases/tags/data-old") for u in github["requests"])
    assert rd._table_path("fao_aquaculture_production").exists()
    assert rd._table_path("research_publications").parent.parent == rd.cache_dir()


def test_second_sync_skips_unchanged_and_refetches_changed(github):
    rd.sync_reference_data()
    github["requests"].clear()
    out = rd.sync_reference_data()
    assert {t["status"] for t in out["tables"]} == {"unchanged"}
    assert not any("dl.example/old.zip" in u for u in github["requests"])

    github["archive"] = _archive(fao_fingerprint="f2")
    out = rd.sync_reference_data()
    status = {t["table"]: t["status"] for t in out["tables"]}
    assert status["fao_aquaculture_production"] == "downloaded"
    assert status["research_publications"] == "unchanged"


def test_unknown_table_reported_not_raised(github):
    out = rd.sync_reference_data(tables=["species_profile"])
    assert out["tables"][0]["status"] == "not_in_archive"


def test_status_before_and_after_sync(github):
    assert rd.reference_data_status()["tables"] == []
    rd.sync_reference_data()
    st = rd.reference_data_status()
    assert {t["table"] for t in st["tables"]} == {"fao_aquaculture_production", "research_publications"}
    assert all(t["present"] and t["licence"] for t in st["tables"])


def test_lookup_before_sync_explains(github):
    with pytest.raises(FileNotFoundError, match="sync_reference_data"):
        rd.lookup_aquaculture_production(species="salmon")


def test_production_by_year_and_country(github):
    rd.sync_reference_data()
    out = rd.lookup_aquaculture_production(species="Salmo salar", group_by="year")
    # A blank status counts as normal ("A"); the 2022 Norway cell is flagged E.
    assert out["rows"] == [{"year": 2021, "value": 1500000, "cells": 1, "flagged_cells": 0, "flagged_value": 0},
                           {"year": 2022, "value": 2300000, "cells": 2, "flagged_cells": 1, "flagged_value": 1600000}]
    assert out["unit"] == "tonnes live weight"
    assert out["status_flags"] == {"A": {"cells": 2, "meaning": "normal value"},
                                   "E": {"cells": 1, "meaning": "estimated value"}}
    assert out["provenance"]["licence"].startswith("FAO FishStat, CC BY-NC-SA")
    assert out["provenance"]["archive_release"] == "data-old"

    by_country = rd.lookup_aquaculture_production(species="atlantic salmon", year_from=2022, group_by="country")
    assert [r["country"] for r in by_country["rows"]] == ["Norway", "Chile"]

    nor = rd.lookup_aquaculture_production(country="NOR", measure="V_USD_1000")
    assert nor["total"] == 9000000 and nor["unit"] == "thousand USD"


def test_production_matches_species_group_for_seaweed(github):
    rd.sync_reference_data()
    out = rd.lookup_aquaculture_production(species="seaweed", group_by="country")
    assert out["rows"][0]["country"] == "Indonesia"
    assert out["matched_species"][0]["species_code"] == "SWX"


def test_production_no_match_and_bad_args(github):
    rd.sync_reference_data()
    assert rd.lookup_aquaculture_production(species="unicorn")["rows"] == []
    with pytest.raises(ValueError):
        rd.lookup_aquaculture_production(group_by="month")
    with pytest.raises(ValueError):
        rd.lookup_aquaculture_production(measure="kg")


def test_search_publications(github):
    rd.sync_reference_data()
    out = rd.search_reference_publications("salmon lice")
    # Two works mention salmon lice; the more cited one comes first.
    assert out["matches"] == 2 and [r["doi"][-1] for r in out["results"]] == ["a", "c"]
    assert rd.search_reference_publications("lice", work_type="dataset")["results"][0]["doi"].endswith("/c")
    assert rd.search_reference_publications("tilapia", open_access_only=True)["matches"] == 0
    assert rd.search_reference_publications("parasites", year_from=2026)["matches"] == 1
    assert "resolve_doi_metadata" in out["note"]


def test_species_reference_missing_tables_explains(github):
    out = rd.lookup_species_reference("Salmo salar")
    assert out["found"] is False and "species" in out["note"]


def test_species_reference_from_cached_tables(github):
    tables = rd.cache_dir() / "tables"
    tables.mkdir(parents=True)
    pd.DataFrame([{"aphia_id": "127186", "scientific_name": "Salmo salar", "authority": "Linnaeus, 1758",
                   "fishbase_id": "236", "fao_code": "SAL", "source": "WoRMS", "retrieved_at": "2026-11-01"}]
                 ).to_csv(tables / "species_taxonomy.csv", index=False)
    pd.DataFrame([{"spec_code": "236", "data": json.dumps({"Length": 150, "Weight": 46800, "UsedforAquaculture": "commercial"})}]
                 ).to_csv(tables / "species_profile.csv", index=False)
    pd.DataFrame([{"fb_table": "popgrowth", "row_key": "1", "spec_code": "236",
                   "data": json.dumps({"Loo": 110.0, "K": 0.3, "Locality": "Norway"})},
                  {"fb_table": "poplw", "row_key": "2", "spec_code": "236",
                   "data": json.dumps({"a": 0.0107, "b": 3.0, "Locality": "Scotland"})}]
                 ).to_csv(tables / "fishbase_records.csv", index=False)

    out = rd.lookup_species_reference("salmo salar")
    assert out["found"] and out["taxonomy"]["authority"] == "Linnaeus, 1758"
    assert "retrieved_at" not in out["taxonomy"]
    assert out["profile"] == {"Length": 150, "Weight": 46800, "UsedforAquaculture": "commercial"}
    assert out["popgrowth"] == [{"Loo": 110.0, "K": 0.3, "Locality": "Norway"}]
    assert out["poplw"][0]["b"] == 3.0
    assert not rd.lookup_species_reference("Gadus morhua")["found"]


@pytest.mark.asyncio
async def test_tools_round_trip_through_mcp(github):
    from aquaculture_manuscript_mcp.server import mcp

    await mcp.call_tool("sync_reference_data", {})
    for name, args in [("reference_data_status", {}),
                       ("lookup_aquaculture_production", {"species": "salmon", "group_by": "country_year"}),
                       ("search_reference_publications", {"query": "salmon"}),
                       ("lookup_species_reference", {"scientific_name": "Salmo salar"})]:
        assert await mcp.call_tool(name, args) is not None
