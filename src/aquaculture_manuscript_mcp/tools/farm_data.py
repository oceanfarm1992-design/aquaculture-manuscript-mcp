"""Farm-record intelligence: load, profile, quality-check, and scan
operational aquaculture data (Excel/CSV) for candidate research questions.

Works for any cultured organism — finfish, crustaceans, molluscs, sea
cucumbers, seaweeds, corals, sponges and others (see species_groups.py).
The "unit" is whatever is managed and replicated: a cage, tank, pond,
raceway, longline, raft, rack, bag, nursery table or photobioreactor.

Backs the Data Intelligence Agent and the Research Opportunity Discovery
Agent. Every number comes from pandas/scipy here, never from a model's guess.

Two rules shape every output:

1. Column meaning is never assumed silently. Farms name columns differently,
   so analysis functions take a ``column_roles`` mapping {role: column}. Use
   ``suggest_column_roles`` for a starting guess, then confirm it with the
   person who owns the data.
2. Operational data are observational. Everything ``discover_research_opportunities``
   returns is a *candidate association*, labelled as such, with data
   sufficiency, likely confounders and the caveat that repeated records from
   one unit are autocorrelated. A candidate is a reason to design a study,
   not a finding.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats

from aquaculture_manuscript_mcp.tools import calculators

# Canonical roles the analysis functions understand.
ROLES: dict[str, str] = {
    "date": "Record date (daily rows, or sampling date)",
    "unit": "Culture unit: cage, tank, pond, raceway, longline, raft, rack, bag, nursery table, bioreactor (the experimental or production unit)",
    "species": "Species or strain",
    "batch": "Stocking batch / cohort / seed lot",
    "event": "Management event text, e.g. stocking, harvest, partial harvest, outplant, transfer, grading, reseeding. Stocking/harvest-type events start a new production cycle",
    "temperature_c": "Water temperature (°C)",
    "salinity_ppt": "Salinity (ppt / PSU)",
    "do_mg_l": "Dissolved oxygen (mg/L)",
    "ph": "pH",
    "light_par": "Light, PAR (µmol photons m⁻² s⁻¹) or as recorded — state units",
    "nitrate_mg_l": "Nitrate (mg/L, state if as N)",
    "phosphate_mg_l": "Phosphate (mg/L, state if as P)",
    "ammonia_mg_l": "Total ammonia nitrogen (mg/L)",
    "chlorophyll_a_ug_l": "Chlorophyll-a (µg/L), a proxy for phytoplankton food for filter feeders",
    "turbidity_ntu": "Turbidity (NTU) or as recorded",
    "alkalinity": "Total alkalinity, units as recorded (mg/L CaCO3, dKH or µmol/kg — state which)",
    "feed_kg": "Feed given (kg). Leave unmapped for unfed culture (seaweeds, bivalves in open water)",
    "mortality_count": "Dead individuals or lost fragments recorded",
    "individual_weight_g": "Mean individual weight at sampling (g): fish ABW, shrimp, abalone, sea cucumber, seaweed cutting, coral buoyant weight",
    "length_mm": "Mean length at sampling (mm): shell length/height, carapace length, total length, coral linear extension",
    "area_cm2": "Mean surface or planar area at sampling (cm²), e.g. coral fragments",
    "unit_biomass_kg": "Standing biomass of the whole unit (kg): seaweed fresh weight per line, bivalves per bag",
    "stock_count": "Live individuals or fragments in the unit",
    "stocking_density_kg_m3": "Stocking density (kg/m³) or as recorded",
    "cost": "Operational cost for the row (currency stated by the user)",
}

# Older role names from earlier versions, still accepted.
ROLE_ALIASES: dict[str, str] = {
    "cage": "unit",
    "abw_g": "individual_weight_g",
    "fish_count": "stock_count",
    "biomass_kg": "unit_biomass_kg",
}

# Growth measures in order of preference when none is specified.
GROWTH_MEASURES: dict[str, str] = {
    "individual_weight_g": "weight",
    "unit_biomass_kg": "biomass",
    "area_cm2": "area",
    "length_mm": "length",
}

ENV_ROLES = [
    "temperature_c", "salinity_ppt", "do_mg_l", "ph", "light_par", "nitrate_mg_l", "phosphate_mg_l",
    "ammonia_mg_l", "chlorophyll_a_ug_l", "turbidity_ntu", "alkalinity", "stocking_density_kg_m3",
]

# Event text that marks the end of one production cycle and start of the next.
CYCLE_BOUNDARY_WORDS = ("stock", "harvest", "outplant", "transplant", "seed", "transfer", "grading", "split", "thinning", "restart", "inocul")

# Keyword heuristics for suggest_column_roles (lower-case substring match),
# in priority order: a column is taken by the first role that matches.
_ROLE_KEYWORDS: dict[str, list[str]] = {
    "date": ["date", "day", "time"],
    "cost": ["cost", "expense"],
    "unit": ["cage", "tank", "pond", "net", "unit", "pen", "longline", "line no", "line id", "raft", "rack", "bag", "basket",
             "raceway", "nursery", "table", "plot", "reactor"],
    "species": ["species", "organism", "taxon", "fish type", "crop", "sp."],
    "batch": ["batch", "cohort", "lot", "stocking id", "seed lot"],
    "event": ["event", "activity", "operation"],
    "temperature_c": ["temp", "wt_c", "°c", "deg"],
    "salinity_ppt": ["salin", "ppt", "psu"],
    "do_mg_l": ["do_", "do ", "dissolved", "oxygen", "o2"],
    "ph": [],  # exact match only, see _exact
    "light_par": ["light", "irradiance", "photon"],
    "nitrate_mg_l": ["nitrate", "no3"],
    "phosphate_mg_l": ["phosphate", "po4"],
    "ammonia_mg_l": ["ammonia", "nh4", "nh3"],
    "chlorophyll_a_ug_l": ["chlorophyll", "chl-a", "chl a"],
    "turbidity_ntu": ["turbid", "ntu"],
    "alkalinity": ["alkalin", "dkh"],
    "feed_kg": ["feed"],
    "mortality_count": ["mort", "dead", "death", "loss"],
    "individual_weight_g": ["abw", "body weight", "avg weight", "average weight", "mean weight", "individual weight", "buoyant weight"],
    "length_mm": ["length", "shell", "carapace", "extension"],
    "area_cm2": ["area", "surface"],
    "unit_biomass_kg": ["biomass", "fresh weight", "wet weight", "standing crop"],
    "stock_count": ["count", "number of fish", "no. fish", "stock no", "live fish", "population", "fragments", "individuals", "explants"],
    "stocking_density_kg_m3": ["density"],
}
_EXACT = {"ph": ("ph", "p h"), "light_par": ("par",), "ammonia_mg_l": ("tan",)}

# Physically plausible bounds (NOT optimal ranges). A value outside these is
# almost certainly a recording/entry error, whatever the organism.
PLAUSIBLE_RANGES: dict[str, tuple[float | None, float | None]] = {
    "temperature_c": (-2.0, 40.0),
    "salinity_ppt": (0.0, 60.0),
    "do_mg_l": (0.0, 25.0),
    "ph": (4.0, 10.5),
    "light_par": (0.0, 3000.0),
    "nitrate_mg_l": (0.0, None),
    "phosphate_mg_l": (0.0, None),
    "ammonia_mg_l": (0.0, None),
    "chlorophyll_a_ug_l": (0.0, None),
    "turbidity_ntu": (0.0, None),
    "alkalinity": (0.0, None),
    "feed_kg": (0.0, None),
    "mortality_count": (0.0, None),
    "individual_weight_g": (0.0, None),
    "length_mm": (0.0, None),
    "area_cm2": (0.0, None),
    "unit_biomass_kg": (0.0, None),
    "stock_count": (0.0, None),
    "stocking_density_kg_m3": (0.0, 200.0),
}

TEXT_ROLES = ("date", "unit", "species", "batch", "event")
NUMERIC_ROLES = [r for r in ROLES if r not in TEXT_ROLES]

# Interval FCR is reported only when biomass gain is at least this fraction of
# start biomass; below it the ratio is numerically unstable (gain ~ 0).
MIN_GAIN_FRACTION_FOR_FCR = 0.005

SEASONS = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
           6: "summer", 7: "summer", 8: "summer", 9: "autumn", 10: "autumn", 11: "autumn"}

OBSERVATIONAL_CAVEAT = (
    "Observational farm data: this is an association, not evidence of cause. "
    "Repeated records from the same culture unit are autocorrelated, so p-values "
    "computed on daily rows overstate certainty. Treat as a candidate for a "
    "designed study, not a finding."
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _py(value):
    """Convert numpy/pandas scalars and containers to JSON-safe Python."""
    if isinstance(value, dict):
        return {str(k): _py(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_py(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        f = float(value)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, (pd.Timestamp,)):
        return value.date().isoformat()
    if value is pd.NaT or value is pd.NA:
        return None
    return value


def _row_examples(frame: pd.DataFrame, cols: list[str], limit: int = 5) -> list[dict]:
    """Example records with the spreadsheet row number ("row": header is
    row 1, so data row index i is row i + 2) for corrections by row."""
    cols = [c for c in dict.fromkeys(cols) if c in frame.columns]
    out = frame[cols].head(limit).copy()
    out.insert(0, "row", out.index + 2)
    return out.to_dict("records")


def load_table(path: str, sheet: str | None = None) -> pd.DataFrame:
    """Load a CSV or Excel file into a DataFrame."""
    p = Path(path)
    if not p.exists():
        raise ValueError(f"file not found: {path}")
    suffix = p.suffix.lower()
    if suffix in (".csv", ".txt"):
        return pd.read_csv(p)
    if suffix in (".xlsx", ".xlsm", ".xls"):
        return pd.read_excel(p, sheet_name=sheet or 0)
    raise ValueError(f"unsupported file type '{suffix}' — use .csv, .xlsx, .xlsm or .xls")


def normalize_roles(column_roles: dict[str, str]) -> dict[str, str]:
    """Translate older role names (cage, abw_g, fish_count, biomass_kg) to
    the current ones and reject unknown roles."""
    out: dict[str, str] = {}
    for role, col in column_roles.items():
        canon = ROLE_ALIASES.get(role, role)
        if canon not in ROLES:
            raise ValueError(f"unknown role(s) ['{role}']. Known roles: {sorted(ROLES)}")
        if canon in out:
            raise ValueError(f"role '{canon}' given twice (directly and via the alias '{role}')")
        out[canon] = col
    return out


def _canonical(df: pd.DataFrame, column_roles: dict[str, str]) -> pd.DataFrame:
    """Frame with canonical role names, parsed dates and numeric columns."""
    roles = normalize_roles(column_roles)
    missing_cols = sorted(c for c in roles.values() if c not in df.columns)
    if missing_cols:
        raise ValueError(f"column(s) {missing_cols} not in the file. Columns present: {list(df.columns)}")
    out = pd.DataFrame({role: df[col] for role, col in roles.items()})
    if "date" in out:
        out["date"] = pd.to_datetime(out["date"], errors="coerce")
    for role in NUMERIC_ROLES:
        if role in out:
            out[role] = pd.to_numeric(out[role], errors="coerce")
    for role in ("unit", "species", "batch", "event"):
        if role in out:
            out[role] = out[role].astype("string").str.strip()
    return out


def _growth_measure(df_or_cols, requested: str | None = None) -> str | None:
    cols = set(df_or_cols.columns if hasattr(df_or_cols, "columns") else df_or_cols)
    if requested:
        requested = ROLE_ALIASES.get(requested, requested)
        if requested not in GROWTH_MEASURES:
            raise ValueError(f"growth_measure must be one of {list(GROWTH_MEASURES)}")
        if requested not in cols:
            raise ValueError(f"growth_measure '{requested}' is not mapped in column_roles")
        return requested
    return next((m for m in GROWTH_MEASURES if m in cols), None)


def _is_boundary_event(text) -> bool:
    if text is None or pd.isna(text):
        return False
    t = str(text).lower()
    return any(w in t for w in CYCLE_BOUNDARY_WORDS)


def _cycle_index(df: pd.DataFrame) -> pd.Series:
    """Production cycle number within each unit. A new cycle starts where the
    live stock count goes UP (restocking) or where an event marks stocking,
    harvest, outplanting, transfer, grading or reseeding. Growth, FCR and
    survival are never computed across a cycle boundary. Without either
    column every unit is one cycle."""
    if "unit" not in df:
        return pd.Series(0, index=df.index)
    boundary = pd.Series(False, index=df.index)
    if "stock_count" in df:
        rises = df.groupby("unit")["stock_count"].transform(lambda s: s.ffill().diff() > 0)
        boundary |= rises.fillna(False).astype(bool)
    if "event" in df:
        ev = df["event"].map(_is_boundary_event).astype(bool)
        first = df.groupby("unit").cumcount() == 0
        boundary |= ev & ~first
    return boundary.astype(int).groupby(df["unit"]).cumsum().astype(int)


def _clean_for_analysis(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Drop exact duplicates, blank implausible values, collapse duplicate
    unit-day keys, assign production cycles. Returns the frame plus a record
    of everything changed."""
    log: dict = {}
    n0 = len(df)
    df = df.drop_duplicates()
    log["exact_duplicate_rows_dropped"] = n0 - len(df)

    excluded = {}
    for role, (lo, hi) in PLAUSIBLE_RANGES.items():
        if role not in df:
            continue
        bad = pd.Series(False, index=df.index)
        if lo is not None:
            bad |= df[role] < lo
        if hi is not None:
            bad |= df[role] > hi
        if bad.any():
            excluded[role] = int(bad.sum())
            df.loc[bad, role] = np.nan
    log["implausible_values_set_to_missing"] = excluded

    if "date" in df:
        bad_dates = int(df["date"].isna().sum())
        df = df[df["date"].notna()]
        log["rows_dropped_unparseable_date"] = bad_dates

    if {"date", "unit"} <= set(df.columns):
        dup_keys = int(df.duplicated(["unit", "date"]).sum())
        df = df.drop_duplicates(["unit", "date"], keep="first")
        log["duplicate_unit_date_rows_dropped_keep_first"] = dup_keys
    df = df.sort_values([c for c in ("unit", "date") if c in df.columns]).reset_index(drop=True)
    df["cycle"] = _cycle_index(df)
    if "unit" in df:
        log["production_cycles_per_unit"] = {str(k): int(v) for k, v in df.groupby("unit")["cycle"].nunique().items()}
        log["cycle_boundaries_from"] = [c for c in ("stock_count", "event") if c in df]
    return df, log


