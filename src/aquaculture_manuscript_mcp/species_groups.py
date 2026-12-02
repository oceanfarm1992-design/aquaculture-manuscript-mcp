"""Aquaculture is not only fish. This reference tells the agents, for each
major group of cultured organisms, what the culture unit usually is, how
growth and losses are measured, whether the organisms are fed (so whether
FCR means anything), and which environmental variables usually matter.

It is deliberately general — culture practice, not species-specific
thresholds. Numeric tolerances for a particular species must come from a
verified reference (see water_quality.py, which covers only two species for
exactly that reason), never from this table.

Role names refer to farm_data.ROLES.
"""

from __future__ import annotations

WELFARE_INVERTEBRATES = (
    "Welfare and research-ethics rules for invertebrates differ by country and "
    "institution: some legislation now covers cephalopods and decapod crustaceans, "
    "others cover only vertebrates. Ask the user which rules apply rather than "
    "assuming none do."
)

SPECIES_GROUPS: dict[str, dict] = {
    "finfish": {
        "display_name": "Finfish",
        "examples": ["seabream (e.g. sobaity)", "seabass", "grouper", "tilapia", "salmon", "carp", "catfish", "milkfish"],
        "culture_units": ["sea cage", "tank", "pond", "raceway", "recirculating system"],
        "growth_measures": ["individual_weight_g", "length_mm"],
        "stock_measure": "stock_count (individuals)",
        "loss_measure": "mortality_count (dead individuals)",
        "fed": True,
        "fcr_applicable": True,
        "key_environment_roles": ["temperature_c", "do_mg_l", "salinity_ppt", "ammonia_mg_l", "ph"],
        "notes": "Sampled ABW from a subsample; survival from daily mortality counts against stock count.",
        "welfare_note": "Vertebrates: animal-ethics approval is normally required for research.",
    },
    "crustaceans": {
        "display_name": "Crustaceans and other marine arthropods",
        "examples": ["whiteleg shrimp", "tiger prawn", "mud crab", "spiny lobster", "crayfish", "Artemia"],
        "culture_units": ["pond", "tank", "raceway", "individual compartment (crabs, lobsters)", "biofloc system"],
        "growth_measures": ["individual_weight_g", "length_mm (carapace or total length)"],
        "stock_measure": "stock_count (individuals; in ponds often estimated, not counted daily)",
        "loss_measure": "mortality_count where counted; otherwise survival estimated at harvest",
        "fed": True,
        "fcr_applicable": True,
        "key_environment_roles": ["temperature_c", "salinity_ppt", "do_mg_l", "ammonia_mg_l", "ph", "alkalinity"],
        "notes": "Growth is stepwise because of moulting; cannibalism can be a loss route. Daily mortality counts in ponds undercount losses.",
        "welfare_note": WELFARE_INVERTEBRATES,
    },
    "bivalves": {
        "display_name": "Bivalve molluscs",
        "examples": ["oyster", "mussel", "clam", "scallop", "pearl oyster"],
        "culture_units": ["longline", "raft", "rack or trestle", "bag or basket", "lantern net", "bottom plot", "hatchery tank"],
        "growth_measures": ["length_mm (shell length/height)", "individual_weight_g (whole wet weight)", "unit_biomass_kg (per bag or rope)"],
        "stock_measure": "stock_count per bag/rope, often from subsamples",
        "loss_measure": "mortality_count or % dead in a subsample at each check",
        "fed": False,
        "fcr_applicable": False,
        "key_environment_roles": ["temperature_c", "salinity_ppt", "chlorophyll_a_ug_l", "turbidity_ntu", "ph", "alkalinity", "do_mg_l"],
        "notes": "Filter feeders on natural phytoplankton in open-water grow-out (no feed, so no FCR); hatcheries feed microalgae. Shell formation depends on carbonate chemistry. Meat yield / condition index has several definitions — state the one used.",
        "welfare_note": WELFARE_INVERTEBRATES,
    },
    "gastropods": {
        "display_name": "Gastropod molluscs",
        "examples": ["abalone", "conch", "whelk"],
        "culture_units": ["tank", "raceway", "sea cage or barrel"],
        "growth_measures": ["length_mm (shell length)", "individual_weight_g"],
        "stock_measure": "stock_count",
        "loss_measure": "mortality_count",
        "fed": True,
        "fcr_applicable": True,
        "key_environment_roles": ["temperature_c", "do_mg_l", "salinity_ppt", "ph"],
        "notes": "Often fed macroalgae or formulated feed; FCR depends on whether feed is wet seaweed or dry pellets — state the basis.",
        "welfare_note": WELFARE_INVERTEBRATES,
    },
    "cephalopods": {
        "display_name": "Cephalopods",
        "examples": ["octopus", "cuttlefish", "squid"],
        "culture_units": ["tank", "sea cage"],
        "growth_measures": ["individual_weight_g"],
        "stock_measure": "stock_count",
        "loss_measure": "mortality_count",
        "fed": True,
        "fcr_applicable": True,
        "key_environment_roles": ["temperature_c", "do_mg_l", "salinity_ppt", "ammonia_mg_l"],
        "notes": "Individual housing is common because of cannibalism.",
        "welfare_note": WELFARE_INVERTEBRATES,
    },
    "echinoderms": {
        "display_name": "Echinoderms",
        "examples": ["sea cucumber", "sea urchin"],
        "culture_units": ["pond", "sea pen", "tank", "co-culture under cages or with shrimp (IMTA)"],
        "growth_measures": ["individual_weight_g", "length_mm (test diameter for urchins)"],
        "stock_measure": "stock_count",
        "loss_measure": "mortality_count; for sea pens often recapture rate at harvest",
        "fed": "varies",
        "fcr_applicable": "only when formulated feed is given",
        "key_environment_roles": ["temperature_c", "salinity_ppt", "do_mg_l"],
        "notes": "Sea cucumber wet weight varies with gut content and water retention; standardise the weighing method. Deposit feeders in co-culture are often unfed.",
        "welfare_note": WELFARE_INVERTEBRATES,
    },
    "seaweeds": {
        "display_name": "Seaweeds (macroalgae)",
        "examples": ["kelp (Saccharina)", "Gracilaria", "Kappaphycus/Eucheuma", "Porphyra/Pyropia", "Ulva"],
        "culture_units": ["longline", "raft", "off-bottom stake line", "net", "tank or pond"],
        "growth_measures": ["unit_biomass_kg (fresh weight per line, rope or net)", "individual_weight_g (per plant or cutting)"],
        "stock_measure": "seed or cutting biomass per line; plant counts rarely",
        "loss_measure": "biomass loss, detachment or disease (e.g. ice-ice) — usually not individual counts",
        "fed": False,
        "fcr_applicable": False,
        "key_environment_roles": ["temperature_c", "light_par", "nitrate_mg_l", "phosphate_mg_l", "ammonia_mg_l", "salinity_ppt", "turbidity_ntu"],
        "notes": "Relative growth rate (RGR, %/day) uses the same formula as SGR on fresh weight. Partial harvests reset biomass: record them as events so growth is not computed across a harvest. Yield is often reported per metre of line.",
        "welfare_note": "No animal-welfare approval applies; check permits for seeding, site use and non-native strains.",
    },
    "microalgae": {
        "display_name": "Microalgae",
        "examples": ["Nannochloropsis", "Chaetoceros", "Isochrysis", "Spirulina (cyanobacterium)"],
        "culture_units": ["photobioreactor", "raceway pond", "carboy or bag"],
        "growth_measures": ["unit_biomass_kg (dry weight per unit, or cell density recorded in its own column)"],
        "stock_measure": "inoculum density",
        "loss_measure": "culture crash (event)",
        "fed": False,
        "fcr_applicable": False,
        "key_environment_roles": ["light_par", "temperature_c", "nitrate_mg_l", "phosphate_mg_l", "ph"],
        "notes": "Specific growth rate per day from ln(density) over time; batch cultures need the exponential phase identified.",
        "welfare_note": "No animal-welfare approval applies.",
    },
    "corals": {
        "display_name": "Corals",
        "examples": ["Acropora", "Pocillopora", "Montipora", "soft corals"],
        "culture_units": ["coral nursery tree", "nursery table", "rope or frame", "land-based tank"],
        "growth_measures": ["area_cm2 (planar or surface area)", "length_mm (linear extension)", "individual_weight_g (buoyant weight)"],
        "stock_measure": "stock_count (fragments)",
        "loss_measure": "mortality_count (dead fragments); partial mortality and bleaching need their own score columns",
        "fed": "varies",
        "fcr_applicable": False,
        "key_environment_roles": ["temperature_c", "light_par", "alkalinity", "ph", "nitrate_mg_l", "phosphate_mg_l", "turbidity_ntu"],
        "notes": "Heat stress and bleaching are central research topics. Outplanting to a reef ends a nursery cycle: record it as an event.",
        "welfare_note": WELFARE_INVERTEBRATES + " Coral collection and outplanting usually need environmental permits.",
    },
    "sponges": {
        "display_name": "Sponges",
        "examples": ["bath sponges", "bioactive-compound sponges"],
        "culture_units": ["rope", "mesh frame", "tank"],
        "growth_measures": ["individual_weight_g", "unit_biomass_kg", "area_cm2 (or volume in its own column)"],
        "stock_measure": "stock_count (explants)",
        "loss_measure": "mortality_count (dead explants)",
        "fed": False,
        "fcr_applicable": False,
        "key_environment_roles": ["temperature_c", "turbidity_ntu", "chlorophyll_a_ug_l", "salinity_ppt"],
        "notes": "Filter feeders; water flow and particle supply matter.",
        "welfare_note": WELFARE_INVERTEBRATES,
    },
    "other": {
        "display_name": "Other cultured organisms",
        "examples": ["polychaete worms", "ascidians", "jellyfish", "ornamental invertebrates"],
        "culture_units": ["as recorded"],
        "growth_measures": ["individual_weight_g", "unit_biomass_kg", "length_mm", "area_cm2"],
        "stock_measure": "as recorded",
        "loss_measure": "as recorded",
        "fed": "varies",
        "fcr_applicable": "only when fed",
        "key_environment_roles": ["temperature_c", "salinity_ppt", "do_mg_l"],
        "notes": "Ask the user how growth, stock and losses are recorded before choosing metrics.",
        "welfare_note": WELFARE_INVERTEBRATES,
    },
}


def list_species_groups(group: str | None = None) -> dict:
    """All species groups, or one group by key."""
    if group is None:
        return SPECIES_GROUPS
    if group not in SPECIES_GROUPS:
        raise ValueError(f"unknown group '{group}'. Known: {sorted(SPECIES_GROUPS)}")
    return {group: SPECIES_GROUPS[group]}
