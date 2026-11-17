"""Aquaculture is not only fish: the data tools must work for seaweeds,
corals and molluscs, whose growth, losses and cycles are recorded
differently. All datasets here are synthetic, built with known effects."""

import math

import numpy as np
import pandas as pd
import pytest

from aquaculture_manuscript_mcp import species_groups
from aquaculture_manuscript_mcp.tools import calculators, farm_data, planning


# ---------------------------------------------------------------------------
# Seaweed longlines: biomass per line, light-driven growth, partial harvests
# ---------------------------------------------------------------------------

SEAWEED_ROLES = {"date": "Date", "unit": "Line ID", "species": "Species", "event": "Event", "temperature_c": "Temp (C)",
                 "light_par": "PAR", "nitrate_mg_l": "Nitrate (mg/L)", "unit_biomass_kg": "Fresh weight (kg/line)"}


def _seaweed(tmp_path, record_harvests=True):
    rng = np.random.default_rng(11)
    rows = []
    for line in range(8):
        shade = 0.5 + line / 7  # deeper/shaded lines get less light
        biomass = 2.0
        for i, d in enumerate(pd.date_range("2024-01-01", periods=360, freq="D")):
            par = shade * (500 + 300 * math.sin(2 * math.pi * i / 365)) + rng.normal(0, 20)
            event = ""
            if i > 0 and i % 63 == 0:
                biomass = 2.0  # partial harvest back to seed biomass
                event = "partial harvest"
            biomass *= math.exp(0.00006 * par)  # growth rises with light
            rows.append({"Date": d.date().isoformat(), "Line ID": f"L{line}", "Species": "Gracilaria",
                         "Event": event if record_harvests else "", "Temp (C)": round(27 + rng.normal(0, 0.5), 1),
                         "PAR": round(par, 1), "Nitrate (mg/L)": round(0.3 + rng.normal(0, 0.05), 3),
                         "Fresh weight (kg/line)": round(biomass, 3) if i % 7 == 0 else None})
    path = tmp_path / "seaweed.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    return str(path)


def test_seaweed_column_roles_are_suggested(tmp_path):
    s = farm_data.suggest_column_roles(_seaweed(tmp_path))["suggested_column_roles"]
    assert s == SEAWEED_ROLES


def test_seaweed_metrics_use_biomass_and_harvest_cycles_without_fcr(tmp_path):
    m = farm_data.compute_performance_metrics(_seaweed(tmp_path), SEAWEED_ROLES)
    assert m["growth_measure"] == "unit_biomass_kg"
    assert m["cleaning_log"]["production_cycles_per_unit"]["L0"] == 6  # harvests at days 63..315
    assert all(iv["end_value"] > iv["start_value"] for iv in m["intervals"])  # no interval spans a harvest
    assert not any(iv.get("fcr") for iv in m["intervals"])
    assert any("No feed column" in n for n in m["notes"]) and any("No stock count" in n for n in m["notes"])
    iv = m["intervals"][0]
    assert iv["sgr"] == pytest.approx((math.log(iv["end_value"]) - math.log(iv["start_value"])) / iv["days"] * 100)


def test_seaweed_opportunities_find_light_and_skip_fish_scans(tmp_path):
    r = farm_data.discover_research_opportunities(_seaweed(tmp_path), SEAWEED_ROLES)
    ids = {c["id"] for c in r["candidates"]}
    skipped = {s["id"] for s in r["skipped_candidates"]}
    assert "environment_growth" in ids
    assert {"thermal_mortality", "species_survival", "temperature_fcr"} <= skipped
    env = next(c for c in r["candidates"] if c["id"] == "environment_growth")
    assert env["evidence"]["Gracilaria"]["light_par"]["correlation"]["spearman_rho"] > 0.5


def test_unrecorded_harvest_is_flagged(tmp_path):
    q = farm_data.check_data_quality(_seaweed(tmp_path, record_harvests=False), SEAWEED_ROLES)
    assert any(i["check"] == "measure_decrease" and "unit_biomass_kg" in i["detail"] for i in q["issues"])
    q2 = farm_data.check_data_quality(_seaweed(tmp_path), SEAWEED_ROLES)
    assert not any(i["check"] == "measure_decrease" for i in q2["issues"])
    assert any(i["check"] == "cycle_events" for i in q2["issues"])


# ---------------------------------------------------------------------------
# Coral nursery tables: fragment area, fragment losses rising with heat
# ---------------------------------------------------------------------------