# ---------------------------------------------------------------------------
# Data Intelligence Agent tools
# ---------------------------------------------------------------------------


def suggest_column_roles(path: str, sheet: str | None = None) -> dict:
    """Guess which column plays which role, from column names only. A
    suggestion for the data owner to confirm — never use it unconfirmed."""
    df = load_table(path, sheet)
    suggestions: dict[str, str] = {}
    used: set = set()
    for role, keywords in _ROLE_KEYWORDS.items():
        for col in df.columns:
            if col in used:
                continue
            name = str(col).lower().strip()
            exact = _EXACT.get(role, ())
            if any(name == e or name.startswith(e + " ") or name.startswith(e + "(") for e in exact) or (
                keywords and any(k in name for k in keywords)
            ):
                suggestions[role] = str(col)
                used.add(col)
                break
    return {
        "suggested_column_roles": suggestions,
        "unmatched_columns": [str(c) for c in df.columns if c not in used],
        "known_roles": ROLES,
        "note": "Heuristic match on column names only. Confirm every mapping (and units) with the data owner before analysis.",
    }


def profile_dataset(path: str, sheet: str | None = None) -> dict:
    """Structure of a dataset: rows, columns, types, missing values,
    duplicates, numeric summaries, categorical levels and date ranges."""
    df = load_table(path, sheet)
    columns = {}
    for col in df.columns:
        s = df[col]
        info: dict = {
            "dtype": str(s.dtype),
            "missing": int(s.isna().sum()),
            "missing_pct": float(s.isna().mean() * 100),
            "unique": int(s.nunique(dropna=True)),
        }
        if pd.api.types.is_numeric_dtype(s):
            d = s.describe()
            info.update({k: d.get(k) for k in ("mean", "std", "min", "25%", "50%", "75%", "max")})
        else:
            parsed = pd.to_datetime(s, errors="coerce", format="mixed") if s.notna().any() else s
            if hasattr(parsed, "notna") and parsed.notna().mean() > 0.8:
                info["looks_like_date"] = True
                info["date_min"] = parsed.min()
                info["date_max"] = parsed.max()
            elif s.nunique(dropna=True) <= 30:
                info["levels"] = s.value_counts(dropna=True).to_dict()
        columns[str(col)] = info
    return _py(
        {
            "file": str(path),
            "rows": len(df),
            "columns": len(df.columns),
            "exact_duplicate_rows": int(df.duplicated().sum()),
            "column_profiles": columns,
        }
    )


