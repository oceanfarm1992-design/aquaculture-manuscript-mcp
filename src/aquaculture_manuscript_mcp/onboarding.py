"""First-run onboarding: ask the user what their objective is before doing
anything else, then route them to the agents/tools that fit it.

A user who only wants a literature review should not be walked through
statistics and .docx export, and a user who wants literature *related to
their own trial* needs a different first question (species, variables,
design) than one doing a general review. So the server asks first.

The chosen objective (a fixed key, never free text) and the user's answer
to the technique-learning question are stored in a small local profile
file. Nothing here is sent anywhere.
"""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

PROFILE_SCHEMA = 1

OBJECTIVES: dict[str, dict] = {
    "literature_review": {
        "label": "Literature review only",
        "description": (
            "Find, vet and summarise published work on a topic. No data "
            "analysis or manuscript drafting."
        ),
        "recommended": [
            "literature-agent",
            "literature-review-agent",
            "search_citations",
            "search_reference_publications",
            "resolve_doi_metadata",
            "fetch_abstract",
            "lookup_species_reference",
            "sync_reference_data",
            "validate_bibtex",
            "check_citation_integrity",
            "export_annotated_bibliography_docx",
        ],
        "ask_next": [
            "What topic, species and question should the review cover?",
            "Which years should it cover, and is there a minimum source quality (peer-reviewed only)?",
            "Do you want a narrative summary, an annotated bibliography, or a .bib file?",
        ],
        "tips": [
            "Search narrowly: put the genus or species in title_terms and use work_type='journal-article'; broad place-name queries return mostly off-topic papers.",
            "Call fetch_abstract for each candidate and summarise findings only from the abstract; flag auto_generated summaries.",
            "lookup_species_reference needs the species tables: run sync_reference_data first if it reports they are not cached.",
        ],
    },
    "literature_for_my_data": {
        "label": "Find literature related to my own data or trial",
        "description": (
            "Search for studies that match your species, treatments and "
            "measured variables, so you can compare and cite them. You "
            "describe the study design; raw numbers are not needed for this."
        ),
        "recommended": [
            "literature-agent",
            "literature-review-agent",
            "search_citations",
            "search_reference_publications",
            "resolve_doi_metadata",
            "fetch_abstract",
            "lookup_species_reference",
            "sync_reference_data",
            "validate_bibtex",
            "export_annotated_bibliography_docx",
        ],
        "ask_next": [
            "Which species and life stage did you work with?",
            "What were the treatments or factors (e.g. diet x feeding frequency)?",
            "Which response variables did you measure (growth, FCR, survival, water quality...)?",
            "Is this for comparing your results in a Discussion, or for an Introduction?",
        ],
    },
    "data_analysis": {
        "label": "Analyse my trial data",
        "description": (
            "Growth/feed calculators, water-quality checks and statistics "
            "(t-test, ANOVA, Tukey, Kruskal-Wallis, effect sizes). No drafting."
        ),
        "recommended": [
            "descriptive_stats",
            "check_normality",
            "check_variance_homogeneity",
            "analyze_anova",
            "analyze_two_way_anova",
            "analyze_posthoc_tukey",
            "analyze_kruskal_wallis",
            "analyze_ttest",
            "calculate_fcr",
            "calculate_sgr",
            "calculate_survival_rate",
            "check_water_parameter",
        ],
        "ask_next": [
            "What is the experimental design (number of treatments, replicates, factors)?",
            "Which variables do you want analysed?",
            "Is the data per tank/cage or per individual fish?",
        ],
    },
    "farm_data_research": {
        "label": "Find research opportunities in my farm records",
        "description": (
            "Read your farm's own records (Excel/CSV), check their quality, "
            "compute growth/FCR/survival, and suggest research topics they "
            "could support."
        ),
        "recommended": [
            "research-director",
            "data-intelligence-agent",
            "opportunity-discovery-agent",
            "create_research_project",
            "suggest_column_roles",
            "profile_dataset",
            "check_data_quality",
            "compute_performance_metrics",
            "discover_research_opportunities",
        ],
        "ask_next": [
            "Which species or cultured group, and what culture units (cages, tanks, ponds, longlines...)?",
            "What records do you have (Excel/CSV) and over what period?",
            "Is there a question you already suspect the data can answer?",
        ],
    },
    "research_planning": {
        "label": "Plan a study or write a research proposal",
        "description": (
            "Turn a question into hypotheses, an experimental design, a "
            "sample-size and resource plan, and a full proposal."
        ),
        "recommended": [
            "research-director",
            "question-hypothesis-agent",
            "experimental-design-agent",
            "statistical-analysis-agent",
            "methodology-agent",
            "feasibility-agent",
            "proposal-writing-agent",
            "ethics-validation-agent",
            "calculate_sample_size",
            "plan_trial_resources",
            "export_research_design_document",
            "export_research_proposal",
        ],
        "ask_next": [
            "What is the research question, and for which species or group?",
            "Do you have pilot data or published effect sizes to size the study from?",
            "What facilities, budget and time frame are available?",
        ],
    },
    "draft_sections": {
        "label": "Draft or revise specific manuscript sections",
        "description": (
            "Write or improve particular sections (e.g. Methods, Results, "
            "Discussion, Abstract) from material you supply."
        ),
        "recommended": [
            "drafting-agent",
            "results-agent",
            "abstract-agent",
            "copyedit-agent",
            "integrity-agent",
            "list_supported_journals",
        ],
        "ask_next": [
            "Which section(s)?",
            "Which journal is this for?",
            "What source material do you have (data tables, notes, an existing draft)?",
        ],
    },
    "full_manuscript": {
        "label": "Write a full manuscript from my research",
        "description": (
            "End to end: analysis, literature, every IMRaD section, integrity "
            "checks, AI-use disclosure and .docx export."
        ),
        "recommended": [
            "orchestrator-agent",
            "list_supported_journals",
            "run_pipeline",
            "export_manuscript_docx",
            "draft_ai_disclosure",
        ],
        "ask_next": [
            "Which journal are you targeting?",
            "What data and study notes do you have ready?",
            "Who are the authors, and who is the accountable PI?",
        ],
    },
    "submission_check": {
        "label": "Check a finished manuscript before submission",
        "description": (
            "Citation and overlap checks, BibTeX validation, journal limits "
            "and the AI-use declaration."
        ),
        "recommended": [
            "integrity-agent",
            "check_citation_integrity",
            "validate_bibtex",
            "list_supported_journals",
            "draft_ai_disclosure",
        ],
        "ask_next": [
            "Which journal are you submitting to?",
            "Can you share the manuscript text and the reference list?",
        ],
    },
}