def _coral(tmp_path):
    rng = np.random.default_rng(4)
    rows = []
    for t in range(6):
        frags, area = 200, 5.0
        for i, d in enumerate(pd.date_range("2024-01-01", periods=365, freq="D")):
            temp = 28 + 3 * math.sin(2 * math.pi * (i - 100) / 365) + rng.normal(0, 0.3)
            dead = int(rng.binomial(frags, 0.0005 + 0.01 * max(0.0, temp - 30)))
            area *= math.exp(0.004)
            rows.append({"Date": d.date().isoformat(), "Nursery table": f"T{t}", "Species": "Acropora",
                         "Temp (C)": round(temp, 2), "Dead fragments": dead, "Fragments": frags,
                         "Area (cm2)": round(area, 2) if i % 30 == 0 else None})
            frags -= dead
    path = tmp_path / "coral.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    return str(path)


def test_coral_nursery_area_growth_and_heat_losses(tmp_path):
    path = _coral(tmp_path)
    roles = farm_data.suggest_column_roles(path)["suggested_column_roles"]
    assert roles == {"date": "Date", "unit": "Nursery table", "species": "Species", "temperature_c": "Temp (C)",
                     "mortality_count": "Dead fragments", "area_cm2": "Area (cm2)", "stock_count": "Fragments"}
    m = farm_data.compute_performance_metrics(path, roles)
    assert m["growth_measure"] == "area_cm2"
    assert m["intervals"][0]["sgr"] == pytest.approx(0.4, abs=0.01)
    assert all(0 <= u["mean_survival_pct"] <= 100 for u in m["per_unit"])
    r = farm_data.discover_research_opportunities(path, roles, high_temperature_threshold_c=30.0)
    thermal = next(c for c in r["candidates"] if c["id"] == "thermal_mortality")
    assert thermal["evidence"]["Acropora"]["hot_vs_other_days"]["ratio"] > 2


# ---------------------------------------------------------------------------
# Oyster bags: shell length only
# ---------------------------------------------------------------------------

def test_bivalve_shell_length_is_used_when_it_is_the_only_measure(tmp_path):
    rows = []
    for b in range(4):
        length = 20.0
        for i, d in enumerate(pd.date_range("2024-03-01", periods=120, freq="D")):
            chl = 2 + b + 0.5 * math.sin(i / 10)
            length += 0.05 * chl
            rows.append({"Date": d.date().isoformat(), "Bag": f"B{b}", "Species": "Oyster", "Chlorophyll a (ug/L)": round(chl, 2),
                         "Shell length (mm)": round(length, 2) if i % 14 == 0 else None})
    path = tmp_path / "oyster.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    roles = farm_data.suggest_column_roles(str(path))["suggested_column_roles"]
    assert roles["unit"] == "Bag" and roles["length_mm"] == "Shell length (mm)" and roles["chlorophyll_a_ug_l"] == "Chlorophyll a (ug/L)"
    m = farm_data.compute_performance_metrics(str(path), roles)
    assert m["growth_measure"] == "length_mm"
    assert m["intervals"][0]["absolute_growth_per_day"] > 0


# ---------------------------------------------------------------------------
# Reference, calculators, roles
# ---------------------------------------------------------------------------

def test_species_groups_cover_non_fish_aquaculture():
    groups = species_groups.list_species_groups()
    for g in ("finfish", "crustaceans", "bivalves", "gastropods", "cephalopods", "echinoderms", "seaweeds", "microalgae", "corals", "sponges"):
        assert g in groups
    assert groups["seaweeds"]["fcr_applicable"] is False and groups["bivalves"]["fed"] is False
    assert any("sea cucumber" in e for e in groups["echinoderms"]["examples"])
    for spec in groups.values():
        for m in spec["growth_measures"]:
            assert m.split(" ")[0] in farm_data.ROLES
        for e in spec["key_environment_roles"]:
            assert e in farm_data.ROLES
    with pytest.raises(ValueError, match="unknown group"):
        species_groups.list_species_groups("dragons")


def test_growth_rates_for_any_measure():
    r = calculators.calculate_growth_rates(2.0, 2.0 * math.e, 100, "biomass")
    assert r["specific_growth_rate_percent_per_day"] == pytest.approx(1.0)
    assert "RGR" in r["note"]
    assert calculators.calculate_growth_rates(10, 20, 10, "length")["absolute_growth_per_day"] == pytest.approx(1.0)
    with pytest.raises(ValueError):
        calculators.calculate_growth_rates(1, 2, 10, "mood")


def test_role_alias_conflict_is_rejected(farm_csv):
    with pytest.raises(ValueError, match="given twice"):
        farm_data.check_data_quality(farm_csv, {"unit": "Cage", "cage": "Cage"})