def check_data_quality(path: str, column_roles: dict[str, str], sheet: str | None = None) -> dict:
    """Quality report for farm records: missing values, duplicates,
    physically implausible values, extreme outliers, gaps in daily records,
    and suspicious sequences (a growth measure falling within a production
    cycle, stock counts rising). Reports problems; does not fix the file.
    Every example carries its spreadsheet row number."""
    raw = load_table(path, sheet)
    roles = normalize_roles(column_roles)
    df = _canonical(raw, roles)
    issues: list[dict] = []

    def add(severity: str, check: str, detail: str, count: int, examples=None):
        issues.append({"severity": severity, "check": check, "detail": detail, "count": count, "examples": examples or []})

    sparse_ok = set(GROWTH_MEASURES) | {"event", "cost", "batch"}  # normally recorded only on some days
    for role in roles:
        n_missing = int(df[role].isna().sum())
        if n_missing and role not in sparse_ok:
            add("warning", "missing_values", f"{role} ({roles[role]}) has missing values", n_missing)
    if "date" in df:
        n_bad = int(df["date"].isna().sum() - raw[roles["date"]].isna().sum())
        if n_bad > 0:
            add("error", "unparseable_dates", "date values that could not be parsed", n_bad)

    key_cols = [c for c in ("date", "unit") if c in df]
    n_dup = int(df.duplicated().sum())
    if n_dup:
        add("warning", "exact_duplicate_rows", "identical rows (likely double entry); the later copy is listed", n_dup,
            _row_examples(df[df.duplicated()], key_cols))
    if {"date", "unit"} <= set(df.columns):
        keydup = df[df.duplicated(["unit", "date"], keep=False) & ~df.duplicated(keep=False)]
        if len(keydup):
            add("error", "conflicting_unit_date_rows", "same unit and date recorded more than once with different values",
                int(len(keydup)), _row_examples(keydup, list(keydup.columns), limit=10))

    for role, (lo, hi) in PLAUSIBLE_RANGES.items():
        if role not in df:
            continue
        s = df[role]
        bad = pd.Series(False, index=df.index)
        if lo is not None:
            bad |= s < lo
        if hi is not None:
            bad |= s > hi
        if bad.any():
            add("error", "implausible_value", f"{role} outside physically plausible range {lo}–{hi}", int(bad.sum()),
                _row_examples(df.loc[bad], key_cols + [role]))
        valid = s[~bad].dropna()
        if len(valid) >= 20:
            med = valid.median()
            mad = (valid - med).abs().median()
            if mad > 0:
                z = 0.6745 * (valid - med) / mad
                extreme = z.abs() > 5
                if extreme.any():
                    add("info", "extreme_outlier", f"{role} values with robust z-score > 5 (check, may be real events)",
                        int(extreme.sum()), _row_examples(df.loc[valid[extreme].index], key_cols + [role]))

    coverage = {}
    if {"date", "unit"} <= set(df.columns):
        for unit, g in df.dropna(subset=["date"]).groupby("unit"):
            days = g["date"].dt.normalize().drop_duplicates().sort_values()
            span = (days.max() - days.min()).days + 1
            coverage[str(unit)] = {"first": days.min(), "last": days.max(), "days_with_records": int(len(days)),
                                   "days_missing_in_span": int(span - len(days))}
            if span - len(days) > 0:
                add("info", "date_gaps", f"unit {unit}: {span - len(days)} day(s) without a record inside its date span", int(span - len(days)))

        cyc = df.sort_values(["unit", "date"]).copy()
        cyc["cycle"] = _cycle_index(cyc)
        for measure in [m for m in GROWTH_MEASURES if m in df]:
            for (unit, _c), g in cyc.dropna(subset=[measure, "date"]).groupby(["unit", "cycle"]):
                s = g.groupby("date")[measure].mean().sort_index()
                change = s.pct_change()
                unit_err = change[change < -0.90]
                drops = change[(change < -0.10) & (change >= -0.90)]
                if len(unit_err):
                    add("error", "measure_possible_unit_error",
                        f"unit {unit}: {measure} fell >90% between samplings within one production cycle (wrong unit entered, e.g. kg for g?)",
                        int(len(unit_err)), _row_examples(g[g["date"].isin(unit_err.index)], key_cols + [measure]))
                if len(drops):
                    add("warning", "measure_decrease",
                        f"unit {unit}: {measure} fell >10% between consecutive samplings within one production cycle "
                        "(sampling error, grading, partial harvest not recorded as an event, or a real loss?)",
                        int(len(drops)), _row_examples(g[g["date"].isin(drops.index)], key_cols + [measure]))
        if "stock_count" in df:
            for unit, g in df.dropna(subset=["stock_count", "date"]).sort_values("date").groupby("unit"):
                rises = g[g["stock_count"].diff() > 0]
                if len(rises):
                    add("info", "restocking_detected",
                        f"unit {unit}: live stock count increased; treated as the start of a new production cycle (confirm: restocking, transfer or entry error?)",
                        int(len(rises)), _row_examples(rises, key_cols + ["stock_count"]))
        if "event" in df:
            ev = df[df["event"].map(_is_boundary_event).astype(bool)]
            if len(ev):
                add("info", "cycle_events", "events treated as production-cycle boundaries (stocking, harvest, outplant, transfer, grading, reseeding)",
                    int(len(ev)), _row_examples(ev, key_cols + ["event"]))

    order = {"error": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda i: order[i["severity"]])
    return _py(
        {
            "rows": len(df),
            "column_roles": roles,
            "issue_counts": {s: sum(1 for i in issues if i["severity"] == s) for s in order},
            "issues": issues,
            "coverage_by_unit": coverage,
            "note": "Errors should be resolved with the data owner before analysis. Analysis tools in this module drop exact duplicates, keep the first of conflicting unit-date rows, and treat implausible values as missing — and report every such change.",
        }
    )


