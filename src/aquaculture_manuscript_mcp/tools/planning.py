"""Resource planning for a designed trial (Feasibility & Resource Planning
Agent), for any cultured organism. Deterministic arithmetic from the design
and from sourced inputs; costs are computed only from unit costs the user
supplies.

Two ways to describe stocking:
- by individuals (fish, shrimp, abalone, oysters, sea cucumbers, coral
  fragments): individuals_per_unit + initial/expected final individual weight;
- by biomass (seaweed seed stock per line, mussel seed per rope, microalgae
  inoculum): initial_biomass_per_unit_kg + expected_final_biomass_per_unit_kg.

Feed is planned only when expected_fcr is given (fed culture); leave it out
for seaweeds, open-water bivalves and other unfed culture.
"""

from __future__ import annotations

import math


def _require_source(value, source: str | None, name: str) -> None:
    if value is not None and not (source and source.strip()):
        raise ValueError(f"{name}_source is required when {name} is given (farm records, supplier quote, or a cited study)")


def plan_trial_resources(
    treatments: int,
    units_per_treatment: int,
    duration_days: int,
    individuals_per_unit: int | None = None,
    initial_weight_g: float | None = None,
    expected_final_weight_g: float | None = None,
    expected_survival_pct: float | None = None,
    expected_survival_source: str | None = None,
    initial_biomass_per_unit_kg: float | None = None,
    expected_final_biomass_per_unit_kg: float | None = None,
    expected_final_biomass_source: str | None = None,
    expected_fcr: float | None = None,
    expected_fcr_source: str | None = None,
    sampled_per_unit_per_event: int = 0,
    sampling_events: int = 0,
    spare_stock_pct: float = 10.0,
    unit_volume_m3: float | None = None,
    unit_length_m: float | None = None,
    feed_cost_per_kg: float | None = None,
    feed_cost_source: str | None = None,
    stock_cost_per_individual: float | None = None,
    stock_cost_per_kg: float | None = None,
    stock_cost_source: str | None = None,
    currency: str | None = None,
) -> dict:
    """Stock, units, biomass, density and (for fed culture) feed needed for a
    trial, plus costs when unit costs with sources are given.

    Feed = expected FCR x ((final biomass + biomass removed by losses and
    sampling) - initial biomass), the same biomass-corrected FCR definition
    the farm-data tools use. Removed individuals are valued at the mean of
    initial and final weight.
    """
    for name, v in (("treatments", treatments), ("units_per_treatment", units_per_treatment), ("duration_days", duration_days)):
        if v < 1:
            raise ValueError(f"{name} must be >= 1")
    by_individuals = individuals_per_unit is not None
    by_biomass = initial_biomass_per_unit_kg is not None
    if by_individuals == by_biomass:
        raise ValueError("describe stocking either by individuals (individuals_per_unit + weights + survival) or by biomass (initial/expected final biomass per unit), not both or neither")
    _require_source(expected_fcr, expected_fcr_source, "expected_fcr")
    _require_source(feed_cost_per_kg, feed_cost_source, "feed_cost")
    _require_source(stock_cost_per_individual if stock_cost_per_individual is not None else stock_cost_per_kg, stock_cost_source, "stock_cost")
    if expected_fcr is not None and expected_fcr <= 0:
        raise ValueError("expected_fcr must be positive")
    if (feed_cost_per_kg is not None or stock_cost_per_individual is not None or stock_cost_per_kg is not None) and not currency:
        raise ValueError("currency is required when costs are given")
    if feed_cost_per_kg is not None and expected_fcr is None:
        raise ValueError("feed_cost_per_kg given but no expected_fcr: is this culture fed?")

    units = treatments * units_per_treatment
    result: dict = {"design": {"treatments": treatments, "units_per_treatment": units_per_treatment, "total_units": units, "duration_days": duration_days}}
    assumptions: dict = {}

    if by_individuals:
        if initial_weight_g is None or expected_final_weight_g is None or expected_survival_pct is None:
            raise ValueError("stocking by individuals needs initial_weight_g, expected_final_weight_g and expected_survival_pct")
        if not 0 < initial_weight_g < expected_final_weight_g:
            raise ValueError("need 0 < initial_weight_g < expected_final_weight_g")
        if not 0 < expected_survival_pct <= 100:
            raise ValueError("expected_survival_pct must be in (0, 100]")
        if not (expected_survival_source and expected_survival_source.strip()):
            raise ValueError("expected_survival_source is required")
        if individuals_per_unit < 1:
            raise ValueError("individuals_per_unit must be >= 1")
        sampled = sampled_per_unit_per_event * sampling_events
        deaths = individuals_per_unit * (1 - expected_survival_pct / 100)
        end = individuals_per_unit - deaths - sampled
        if end <= 0:
            raise ValueError("sampling and expected losses remove all stock before the end; increase individuals_per_unit")
        mean_w = (initial_weight_g + expected_final_weight_g) / 2
        b0 = individuals_per_unit * initial_weight_g / 1000
        b1 = end * expected_final_weight_g / 1000
        removed = (deaths + sampled) * mean_w / 1000
        stocked = units * individuals_per_unit
        to_procure = math.ceil(stocked * (1 + spare_stock_pct / 100))
        result["stock"] = {
            "basis": "individuals", "stocked": stocked, "spare_pct": spare_stock_pct, "to_procure": to_procure,
            "removed_by_sampling": units * sampled, "expected_losses": round(units * deaths, 1), "expected_at_end": round(units * end, 1),
        }
        assumptions.update({"expected_survival_pct": expected_survival_pct, "expected_survival_source": expected_survival_source,
                            "removed_individual_weight": "mean of initial and final weight"})
    else:
        if expected_final_biomass_per_unit_kg is None or not (expected_final_biomass_source and expected_final_biomass_source.strip()):
            raise ValueError("stocking by biomass needs expected_final_biomass_per_unit_kg and expected_final_biomass_source")
        if not 0 < initial_biomass_per_unit_kg < expected_final_biomass_per_unit_kg:
            raise ValueError("need 0 < initial_biomass_per_unit_kg < expected_final_biomass_per_unit_kg")
        b0, b1, removed = initial_biomass_per_unit_kg, expected_final_biomass_per_unit_kg, 0.0
        seed = b0 * units
        result["stock"] = {"basis": "biomass", "seed_biomass_kg": seed, "spare_pct": spare_stock_pct,
                           "seed_to_procure_kg": seed * (1 + spare_stock_pct / 100)}
        assumptions.update({"expected_final_biomass_source": expected_final_biomass_source,
                            "note": "losses during the trial are inside the expected final biomass"})
        to_procure = None

    result["biomass_kg"] = {"initial_per_unit": b0, "final_per_unit": b1, "initial_total": b0 * units, "final_total": b1 * units}
    if unit_volume_m3 is not None:
        if unit_volume_m3 <= 0:
            raise ValueError("unit_volume_m3 must be positive")
        result["density_kg_m3"] = {"initial": b0 / unit_volume_m3, "final": b1 / unit_volume_m3}
        result["density_note"] = "Compare against welfare or carrying-capacity limits for the species before approving the design."
    if unit_length_m is not None:
        if unit_length_m <= 0:
            raise ValueError("unit_length_m must be positive")
        result["biomass_per_m_line_kg"] = {"initial": b0 / unit_length_m, "final": b1 / unit_length_m}

    if expected_fcr is not None:
        feed_per_unit = expected_fcr * ((b1 + removed) - b0)
        result["feed_kg"] = {"per_unit": feed_per_unit, "total": feed_per_unit * units, "per_day_total_average": feed_per_unit * units / duration_days}
        assumptions.update({"expected_fcr": expected_fcr, "expected_fcr_source": expected_fcr_source})
    else:
        result["feed_kg"] = "not planned (no expected_fcr: unfed culture, or FCR not yet sourced)"
    result["assumptions"] = assumptions

    costs: dict = {"currency": currency}
    if feed_cost_per_kg is not None:
        costs["feed"] = {"amount": result["feed_kg"]["total"] * feed_cost_per_kg, "unit_cost": feed_cost_per_kg, "source": feed_cost_source}
    elif expected_fcr is not None:
        costs["feed"] = "unit cost needed"
    if stock_cost_per_individual is not None:
        if not by_individuals:
            raise ValueError("stock_cost_per_individual needs stocking by individuals; use stock_cost_per_kg for biomass")
        costs["stock"] = {"amount": to_procure * stock_cost_per_individual, "unit_cost": stock_cost_per_individual, "source": stock_cost_source}
    elif stock_cost_per_kg is not None:
        kg = result["stock"]["seed_to_procure_kg"] if not by_individuals else b0 * units * (1 + spare_stock_pct / 100)
        costs["stock"] = {"amount": kg * stock_cost_per_kg, "unit_cost": stock_cost_per_kg, "source": stock_cost_source}
    else:
        costs["stock"] = "unit cost needed"
    result["costs"] = costs
    result["not_included"] = ["staff time", "laboratory analyses", "equipment and culture structures", "energy and vessel time", "contingency"]
    return result