TECHNIQUE_LEARNING_QUESTION = (
    "May this server keep an anonymous, local log of HOW you work (which "
    "tools you use and in what order, which statistical options you pick, "
    "and any feedback you choose to give) so the workflow can be reviewed "
    "and improved? It never stores your data: no measurements, manuscript "
    "text, file paths, search terms or citations. You can turn it off or "
    "clear it at any time."
)


def home_dir() -> Path:
    """Where the profile and technique log live. Override with AQUA_HOME."""
    override = os.environ.get("AQUA_HOME")
    return Path(override) if override else Path.home() / ".aquaculture-manuscript-mcp"


def profile_path() -> Path:
    return home_dir() / "profile.json"


def load_profile() -> dict | None:
    path = profile_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("objective") not in OBJECTIVES:
        return None
    return data


def current_objective() -> str | None:
    profile = load_profile()
    return profile["objective"] if profile else None


def technique_learning_allowed() -> bool:
    profile = load_profile()
    return bool(profile and profile.get("technique_learning"))


def objective_options() -> dict:
    """The question to put to the user, with every option they can pick."""
    return {
        "question": "What is your objective for using this aquaculture manuscript server?",
        "options": [
            {"key": key, "label": spec["label"], "description": spec["description"]}
            for key, spec in OBJECTIVES.items()
        ],
        "also_ask": TECHNIQUE_LEARNING_QUESTION,
        "instruction": (
            "Ask the user both questions in plain words and wait for their "
            "answers. Then call set_objective with the chosen key and their "
            "yes/no answer for technique_learning. Do not pick for them."
        ),
    }


def set_objective(objective: str, technique_learning: bool) -> dict:
    if objective not in OBJECTIVES:
        valid = ", ".join(OBJECTIVES)
        raise ValueError(f"Unknown objective '{objective}'. Valid objectives: {valid}")
    profile = {
        "schema": PROFILE_SCHEMA,
        "objective": objective,
        "technique_learning": bool(technique_learning),
        "set_on": date.today().isoformat(),
    }
    path = profile_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(profile, indent=2), encoding="utf-8")
    return workflow_for(objective) | {"technique_learning": profile["technique_learning"]}


def workflow_for(objective: str) -> dict:
    spec = OBJECTIVES[objective]
    return {
        "objective": objective,
        "label": spec["label"],
        "description": spec["description"],
        "recommended_agents_and_tools": spec["recommended"],
        "ask_the_user_next": spec["ask_next"],
        "tips": spec.get("tips", []),
    }


def objective_gate_note() -> str:
    """Text prepended to agent prompts while no objective has been chosen."""
    if current_objective():
        return ""
    keys = ", ".join(OBJECTIVES)
    return (
        "BEFORE DOING THIS TASK: the user has not said what their objective "
        "is yet. Call get_objective_options, ask the user which objective "
        f"applies ({keys}) and whether technique learning may be kept, then "
        "call set_objective. Only continue once they have answered.\n\n"
    )


def server_instructions() -> str:
    return (
        "Aquaculture manuscript-writing server. At the start of every "
        "conversation, call get_current_objective. If no objective is set, "
        "call get_objective_options and ask the user what their objective is "
        "(literature review only, literature related to their own data, data "
        "analysis, research opportunities in farm records, study planning or a "
        "proposal, drafting sections, a full manuscript, or a pre-submission "
        "check) and whether anonymous technique learning may be kept, before "
        "using any other tool or prompt. If an objective is already set, "
        "confirm in one line that it still applies. Then use the agents and "
        "tools recommended for that objective. Never fabricate data or "
        "citations, and never help evade AI-detection or similarity scans."
    )


def interactive_setup(input_fn=input, print_fn=print) -> dict:
    """Terminal setup run by `aquaculture-manuscript-mcp setup` after install."""
    options = list(OBJECTIVES.items())
    print_fn("What is your objective for using this aquaculture manuscript server?\n")
    for i, (_, spec) in enumerate(options, start=1):
        print_fn(f"  {i}. {spec['label']} - {spec['description']}")
    while True:
        choice = input_fn(f"\nChoose 1-{len(options)}: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(options):
            objective = options[int(choice) - 1][0]
            break
        print_fn("Please enter one of the numbers above.")
    print_fn("\n" + TECHNIQUE_LEARNING_QUESTION)
    answer = input_fn("Allow technique learning? [y/N]: ").strip().lower()
    result = set_objective(objective, answer in ("y", "yes"))
    print_fn(f"\nSaved to {profile_path()}. Objective: {result['label']}.")
    print_fn("Recommended agents and tools: " + ", ".join(result["recommended_agents_and_tools"]))
    print_fn("Run `aquaculture-manuscript-mcp setup` again at any time to change this.")
    return result