# ---------------------------------------------------------------------------
# Derived metrics
# ---------------------------------------------------------------------------


def _daily(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if {"mortality_count", "stock_count"} <= set(out.columns):
        out["mortality_rate_pct"] = out["mortality_count"] / out["stock_count"] * 100
    if "date" in out:
        out["month"] = out["date"].dt.month
        out["season"] = out["month"].map(SEASONS)
    return out


def compute_sampling_intervals(df: pd.DataFrame, growth_measure: str | None = None) -> pd.DataFrame:
    """One row per (unit, production cycle, consecutive pair of sampling
    dates of the growth measure): specific and absolute growth rate, mean
    environment over the interval, feed and loss totals, and FCR when the
    stock is fed and biomass can be computed."""
    measure = _growth_measure(df, growth_measure)
    if measure is None or not {"date", "unit"} <= set(df.columns):
        raise ValueError(f"sampling intervals need date, unit and one growth measure: {list(GROWTH_MEASURES)}")
    kind = GROWTH_MEASURES[measure]
    if "cycle" not in df:
        df = df.sort_values(["unit", "date"]).assign(cycle=lambda d: _cycle_index(d))
    rows = []
    for (unit, cycle), g in df.groupby(["unit", "cycle"]):
        g = g.sort_values("date")
        samples = g.dropna(subset=[measure]).groupby("date")[measure].mean().sort_index()
        species = g["species"].mode().iloc[0] if "species" in g and g["species"].notna().any() else None
        for (d0, v0), (d1, v1) in zip(samples.items(), list(samples.items())[1:]):
            days = (d1 - d0).days
            if days <= 0 or v0 <= 0 or v1 <= 0:
                continue
            window = g[(g["date"] >= d0) & (g["date"] < d1)]
            rates = calculators.calculate_growth_rates(v0, v1, days, kind)
            row = {
                "unit": unit, "cycle": cycle, "species": species, "start": d0, "end": d1, "days": days,
                "growth_measure": measure, "start_value": v0, "end_value": v1,
                "sgr": rates["specific_growth_rate_percent_per_day"],
                "absolute_growth_per_day": rates["absolute_growth_per_day"],
            }
            for env in ENV_ROLES:
                if env in window:
                    row[f"mean_{env}"] = window[env].mean()
            if "temperature_c" in window:
                row["max_temperature_c"] = window["temperature_c"].max()
            if "do_mg_l" in window:
                row["min_do_mg_l"] = window["do_mg_l"].min()
            if "mortality_count" in window:
                row["mortality"] = window["mortality_count"].sum()
            if "feed_kg" in window:
                row["feed_kg"] = window["feed_kg"].sum(min_count=1)

            # Biomass, for FCR: individual weight x stock count (with dead-biomass
            # correction), or the unit's recorded biomass (no correction possible).
            b0 = b1 = dead_kg = None
            if "stock_count" in g:
                c0 = g.loc[g["date"] <= d0, "stock_count"].dropna()
                c1 = g.loc[g["date"] <= d1, "stock_count"].dropna()
                if len(c0) and len(c1):
                    n0, n1 = c0.iloc[-1], c1.iloc[-1]
                    row["stock_start"], row["stock_end"] = n0, n1
                    if n0 > 0 and "mortality" in row:
                        row["interval_mortality_pct"] = row["mortality"] / n0 * 100
                    if measure == "individual_weight_g":
                        b0, b1 = n0 * v0 / 1000, n1 * v1 / 1000
                        dead_kg = row.get("mortality", 0) * (v0 + v1) / 2 / 1000
            if b0 is None and measure == "unit_biomass_kg":
                b0, b1, dead_kg = v0, v1, 0.0
                row["fcr_basis"] = "unit biomass; losses not credited"
            if b0 is not None:
                gain = (b1 + dead_kg) - b0
                row["biomass_start_kg"] = b0
                row["adjusted_biomass_gain_kg"] = gain
                feed = row.get("feed_kg")
                if feed is not None and not pd.isna(feed) and b0 > 0 and b1 > 0:
                    if gain < MIN_GAIN_FRACTION_FOR_FCR * b0:
                        row["fcr"] = np.nan
                        row["fcr_note"] = (f"FCR undefined: biomass gain {gain:.1f} kg is below "
                                           f"{MIN_GAIN_FRACTION_FOR_FCR:.1%} of start biomass (ratio unstable or negative)")
                    else:
                        row["fcr"] = calculators.calculate_biomass_corrected_fcr(feed, b0, b1, dead_or_removed_biomass_g=dead_kg)["biomass_corrected_fcr"]
            rows.append(row)
    return pd.DataFrame(rows)


def compute_cycle_summaries(df: pd.DataFrame, intervals: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per (unit, production cycle): dates, initial stock, losses,
    survival, growth over the cycle, feed and production FCR. ``complete`` is
    True only for cycles whose start and end boundaries both fall inside the
    record; a unit's first and last cycles are usually partial."""
    if "unit" not in df:
        return pd.DataFrame()
    if "cycle" not in df:
        df = df.sort_values(["unit", "date"]).assign(cycle=lambda d: _cycle_index(d))
    rows = []
    for unit, gc in df.groupby("unit"):
        last_cycle = gc["cycle"].max()
        for cycle, g in gc.groupby("cycle"):
            rec: dict = {"unit": unit, "cycle": cycle, "complete": bool(0 < cycle < last_cycle)}
            if "species" in g and g["species"].notna().any():
                rec["species"] = g["species"].mode().iloc[0]
            if "date" in g:
                rec["start"], rec["end"] = g["date"].min(), g["date"].max()
                rec["days"] = (rec["end"] - rec["start"]).days + 1
            if "mortality_count" in g:
                rec["deaths"] = g["mortality_count"].sum()
            if "stock_count" in g and g["stock_count"].notna().any():
                first = g["stock_count"].dropna().iloc[0]
                rec["initial_stock_count"] = first
                if "mortality_count" in g and first > 0:
                    rec["survival_pct"] = (1 - g["mortality_count"].sum() / first) * 100
            if "feed_kg" in g:
                rec["feed_kg"] = g["feed_kg"].sum()
            if intervals is not None and len(intervals):
                ci = intervals[(intervals["unit"] == unit) & (intervals["cycle"] == cycle)]
                if len(ci):
                    rec["growth_measure"] = ci["growth_measure"].iloc[0]
                    rec["first_value"], rec["last_value"] = ci["start_value"].iloc[0], ci["end_value"].iloc[-1]
                    span = (ci["end"].iloc[-1] - ci["start"].iloc[0]).days
                    rec["sgr"] = calculators.calculate_growth_rates(rec["first_value"], rec["last_value"], span,
                                                                    GROWTH_MEASURES[rec["growth_measure"]])["specific_growth_rate_percent_per_day"]
                    if {"feed_kg", "adjusted_biomass_gain_kg"} <= set(ci.columns):
                        both = ci.dropna(subset=["feed_kg", "adjusted_biomass_gain_kg"])
                        total_gain = both["adjusted_biomass_gain_kg"].sum()
                        if len(both) and total_gain > 0:
                            rec["fcr"] = both["feed_kg"].sum() / total_gain  # production FCR
            rows.append(rec)
    return pd.DataFrame(rows)


def compute_performance_metrics(
    path: str, column_roles: dict[str, str], sheet: str | None = None, growth_measure: str | None = None
) -> dict:
    """Per-production-cycle, per-unit and per-interval growth, FCR (fed
    stock only) and survival (when stock is counted), after the documented
    cleaning steps. Nothing is computed across a cycle boundary."""
    df, log = _clean_for_analysis(_canonical(load_table(path, sheet), column_roles))
    measure = _growth_measure(df, growth_measure)
    intervals = compute_sampling_intervals(df, measure) if measure and {"date", "unit"} <= set(df.columns) else pd.DataFrame()
    cycles = compute_cycle_summaries(df, intervals)

    per_unit = []
    if len(cycles):
        for unit, g in cycles.groupby("unit"):
            done = g[g["complete"]]
            basis = done if len(done) else g
            rec = {
                "unit": unit,
                "species": g["species"].iloc[0] if "species" in g else None,
                "cycles_in_record": len(g),
                "complete_cycles": len(done),
                "summary_basis": "complete cycles" if len(done) else "all (partial) cycles — no complete cycle in the record",
            }
            for col in ("survival_pct", "sgr", "fcr"):
                if col in basis:
                    rec[f"mean_{col}"] = basis[col].mean()
            per_unit.append(rec)

    notes = []
    if "feed_kg" not in df:
        notes.append("No feed column mapped: FCR not computed (expected for unfed culture such as seaweeds and open-water bivalves).")
    if "stock_count" not in df:
        notes.append("No stock count mapped: survival and mortality rates not computed.")
    return _py(
        {
            "growth_measure": measure,
            "cleaning_log": log,
            "per_unit": per_unit,
            "cycles": cycles.to_dict("records") if len(cycles) else [],
            "intervals": intervals.to_dict("records") if len(intervals) else [],
            "notes": notes,
            "formulae": {
                "sgr": "specific growth rate (%/day) = (ln end - ln start) / days x 100 on the chosen growth measure (called RGR for seaweed biomass)",
                "fcr": "biomass-corrected FCR = feed / ((biomass_end + dead biomass) - biomass_start); dead biomass = deaths x mean of start/end individual weight. Interval FCR undefined when gain < 0.5% of start biomass. Cycle FCR = total feed / total adjusted gain.",
                "survival": "survival % = (1 - losses in cycle / stock count at cycle start) x 100, per production cycle; per-unit means use complete cycles only",
            },
        }
    )


def build_analysis_table(
    path: str,
    column_roles: dict[str, str],
    level: str = "interval",
    sheet: str | None = None,
    temperature_lags: list[int] | None = None,
    growth_measure: str | None = None,
) -> tuple[pd.DataFrame, dict]:
    """Analysis-ready table at one of three levels:
    - "daily": one row per unit-day after cleaning, plus cycle, day_index
      (days since the unit's first record), mortality_rate_pct,
      log_stock_count (offset for count models), season, and temperature
      lagged by the requested calendar days within each unit.
    - "interval": one row per unit x sampling interval.
    - "cycle": one row per unit x production cycle.
    """
    if level not in ("daily", "interval", "cycle"):
        raise ValueError("level must be 'daily', 'interval' or 'cycle'")
    df, log = _clean_for_analysis(_canonical(load_table(path, sheet), column_roles))
    if level == "daily":
        out = _daily(df)
        if {"unit", "date"} <= set(out.columns):
            out["day_index"] = (out["date"] - out.groupby("unit")["date"].transform("min")).dt.days
        if "stock_count" in out:
            out["log_stock_count"] = np.log(out["stock_count"].where(out["stock_count"] > 0))
        for lag in temperature_lags or []:
            if lag < 1 or "temperature_c" not in out:
                raise ValueError("temperature_lags must be positive integers and need the temperature_c role")
            shifted = out[["unit", "date", "temperature_c"]].copy()
            shifted["date"] = shifted["date"] + pd.Timedelta(days=lag)
            out = out.merge(shifted.rename(columns={"temperature_c": f"temperature_c_lag{lag}"}), on=["unit", "date"], how="left")
        return out, log
    intervals = compute_sampling_intervals(df, growth_measure)
    if level == "interval":
        return intervals, log
    return compute_cycle_summaries(df, intervals), log


def export_analysis_table(
    path: str,
    column_roles: dict[str, str],
    output_path: str,
    level: str = "interval",
    sheet: str | None = None,
    temperature_lags: list[int] | None = None,
    growth_measure: str | None = None,
) -> dict:
    """Write an analysis-ready table (daily, interval or cycle level) to CSV
    for the modelling, effect-size and figure tools."""
    table, log = build_analysis_table(path, column_roles, level, sheet, temperature_lags, growth_measure)
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(output_path, index=False)
    return _py({"output_path": output_path, "level": level, "rows": len(table), "columns": list(table.columns), "cleaning_log": log})


# ---------------------------------------------------------------------------
# Research Opportunity Discovery Agent tool
# ---------------------------------------------------------------------------


def _spearman(x: pd.Series, y: pd.Series) -> dict | None:
    d = pd.concat([x, y], axis=1).dropna()
    if len(d) < 8 or d.iloc[:, 0].nunique() < 3 or d.iloc[:, 1].nunique() < 3:
        return None
    rho, p = scipy_stats.spearmanr(d.iloc[:, 0], d.iloc[:, 1])
    return {"spearman_rho": rho, "p_value": p, "n": len(d)}


def _sufficiency(n_units: int, n_obs: int, min_units: int = 3, min_obs: int = 30) -> tuple[str, list[str]]:
    reasons = []
    if n_units < min_units:
        reasons.append(f"only {n_units} independent unit(s); at least {min_units} per group are needed for a unit-level comparison")
    if n_obs < min_obs:
        reasons.append(f"only {n_obs} observations")
    if not reasons:
        return "adequate_for_exploration", reasons
    return ("insufficient" if n_units < 2 or n_obs < 10 else "limited"), reasons


def _quadratic(x: pd.Series, y: pd.Series) -> dict | None:
    d = pd.concat([x, y], axis=1).dropna()
    if len(d) < 10:
        return None
    coef = np.polyfit(d.iloc[:, 0], d.iloc[:, 1], 2)
    vertex = -coef[1] / (2 * coef[0]) if coef[0] != 0 else None
    inside = vertex is not None and d.iloc[:, 0].min() <= vertex <= d.iloc[:, 0].max()
    return {"quadratic_coefficients": list(coef), "vertex": vertex if inside else None,
            "note": "Descriptive curve fit only; vertex reported only if inside the observed range."}


def discover_research_opportunities(
    path: str,
    column_roles: dict[str, str],
    sheet: str | None = None,
    high_temperature_threshold_c: float | None = None,
    max_lag_days: int = 7,
    growth_measure: str | None = None,
) -> dict:
    """Scan farm records for candidate research questions. Each candidate
    gives the draft question, the evidence computed, data sufficiency,
    likely confounders and the next step. Candidates whose required roles
    are missing are listed as skipped, with the reason."""
    df, log = _clean_for_analysis(_canonical(load_table(path, sheet), column_roles))
    df = _daily(df)
    has = set(df.columns)
    measure = _growth_measure(df, growth_measure)
    intervals = compute_sampling_intervals(df, measure) if measure and {"date", "unit"} <= has else pd.DataFrame()
    measure_label = f"specific growth rate of {measure}" if measure else "growth"
    species_list = sorted(df["species"].dropna().unique()) if "species" in has else [None]
    candidates: list[dict] = []
    skipped: list[dict] = []

    def by_species(frame: pd.DataFrame):
        if "species" in frame and frame["species"].notna().any():
            yield from frame.groupby("species")
        else:
            yield "all", frame

    mort_col = "mortality_rate_pct" if "mortality_rate_pct" in df else "mortality_count"
    n_units_all = int(df["unit"].nunique()) if "unit" in df else 0
    size_confounder = f"size or age of the stock ({measure_label} usually falls as organisms grow)"

    # 1. Thermal stress and losses --------------------------------------------
    if {"temperature_c", "mortality_count", "date", "unit"} <= has:
        threshold = high_temperature_threshold_c
        threshold_source = "user-supplied"
        if threshold is None:
            threshold = float(df["temperature_c"].quantile(0.90))
            threshold_source = "90th percentile of recorded temperature (no threshold supplied — replace with a literature or species-specific value)"
        evidence = {}
        for sp, g in by_species(df):
            lags = {}
            for lag in range(0, max_lag_days + 1):
                r = _spearman(g.groupby("unit")["temperature_c"].shift(lag), g[mort_col])
                if r:
                    lags[lag] = r
            hot = g[g["temperature_c"] >= threshold][mort_col].dropna()
            cool = g[g["temperature_c"] < threshold][mort_col].dropna()
            comp = None
            if len(hot) >= 5 and len(cool) >= 5:
                u, p = scipy_stats.mannwhitneyu(hot, cool, alternative="two-sided")
                comp = {"mean_mortality_hot_days": hot.mean(), "mean_mortality_other_days": cool.mean(),
                        "ratio": (hot.mean() / cool.mean()) if cool.mean() > 0 else None,
                        "mann_whitney_u": u, "p_value": p, "n_hot_days": len(hot), "n_other_days": len(cool)}
            best = max(lags.items(), key=lambda kv: abs(kv[1]["spearman_rho"])) if lags else None
            evidence[str(sp)] = {"n_units": int(g["unit"].nunique()), "lagged_correlation_temperature_vs_mortality": lags,
                                 "strongest_lag_days": best[0] if best else None, "hot_vs_other_days": comp}
        suff, reasons = _sufficiency(n_units_all, int(df[["temperature_c", "mortality_count"]].dropna().shape[0]))
        candidates.append({
            "id": "thermal_mortality",
            "topic": "Thermal tolerance",
            "draft_research_question": f"Are losses higher when water temperature reaches or exceeds {threshold:.1f} °C, and does the response differ between species and with a time lag?",
            "variables": ["temperature_c", mort_col, "species", "unit", "date"],
            "method": f"Spearman correlation of temperature (lagged 0–{max_lag_days} d, within unit) with {mort_col}; Mann–Whitney comparison of losses on days >= threshold vs other days, per species.",
            "high_temperature_threshold_c": threshold,
            "threshold_source": threshold_source,
            "evidence": evidence,
            "data_sufficiency": suff,
            "sufficiency_reasons": reasons,
            "multiple_testing_note": f"{max_lag_days + 1} lags tested per species; the 'strongest lag' is selected post hoc and must be confirmed, not reported as a finding.",
            "likely_confounders": ["dissolved oxygen (falls as temperature rises)", "season", size_confounder, "disease or bleaching events", "handling, grading or harvest", "feeding changes during heat (fed species)"],
            "next_step": "Pre-register the threshold from literature, then fit a repeated-measures model (unit as cluster, temporal autocorrelation) or design a controlled thermal-challenge trial for causal evidence.",
            "evidence_type": "observational association",
        })
    else:
        skipped.append({"id": "thermal_mortality", "needs_roles": ["temperature_c", "mortality_count", "date", "unit"]})

    # 2. Species comparison of survival -------------------------------------
    if {"species", "unit", "mortality_count", "stock_count"} <= has:
        cyc = compute_cycle_summaries(df)
        use_complete = bool(cyc["complete"].any()) if len(cyc) else False
        basis = cyc[cyc["complete"]] if use_complete else cyc
        per_unit = [
            {"unit": unit, "species": g["species"].iloc[0], "survival_pct": g["survival_pct"].mean(), "cycles_used": len(g)}
            for unit, g in basis.dropna(subset=["survival_pct"]).groupby("unit")
        ] if len(basis) and "survival_pct" in basis else []
        pc = pd.DataFrame(per_unit)
        groups = {sp: g["survival_pct"].tolist() for sp, g in pc.groupby("species")} if len(pc) else {}
        test = None
        if len(groups) >= 2 and all(len(v) >= 2 for v in groups.values()):
            h, p = scipy_stats.kruskal(*groups.values())
            test = {"test": "Kruskal–Wallis on per-unit survival", "h_statistic": h, "p_value": p}
        min_units = min((len(v) for v in groups.values()), default=0)
        suff, reasons = _sufficiency(min_units, len(pc), min_obs=6)
        if not use_complete:
            reasons.append("no complete production cycle in the record: survival compares partial cycles of different lengths")
            suff = "limited" if suff == "adequate_for_exploration" else suff
        candidates.append({
            "id": "species_survival",
            "topic": "Species comparison",
            "draft_research_question": "Does survival over a production cycle differ between species (or strains) cultured under the same farm conditions?",
            "variables": ["species", "unit", "cycle", "survival_pct"],
            "method": f"Per-cycle survival averaged per unit over {'complete' if use_complete else 'all (partial)'} production cycles (unit = experimental unit), compared across species with Kruskal–Wallis.",
            "evidence": {"per_unit_survival": per_unit, "survival_by_species": {k: {"units": len(v), "mean": float(np.mean(v))} for k, v in groups.items()}, "test": test},
            "data_sufficiency": suff,
            "sufficiency_reasons": reasons,
            "likely_confounders": ["stocking or seeding date and season", "initial size and seed/hatchery source", "unit position (exposure, current, depth)", "stocking density"],
            "next_step": "Check whether species were stocked at comparable times and sizes; if not, compare within matched periods or design a side-by-side trial.",
            "evidence_type": "observational association",
        })
    else:
        skipped.append({"id": "species_survival", "needs_roles": ["species", "unit", "mortality_count", "stock_count"]})

    # 3–4. Temperature vs growth / FCR (interval level) ----------------------
    for cid, metric, topic, q in (
        ("temperature_growth", "sgr", "Growth performance", f"How does the {measure_label} change with mean water temperature, and is there an optimum or upper limit for each species?"),
        ("temperature_fcr", "fcr", "Feed efficiency", "How does feed conversion ratio change with water temperature, and above which temperature does feeding become inefficient?"),
    ):
        if len(intervals) and metric in intervals and intervals[metric].notna().any() and "mean_temperature_c" in intervals:
            evidence = {}
            for sp, g in by_species(intervals):
                gg = g[["mean_temperature_c", metric]].dropna()
                evidence[str(sp)] = {"n_intervals": len(gg), "n_units": int(g["unit"].nunique()),
                                     "correlation": _spearman(g["mean_temperature_c"], g[metric]),
                                     "quadratic_fit": _quadratic(g["mean_temperature_c"], g[metric])}
            suff, reasons = _sufficiency(int(intervals["unit"].nunique()), int(intervals[metric].notna().sum()), min_obs=20)
            candidates.append({
                "id": cid, "topic": topic, "draft_research_question": q,
                "variables": ["mean_temperature_c", metric, "species", "unit"],
                "growth_measure": measure,
                "method": f"Per sampling interval: {metric.upper()} vs mean temperature (Spearman; descriptive quadratic fit per species).",
                "evidence": evidence, "data_sufficiency": suff, "sufficiency_reasons": reasons,
                "likely_confounders": [size_confounder, "feeding rate and feed type (fed species)" if metric == "fcr" else "food or nutrient supply", "dissolved oxygen", "sampling error in the growth measure"],
                "next_step": "Add size as a covariate (e.g. mixed model with unit random effect) before interpreting a temperature effect.",
                "evidence_type": "observational association",
            })
        else:
            needs = ["date", "unit", "a growth measure (" + ", ".join(GROWTH_MEASURES) + ")", "temperature_c"]
            if metric == "fcr":
                needs += ["feed_kg (fed species only)", "stock_count or unit_biomass_kg"]
            skipped.append({"id": cid, "needs_roles": needs})

    # 5. Other environmental drivers of growth (light, nutrients, food, ...) -
    other_env = [e for e in ENV_ROLES if e not in ("temperature_c", "stocking_density_kg_m3") and f"mean_{e}" in intervals]
    if len(intervals) and other_env:
        evidence = {}
        for sp, g in by_species(intervals):
            evidence[str(sp)] = {e: {"correlation": _spearman(g[f"mean_{e}"], g["sgr"]), "quadratic_fit": _quadratic(g[f"mean_{e}"], g["sgr"])}
                                 for e in other_env}
        suff, reasons = _sufficiency(int(intervals["unit"].nunique()), len(intervals), min_obs=20)
        candidates.append({
            "id": "environment_growth",
            "topic": "Environmental drivers of growth",
            "draft_research_question": f"Which environmental conditions ({', '.join(other_env)}) are associated with faster {measure_label}, and do the associations differ between species?",
            "variables": [f"mean_{e}" for e in other_env] + ["sgr", "species", "unit"],
            "growth_measure": measure,
            "method": "Per sampling interval: Spearman correlation and descriptive quadratic fit of growth rate on each environmental mean, per species.",
            "evidence": evidence, "data_sufficiency": suff, "sufficiency_reasons": reasons,
            "multiple_testing_note": f"{len(other_env)} variables screened per species; treat the strongest as a hypothesis to test, not a finding.",
            "likely_confounders": ["temperature and season co-vary with light and nutrients", size_confounder, "epiphytes, fouling or grazing"],
            "next_step": "Model growth on the leading variables together (mixed model, unit random effect) or test the strongest driver in a controlled trial.",
            "evidence_type": "observational association",
        })
    else:
        skipped.append({"id": "environment_growth", "needs_roles": ["a growth measure", "any of: salinity_ppt, do_mg_l, ph, light_par, nitrate_mg_l, phosphate_mg_l, ammonia_mg_l, chlorophyll_a_ug_l, turbidity_ntu, alkalinity"]})

    # 6. Seasonal variation ---------------------------------------------------
    if "season" in df and (len(intervals) or "mortality_count" in has):
        evidence = {}
        for sp, g in by_species(df):
            e = {}
            if "mortality_count" in g:
                seasonal = {s: grp[mort_col].dropna().tolist() for s, grp in g.groupby("season")}
                seasonal = {k: v for k, v in seasonal.items() if len(v) >= 5}
                if len(seasonal) >= 2:
                    h, p = scipy_stats.kruskal(*seasonal.values())
                    e["mortality_by_season"] = {k: float(np.mean(v)) for k, v in seasonal.items()}
                    e["mortality_kruskal"] = {"h_statistic": h, "p_value": p}
            if len(intervals):
                iv = intervals[intervals["species"] == sp] if (sp != "all" and "species" in intervals) else intervals
                iv = iv.assign(season=pd.to_datetime(iv["start"]).dt.month.map(SEASONS))
                e["sgr_by_season"] = iv.groupby("season")["sgr"].mean().to_dict()
            evidence[str(sp)] = e
        suff, reasons = _sufficiency(n_units_all, len(df))
        years = int(df["date"].dt.year.nunique())
        if years < 2:
            reasons.append("less than two years of records: season is confounded with the age/size of the stock")
            suff = "limited"
        candidates.append({
            "id": "seasonal_variation",
            "topic": "Seasonal effects",
            "draft_research_question": "How do growth and losses vary across seasons, and is the pattern consistent between years and species?",
            "variables": ["season", mort_col, "sgr", "species"],
            "method": "Season means of daily losses (Kruskal–Wallis) and interval growth rate, per species. Seasons are Northern-Hemisphere meteorological seasons — relabel for the Southern Hemisphere or tropical wet/dry seasons.",
            "years_of_data": years,
            "evidence": evidence, "data_sufficiency": suff, "sufficiency_reasons": reasons,
            "likely_confounders": ["stock age/size progression within a production cycle", "stocking, seeding and harvest timing", "season bundles temperature, light, nutrients, DO and salinity together"],
            "next_step": "Compare like-for-like size classes across years; decompose season into its environmental components.",
            "evidence_type": "observational association",
        })

    # 7. Environmental conditions and losses ---------------------------------
    env_loss = [e for e in ENV_ROLES if e not in ("temperature_c", "stocking_density_kg_m3") and e in has]
    if env_loss and "mortality_count" in has:
        evidence = {}
        for sp, g in by_species(df):
            e = {r: _spearman(g[r], g[mort_col]) for r in env_loss}
            if {"temperature_c", "do_mg_l"} <= has:
                t_hi = g["temperature_c"] >= g["temperature_c"].quantile(0.75)
                do_lo = g["do_mg_l"] <= g["do_mg_l"].quantile(0.25)
                e["combined_temperature_do_mean_mortality"] = {
                    "hot_and_low_do": g.loc[t_hi & do_lo, mort_col].mean(), "hot_only": g.loc[t_hi & ~do_lo, mort_col].mean(),
                    "low_do_only": g.loc[~t_hi & do_lo, mort_col].mean(), "neither": g.loc[~t_hi & ~do_lo, mort_col].mean(),
                    "n_days_hot_and_low_do": int((t_hi & do_lo).sum()),
                }
            evidence[str(sp)] = e
        suff, reasons = _sufficiency(n_units_all, len(df))
        candidates.append({
            "id": "environmental_interaction",
            "topic": "Environmental interaction",
            "draft_research_question": f"Which conditions ({', '.join(env_loss)}) are associated with higher losses, and do they add to temperature-related losses?",
            "variables": env_loss + ["temperature_c", mort_col],
            "method": "Spearman correlations of each environmental variable with daily losses; where temperature and DO are both recorded, mean losses in temperature (upper quartile) x DO (lower quartile) cells, per species.",
            "evidence": evidence, "data_sufficiency": suff, "sufficiency_reasons": reasons,
            "likely_confounders": ["temperature, DO and light are physically and seasonally linked", "biomass load", "algal blooms, storms and sediment events"],
            "next_step": "Fit a model with the leading variables and their interaction (unit as cluster); quartile cells are exploratory cut-points.",
            "evidence_type": "observational association",
        })
    else:
        skipped.append({"id": "environmental_interaction", "needs_roles": ["mortality_count", "any environmental role besides temperature"]})

    # 8. Stocking density and growth ----------------------------------------
    if len(intervals) and "mean_stocking_density_kg_m3" in intervals:
        evidence = {str(sp): _spearman(g["mean_stocking_density_kg_m3"], g["sgr"]) for sp, g in by_species(intervals)}
        suff, reasons = _sufficiency(int(intervals["unit"].nunique()), len(intervals), min_obs=20)
        candidates.append({
            "id": "density_growth", "topic": "Production management",
            "draft_research_question": f"Is higher stocking density associated with lower {measure_label}, and at what density does growth begin to decline?",
            "variables": ["mean_stocking_density_kg_m3", "sgr", "species"],
            "method": "Spearman correlation of interval mean density with interval growth rate, per species.",
            "evidence": evidence, "data_sufficiency": suff, "sufficiency_reasons": reasons,
            "likely_confounders": ["density rises as the stock grows, and growth rate falls with size", "temperature and season"],
            "next_step": "Separate density from size (covariate or matched comparison) or run a controlled density trial.",
            "evidence_type": "observational association",
        })
    else:
        skipped.append({"id": "density_growth", "needs_roles": ["date", "unit", "a growth measure", "stocking_density_kg_m3"]})

    return _py({
        "species": species_list,
        "growth_measure": measure,
        "cleaning_log": log,
        "n_sampling_intervals": int(len(intervals)),
        "candidates": candidates,
        "skipped_candidates": skipped,
        "caveat": OBSERVATIONAL_CAVEAT,
    })
