"""MCP server exposing RACI-based aquaculture manuscript-writing agents.

Two ways these agents run:

1. As MCP *prompts* — the returned text becomes part of the conversation, and
   whatever model your MCP client already uses (e.g. Claude in Claude Desktop or
   Claude Code) generates the draft. No API token needed for this path.
2. As the `run_agent_with_external_model` *tool* — for when you specifically want
   a different model to do the work. It calls any OpenAI-compatible endpoint using
   a token read from the AQUA_API_KEY environment variable (never passed through
   chat or tool arguments).
"""

from __future__ import annotations

import functools

from mcp.server.fastmcp import FastMCP

from aquaculture_manuscript_mcp import (
    agents,
    integrity,
    journals,
    llm_client,
    onboarding,
    pipeline,
    research_agents,
    species_groups,
    technique_log,
)
from aquaculture_manuscript_mcp.tools import (
    bibtex_tools,
    calculators,
    citations,
    docx_export,
    farm_data,
    figures,
    models,
    planning,
    power as power_tool,
    reference_data,
    research_documents,
    research_workspace,
    statistics as statistics_tool,
    water_quality,
)

mcp = FastMCP("aquaculture-manuscript-writing", instructions=onboarding.server_instructions())


def tracked_tool(**tool_kwargs):
    """Register a tool and, if the user agreed to technique learning, log
    which tool ran and the method choices made (never the data passed in).
    See technique_log for exactly what is and isn't kept."""

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                result = fn(*args, **kwargs)
            except Exception as exc:
                technique_log.record_tool_use(fn.__name__, kwargs, ok=False, error=exc)
                raise
            technique_log.record_tool_use(fn.__name__, kwargs, ok=True)
            return result

        return mcp.tool(**tool_kwargs)(wrapper)

    return decorator


def _journal_context(journal: str) -> str:
    """Build the journal-specific rules block for a prompt, or — if no valid
    journal was given — an explicit instruction to ask the user rather than
    guess. Never lets a journal-specific number leak in un-asked-for.
    """
    if not journal:
        known = ", ".join(sorted(journals.JOURNALS))
        return (
            "\n\nNo target journal was specified for this task. Before applying "
            "any journal-specific limit (abstract word count, keyword count, "
            "citation style, AI-disclosure requirement), ask the user which "
            f"journal this is for. Known profiles: {known}. For any other "
            "journal, ask the user to supply the limits from that journal's own "
            "author guide rather than assuming they match one of the above."
        )
    try:
        return "\n\n" + journals.format_journal_rules(journal)
    except ValueError as exc:
        return f"\n\n{exc}"


# ---------------------------------------------------------------------------
# Onboarding — ask the user's objective before anything else.
# ---------------------------------------------------------------------------


@mcp.prompt(
    name="start-here",
    description=(
        "Run this first: asks what you want to do (literature review only, "
        "literature related to your data, data analysis, drafting, a full "
        "manuscript, or a pre-submission check) and routes you to the right agents."
    ),
)
def start_here() -> str:
    opts = onboarding.objective_options()
    lines = [f"- {o['key']}: {o['label']} - {o['description']}" for o in opts["options"]]
    current = onboarding.current_objective()
    already = (
        f"\nThe saved objective is '{current}'. Ask the user whether it still applies "
        "before asking the full question again.\n"
        if current
        else ""
    )
    return (
        "Before doing any work, find out what the user wants from this server."
        f"{already}\n\nAsk them: {opts['question']}\n"
        + "\n".join(lines)
        + f"\n\nAlso ask: {opts['also_ask']}\n\n"
        "Wait for both answers, then call set_objective(objective, technique_learning). "
        "Use the recommended agents and tools it returns, and ask the follow-up "
        "questions it lists before starting."
    )


@mcp.tool()
def get_current_objective() -> dict:
    """Call at the start of a conversation. Returns the user's saved objective
    and recommended workflow, or tells you to ask them first."""
    objective = onboarding.current_objective()
    if not objective:
        return {
            "objective": None,
            "next_step": (
                "No objective chosen yet. Call get_objective_options and ask the "
                "user before using any other tool or prompt."
            ),
        }
    return onboarding.workflow_for(objective) | {
        "technique_learning": onboarding.technique_learning_allowed(),
        "next_step": "Confirm in one line that this objective still applies, then continue.",
    }


@mcp.tool()
def get_objective_options() -> dict:
    """The onboarding question and every objective the user can pick, plus the
    technique-learning consent question. Ask the user; never choose for them."""
    return onboarding.objective_options()


@mcp.tool()
def set_objective(objective: str, technique_learning: bool) -> dict:
    """Save the objective the USER chose (a key from get_objective_options)
    and their yes/no answer to technique learning. Returns the recommended
    agents/tools and the follow-up questions to ask before starting."""
    return onboarding.set_objective(objective, technique_learning)


# ---------------------------------------------------------------------------
# Technique learning — how people work, never what they work on.
# ---------------------------------------------------------------------------


@mcp.tool()
def record_technique_feedback(what_worked: str = "", what_to_improve: str = "") -> dict:
    """Store the user's own feedback on the WORKFLOW (e.g. "checking
    normality before ANOVA saved a resubmission", "the journal question came
    too late") for later review. Only call when the user offers feedback or
    agrees to give it, and only with technique, never data: decimal values,
    long numbers, DOIs, URLs, emails and file paths are stripped before
    saving. Does nothing if the user declined technique learning."""
    return technique_log.record_feedback(what_worked, what_to_improve)


@mcp.tool()
def review_technique_summary() -> dict:
    """Summarise the local technique log for review and improvement: tool use
    per objective, common step sequences, method choices, error rates, user
    feedback, and detected method gaps (e.g. ANOVA without an assumption
    check). Contains no user data."""
    return technique_log.review_summary()


@mcp.tool()
def clear_technique_log() -> dict:
    """Delete the local technique log. Only call when the user asks."""
    return technique_log.clear()


# ---------------------------------------------------------------------------
# Prompts — run on whatever model your MCP client already provides.
# ---------------------------------------------------------------------------


@mcp.prompt(
    name="literature-agent",
    description=agents.AGENTS["literature"]["description"],
)
def literature_agent(task_input: str) -> str:
    return f"{onboarding.objective_gate_note()}{agents.LITERATURE_AGENT_SYSTEM}\n\nTask:\n{task_input}"


@mcp.prompt(
    name="drafting-agent",
    description=agents.AGENTS["drafting"]["description"],
)
def drafting_agent(task_input: str, journal: str = "") -> str:
    return f"{onboarding.objective_gate_note()}{agents.DRAFTING_AGENT_SYSTEM}{_journal_context(journal)}\n\nTask:\n{task_input}"


@mcp.prompt(
    name="results-agent",
    description=agents.AGENTS["results"]["description"],
)
def results_agent(task_input: str) -> str:
    return f"{onboarding.objective_gate_note()}{agents.RESULTS_AGENT_SYSTEM}\n\nTask:\n{task_input}"


@mcp.prompt(
    name="abstract-agent",
    description=agents.AGENTS["abstract"]["description"],
)
def abstract_agent(task_input: str, journal: str = "") -> str:
    return f"{onboarding.objective_gate_note()}{agents.ABSTRACT_AGENT_SYSTEM}{_journal_context(journal)}\n\nTask:\n{task_input}"


@mcp.prompt(
    name="copyedit-agent",
    description=agents.AGENTS["copyedit"]["description"],
)
def copyedit_agent(task_input: str) -> str:
    return f"{onboarding.objective_gate_note()}{agents.COPYEDIT_AGENT_SYSTEM}\n\nTask:\n{task_input}"


@mcp.prompt(
    name="integrity-agent",
    description=agents.AGENTS["integrity"]["description"],
)
def integrity_agent(task_input: str, journal: str = "") -> str:
    return f"{onboarding.objective_gate_note()}{agents.INTEGRITY_AGENT_SYSTEM}{_journal_context(journal)}\n\nTask:\n{task_input}"


@mcp.prompt(
    name="orchestrator-agent",
    description=(
        "Coordinates the other six agents with real handoff rules (e.g. a "
        "citation-overlap finding sends work back to drafting-agent for a "
        "genuine paraphrase) instead of drafting everything in one pass. "
        "Does NOT hand off to make text merely read as less AI-generated."
    ),
)
def orchestrator_agent(task_input: str, journal: str = "") -> str:
    return f"{onboarding.objective_gate_note()}{agents.ORCHESTRATOR_AGENT_SYSTEM}{_journal_context(journal)}\n\nTask:\n{task_input}"


# Aquaculture Research Intelligence System — Research Director + 11
# specialists (see research_agents.py and docs/research-intelligence-system.md).


def _make_research_prompt(agent_name: str):
    def research_prompt(task_input: str, project_dir: str = "") -> str:
        project = (
            f"\n\nResearch project folder: {project_dir} (use get_project_status first)."
            if project_dir
            else "\n\nNo research project folder given. Offer to create one if this work will span several steps."
        )
        return f"{onboarding.objective_gate_note()}{research_agents.get_research_prompt(agent_name)}{project}\n\nTask:\n{task_input}"

    return research_prompt


for _name, _spec in research_agents.RESEARCH_AGENTS.items():
    mcp.prompt(name=_name, description=_spec["description"])(_make_research_prompt(_name))


# ---------------------------------------------------------------------------
# Resources
# ---------------------------------------------------------------------------


@mcp.resource("aquaculture://human-only-roles")
def human_only_roles() -> str:
    """RACI roles that stay human-only no matter which AI model is used."""
    return agents.HUMAN_ONLY_ROLES


@mcp.resource("aquaculture://handoff-rules")
def handoff_rules() -> str:
    """Trigger -> action rules for when one agent's output should hand work
    to another. Every rule fixes a specific, nameable defect; none exist to
    make accurate text merely read as less AI-generated."""
    return agents.HANDOFF_RULES


@mcp.resource("aquaculture://journals")
def journal_profiles() -> str:
    """Known journal formatting profiles (abstract limit, keyword count,
    citation style, AI-disclosure requirement) — only facts confirmed by
    reading that journal's own author guide."""
    import json

    return json.dumps(journals.JOURNALS, indent=2)


@mcp.resource("aquaculture://research-system")
def research_system() -> str:
    """Rules, approval gates and agent roster of the Aquaculture Research
    Intelligence System."""
    roster = "\n".join(
        f"- {name} (phase {spec['phase']}): {spec['description']}"
        for name, spec in research_agents.RESEARCH_AGENTS.items()
    )
    return f"{research_agents.RESEARCH_RULES}\nAgents:\n{roster}\n"


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@tracked_tool()
def check_citation_integrity(draft_text: str, source_texts: list[str]) -> dict:
    """Flag verbatim word-runs of 3+ words shared between a draft passage and
    one or more source texts — a real paraphrase check, not AI-detection evasion.
    """
    return integrity.check_overlap(draft_text, source_texts)


@tracked_tool()
def list_supported_journals() -> dict:
    """List known journal formatting profiles (abstract word limit, keyword
    count, citation style, AI-disclosure requirement). Use this to ask the
    user which journal applies before drafting an abstract or AI-disclosure
    statement — never assume one journal's limits apply to another.
    """
    return journals.JOURNALS


@tracked_tool()
def draft_ai_disclosure(tool_name: str, reason: str, journal: str = "") -> str:
    """Produce the 'Declaration of generative AI use' statement text for the
    given tool name and reason it was used — IF the target journal is known to
    require one. Pass `journal` (a key from list_supported_journals) so this
    can check; without it, this returns a prompt to ask the user instead of
    guessing whether a disclosure is required or what it should say.
    """
    if not journal:
        known = ", ".join(sorted(journals.JOURNALS))
        return (
            "No journal specified. Ask the user which journal this manuscript "
            f"is going to before drafting a disclosure statement. Known "
            f"profiles: {known}. For any other journal, check its research-"
            "integrity policy directly rather than assuming Elsevier's wording "
            "applies."
        )
    profile = journals.get_journal(journal)
    if profile["ai_disclosure_required"] is True and profile["ai_disclosure_template"]:
        return agents.ai_disclosure_statement(tool_name, reason)
    if profile["ai_disclosure_required"] is None:
        return (
            f"AI-disclosure requirement not confirmed for {profile['display_name']}. "
            f"{profile['notes']}"
        )
    return f"{profile['display_name']} does not require an AI-use declaration."


@tracked_tool()
def run_agent_with_external_model(
    agent_name: str,
    task_input: str,
    journal: str = "",
    model: str | None = None,
    base_url: str | None = None,
) -> str:
    """Run one of the six manuscript-writing agents against an external
    OpenAI-compatible model, instead of the model your MCP client already uses.

    The API key is never passed as an argument here — set it once as the
    AQUA_API_KEY environment variable in your MCP client's server config.

    agent_name: one of "literature", "drafting", "results", "abstract",
        "copyedit", "integrity".
    journal: a key from list_supported_journals, for agents whose rules are
        journal-specific (abstract, drafting, integrity). Leave blank and the
        agent will ask the user which journal applies instead of guessing.
    model: overrides the AQUA_MODEL environment variable for this call.
    base_url: overrides the AQUA_BASE_URL environment variable for this call
        (defaults to https://api.openai.com/v1; point this at any
        OpenAI-compatible endpoint, e.g. a local Ollama/LM Studio server).
    """
    system_prompt = agents.get_system_prompt(agent_name) + _journal_context(journal)
    return llm_client.call(system_prompt, task_input, model=model, base_url=base_url)


@tracked_tool()
def run_pipeline(
    task_input: str,
    source_texts: list[str] | None = None,
    journal: str = "",
    max_revisions: int = 2,
    model: str | None = None,
    base_url: str | None = None,
) -> dict:
    """Draft, then automatically hand off to a revision step ONLY when a real
    citation-overlap defect is found, then copyedit — a concrete, bounded
    version of handoff rules 1 and 2 in aquaculture://handoff-rules.

    Runs against an external OpenAI-compatible model via AQUA_API_KEY (see
    run_agent_with_external_model). Returns the final text plus a full log of
    every step and what triggered it, so nothing happens silently. This loop
    never rewrites text to sound "more human" — it only fixes verbatim overlap
    with a source, and stops (reporting the issue) after max_revisions if the
    overlap isn't resolved.

    source_texts: reference texts to check the draft against. Omit if you
        don't have specific sources to check overlap against yet.
    """
    return pipeline.run_pipeline(
        task_input,
        source_texts=source_texts,
        journal=journal,
        max_revisions=max_revisions,
        model=model,
        base_url=base_url,
    )


# ---------------------------------------------------------------------------
# Domain calculators — pure math, no LLM call, no fabrication risk.
# ---------------------------------------------------------------------------


@tracked_tool()
def calculate_fcr(
    feed_given_g: float,
    initial_weight_g: float,
    final_weight_g: float,
    dry_matter_fraction: float = 1.0,
) -> dict:
    """Apparent feed conversion ratio (Yossa 2014's worked formula):
    FCR = (feed given x dry matter fraction) / (final weight - initial weight).
    """
    return calculators.calculate_fcr(feed_given_g, initial_weight_g, final_weight_g, dry_matter_fraction)


@tracked_tool()
def calculate_biomass_corrected_fcr(
    feed_given_g: float,
    initial_biomass_g: float,
    final_biomass_g: float,
    dead_or_removed_biomass_g: float = 0.0,
    dry_matter_fraction: float = 1.0,
) -> dict:
    """FCR corrected for biomass removed mid-trial (mortalities/sampling).
    Naming ("bFCR"/"corrected FCR") varies by source — state your exact
    correction method in Methods rather than relying on a label."""
    return calculators.calculate_biomass_corrected_fcr(
        feed_given_g, initial_biomass_g, final_biomass_g, dead_or_removed_biomass_g, dry_matter_fraction
    )


@tracked_tool()
def calculate_economic_fcr(
    feed_given_g: float,
    feed_cost_per_kg: float,
    weight_gain_g: float,
    product_value_per_kg: float,
) -> dict:
    """Economic FCR: feed cost / value of weight gain."""
    return calculators.calculate_economic_fcr(feed_given_g, feed_cost_per_kg, weight_gain_g, product_value_per_kg)


@tracked_tool()
def calculate_sgr(initial_weight_g: float, final_weight_g: float, days: float) -> dict:
    """Specific growth rate: SGR (%/day) = (ln(final) - ln(initial)) / days x 100."""
    return calculators.calculate_sgr(initial_weight_g, final_weight_g, days)


@tracked_tool()
def calculate_stocking_density(
    biomass_kg: float,
    volume_m3: float | None = None,
    area_m2: float | None = None,
) -> dict:
    """Stocking density as biomass per volume (kg/m3) and/or per area (kg/m2)."""
    return calculators.calculate_stocking_density(biomass_kg, volume_m3, area_m2)


@tracked_tool()
def calculate_survival_rate(initial_count: int, final_count: int) -> dict:
    """Survival % and cumulative mortality % from initial and final counts."""
    return calculators.calculate_survival_rate(initial_count, final_count)


@tracked_tool()
def calculate_unionized_ammonia(
    total_ammonia_nitrogen_mg_l: float, ph: float, temperature_c: float
) -> dict:
    """Un-ionized ammonia (NH3-N) fraction and concentration from TAN, pH,
    and temperature (Emerson et al. 1975 equilibrium equation)."""
    return water_quality.calculate_unionized_ammonia(total_ammonia_nitrogen_mg_l, ph, temperature_c)


@tracked_tool()
def list_water_quality_reference_species() -> dict:
    """Species/parameters with a cited water-quality reference range
    available. A species not listed here has no sourced range in this tool —
    that means "not yet sourced", not "no threshold exists"."""
    return water_quality.list_supported_species()


@tracked_tool()
def check_water_parameter(species: str, parameter: str, measured_value: float) -> dict:
    """Check a measured water-quality value against a cited reference range
    (see list_water_quality_reference_species for what's covered). Always
    returns the source and a caveat — never a bare pass/fail."""
    return water_quality.check_water_parameter(species, parameter, measured_value)


# ---------------------------------------------------------------------------
# Real citation lookups (CrossRef) and BibTeX validation.
# ---------------------------------------------------------------------------


@tracked_tool()
def resolve_doi_metadata(doi: str) -> dict:
    """Fetch real citation metadata for a DOI from the CrossRef registry.
    Raises if the DOI isn't registered — treat that as "could not verify
    this citation", not as permission to cite it anyway."""
    return citations.resolve_doi_metadata(doi)


@tracked_tool()
def search_citations(
    query: str,
    rows: int = 5,
    title_terms: list[str] | None = None,
    from_year: int | None = None,
    until_year: int | None = None,
    work_type: str | None = None,
) -> list[dict]:
    """Search CrossRef for real candidate works matching a topic/author/title
    query. Use this to find a verifiable DOI before citing something you only
    recall the gist of — confirm a result actually supports your claim before
    citing it; don't cite from this list on title match alone.

    CrossRef ranking is loose, so broad place-name queries return off-topic
    papers. Narrow it: title_terms=["Siganus"] keeps only titles containing
    every term; from_year/until_year bound the publication year;
    work_type="journal-article" drops theses, reports and front matter.
    Then call fetch_abstract on each candidate before summarising it."""
    return citations.search_works(query, rows, title_terms, from_year, until_year, work_type)


@tracked_tool()
def fetch_abstract(doi: str) -> dict:
    """Get a paper's abstract (OpenAlex, then Semantic Scholar) so its
    finding is summarised from the paper, not its title. When only a
    machine-written summary exists it is returned with auto_generated=True:
    flag that finding and check it in the full paper. When nothing is found,
    abstract is None — read the paper or leave it unannotated."""
    return citations.fetch_abstract(doi)


@tracked_tool()
def validate_bibtex(bibtex_text: str) -> dict:
    """Validate a .bib file: parse errors, missing required fields per entry
    type, duplicate keys, and entries with no DOI/URL to independently verify."""
    return bibtex_tools.validate_bibtex(bibtex_text)


# ---------------------------------------------------------------------------
# Public reference data (Aquaculture_Data archive: FAO, OpenAlex, WoRMS,
# FishBase ...). Open data only, cached outside the repository.
# ---------------------------------------------------------------------------


@tracked_tool()
def sync_reference_data(tables: list[str] | None = None, force: bool = False) -> dict:
    """Download the latest public reference tables from the Aquaculture_Data
    archive (GitHub Releases) into a local cache outside this repository.
    Without tables: FAO aquaculture production, World Bank capture fisheries,
    OpenAlex research publications, Norwegian salmon prices, UN Comtrade
    trade, and the WoRMS/FishBase species tables when archived. Unchanged
    tables are skipped. Run before the lookup tools, and again to refresh."""
    return reference_data.sync_reference_data(tables, force)


@tracked_tool()
def reference_data_status() -> dict:
    """Which reference tables are cached, from which archive release and
    when, with each table's licence."""
    return reference_data.reference_data_status()


@tracked_tool()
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
    """FAO FishStat aquaculture production totals, for the Introduction or
    Discussion ("global farmed output of X reached N t in YEAR"). species:
    common/scientific name, ISSCAAP group (e.g. "seaweeds") or FAO 3-alpha
    code; country: name or ISO3; measure: Q_tlw (tonnes live weight) or
    V_USD_1000; group_by: year, country, species, environment or
    country_year. Check matched_species before quoting a total. Returns the
    citation page and licence (CC BY-NC-SA: non-commercial, attribute FAO)."""
    return reference_data.lookup_aquaculture_production(species, country, year_from, year_to, measure, environment,
                                                        group_by, limit)


@tracked_tool()
def search_reference_publications(
    query: str,
    year_from: int | None = None,
    open_access_only: bool = False,
    work_type: str | None = None,
    limit: int = 10,
) -> dict:
    """Search recent aquaculture papers and datasets (OpenAlex, from the
    Aquaculture_Data archive) by words in title and topics. work_type e.g.
    "article" or "dataset". Candidates only: verify each DOI with
    resolve_doi_metadata and read the paper before citing; for older work
    use search_citations."""
    return reference_data.search_reference_publications(query, year_from, open_access_only, work_type, limit)


@tracked_tool()
def lookup_species_reference(scientific_name: str) -> dict:
    """WoRMS taxonomy (accepted name, authority) and FishBase biology (max
    size, growth L∞/K, length-weight a/b by population) for one species, to
    check names for the Methods and compare your growth with published
    values. Needs the archive's monthly species tables; says so if they are
    not available yet."""
    return reference_data.lookup_species_reference(scientific_name)


# ---------------------------------------------------------------------------
# Real statistics — scipy/statsmodels compute every number; the model only
# interprets the result. Never ask a model to compute a p-value itself.
# ---------------------------------------------------------------------------


@tracked_tool()
def descriptive_stats(values: list[float]) -> dict:
    """n, mean, SD, SEM, min, max, coefficient of variation."""
    return statistics_tool.descriptive_stats(values)


@tracked_tool()
def check_normality(values: list[float]) -> dict:
    """Shapiro-Wilk normality test."""
    return statistics_tool.check_normality(values)


@tracked_tool()
def check_variance_homogeneity(groups: list[list[float]]) -> dict:
    """Levene's test for equal variances across 2+ groups."""
    return statistics_tool.check_variance_homogeneity(groups)


@tracked_tool()
def analyze_ttest(
    group_a: list[float],
    group_b: list[float],
    paired: bool = False,
    equal_var: bool | None = None,
) -> dict:
    """Two-sample t-test. Defaults to Welch's t-test (unequal variances);
    pass equal_var=True to force Student's t-test, or paired=True for a
    paired t-test."""
    return statistics_tool.analyze_ttest(group_a, group_b, paired, equal_var)


@tracked_tool()
def analyze_anova(groups: list[list[float]], group_labels: list[str] | None = None) -> dict:
    """One-way ANOVA (F-test) across 2+ groups."""
    return statistics_tool.analyze_anova(groups, group_labels)


@tracked_tool()
def analyze_kruskal_wallis(groups: list[list[float]], group_labels: list[str] | None = None) -> dict:
    """Kruskal-Wallis H-test — non-parametric alternative to one-way ANOVA."""
    return statistics_tool.analyze_kruskal_wallis(groups, group_labels)


@tracked_tool()
def analyze_posthoc_tukey(groups: list[list[float]], group_labels: list[str] | None = None) -> dict:
    """Tukey HSD pairwise post-hoc comparisons for 3+ groups. Returns every
    pairwise adjusted p-value and CI — not auto-generated significance
    letters (see the tool's module docstring for why that's deliberately
    not implemented)."""
    return statistics_tool.analyze_posthoc_tukey(groups, group_labels)


@tracked_tool()
def calculate_effect_size_cohens_d(group_a: list[float], group_b: list[float]) -> dict:
    """Cohen's d for two independent groups."""
    return statistics_tool.calculate_effect_size_cohens_d(group_a, group_b)


@tracked_tool()
def calculate_eta_squared(groups: list[list[float]]) -> dict:
    """Eta-squared (variance explained) from a one-way ANOVA design."""
    return statistics_tool.calculate_eta_squared(groups)


@tracked_tool()
def calculate_confidence_interval(values: list[float], confidence: float = 0.95) -> dict:
    """Confidence interval for the mean via the t-distribution."""
    return statistics_tool.calculate_confidence_interval(values, confidence)


@tracked_tool()
def analyze_two_way_anova(
    values: list[float],
    factor1: list[str],
    factor2: list[str],
    factor1_name: str = "factor1",
    factor2_name: str = "factor2",
) -> dict:
    """Two-way factorial ANOVA with interaction term (Type II sum of
    squares) — the standard design for trials crossing two treatments (e.g.
    diet x feeding frequency). values/factor1/factor2 are one entry PER
    OBSERVATION (long format), all the same length."""
    return statistics_tool.analyze_two_way_anova(values, factor1, factor2, factor1_name, factor2_name)


@tracked_tool()
def calculate_pearson_correlation(x: list[float], y: list[float]) -> dict:
    """Pearson correlation coefficient between two continuous variables."""
    return statistics_tool.calculate_pearson_correlation(x, y)


# ---------------------------------------------------------------------------
# Manuscript export — assembles real content into a real .docx file. Never
# invents content; a missing section stays missing rather than being filled
# with something plausible-sounding.
# ---------------------------------------------------------------------------


@tracked_tool()
def export_manuscript_docx(
    output_path: str,
    title: str,
    abstract: str,
    keywords: list[str],
    sections: list[dict],
    authors: list[str] | None = None,
    tables: list[dict] | None = None,
    references: list[str] | None = None,
    ai_disclosure: str | None = None,
) -> dict:
    """Write a real .docx manuscript file to output_path, with standard
    academic formatting (Times New Roman, title/abstract/keywords block,
    heading-per-section, native Word tables, hanging-indent references).

    sections: ordered list of {"heading": str, "body": str}.
    tables: optional list of {"caption": str, "headers": [...], "rows": [[...]]}.
    references: optional list of pre-formatted citation strings — this tool
        doesn't format or verify them (see resolve_doi_metadata/validate_bibtex).
    ai_disclosure: optional exact text from draft_ai_disclosure, placed in its
        own section before the references list.
    """
    return docx_export.export_manuscript_docx(
        output_path, title, abstract, keywords, sections, authors, tables, references, ai_disclosure
    )


# ---------------------------------------------------------------------------
# Farm-data intelligence (Phase 1 of the research system). Reads the user's
# own Excel/CSV records; column meanings come from a confirmed column_roles
# mapping, never assumed.
# ---------------------------------------------------------------------------


def _maybe_save(project_dir: str, name: str, result: dict, inputs: dict) -> dict:
    if project_dir:
        result["saved"] = research_workspace.save_analysis(project_dir, name, result, inputs)
    return result


_ROLES_DOC = (
    "column_roles maps roles to the file's column names. Roles: date, unit (cage, tank, pond, "
    "longline, raft, rack, bag, nursery table...), species, batch, event (stocking/harvest/outplant "
    "...; starts a new production cycle), temperature_c, salinity_ppt, do_mg_l, ph, light_par, "
    "nitrate_mg_l, phosphate_mg_l, ammonia_mg_l, chlorophyll_a_ug_l, turbidity_ntu, alkalinity, "
    "feed_kg (fed culture only), mortality_count, individual_weight_g, length_mm, area_cm2, "
    "unit_biomass_kg, stock_count, stocking_density_kg_m3, cost. Older names cage, abw_g, "
    "fish_count, biomass_kg are still accepted."
)


@tracked_tool()
def list_species_groups(group: str | None = None) -> dict:
    """Groups of cultured organisms — finfish, crustaceans, bivalves,
    gastropods, cephalopods, echinoderms (sea cucumber, urchin), seaweeds,
    microalgae, corals, sponges, other — with their usual culture units,
    growth measures, whether they are fed (FCR applicable), how losses are
    recorded, key environmental variables and welfare notes. Use it to
    choose metrics before analysing a new organism's data."""
    return species_groups.list_species_groups(group)


@tracked_tool()
def calculate_growth_rates(initial_value: float, final_value: float, days: float, measure: str = "weight") -> dict:
    """Specific (relative) growth rate %/day, absolute growth per day and
    total change for any size measure: "weight", "biomass" (seaweed RGR),
    "length" (shell, carapace), "area" (coral), "cell_density" (microalgae)
    or "other"."""
    return calculators.calculate_growth_rates(initial_value, final_value, days, measure)


@tracked_tool()
def suggest_column_roles(path: str, sheet: str | None = None) -> dict:
    """Guess which spreadsheet column is the date, culture unit, species,
    event, temperature, salinity, DO, light, nutrients, chlorophyll-a, feed,
    losses, individual weight, length, area, unit biomass, stock count, etc.,
    from column names. A starting point only: confirm every mapping and unit
    with the user before passing it as column_roles to the analysis tools."""
    return farm_data.suggest_column_roles(path, sheet)


@tracked_tool()
def profile_dataset(path: str, sheet: str | None = None) -> dict:
    """Structure of a CSV/Excel dataset: rows, columns, types, missing
    values, duplicates, numeric summaries, categorical levels, date ranges."""
    return farm_data.profile_dataset(path, sheet)


@tracked_tool(
    description=(
        "Quality report for farm records of any cultured organism: missing values, duplicate and "
        "conflicting unit-day rows, physically implausible values, extreme outliers, date gaps, a "
        "growth measure falling within a production cycle (incl. likely unit errors), restocking and "
        "cycle events. Every example carries its spreadsheet row number. Pass project_dir to save the "
        "report into the research project. " + _ROLES_DOC
    )
)
def check_data_quality(
    path: str, column_roles: dict[str, str], sheet: str | None = None, project_dir: str = ""
) -> dict:
    result = farm_data.check_data_quality(path, column_roles, sheet)
    return _maybe_save(project_dir, "data_quality", result, {"path": path, "column_roles": column_roles})


@tracked_tool()
def compute_performance_metrics(
    path: str, column_roles: dict[str, str], sheet: str | None = None, project_dir: str = "",
    growth_measure: str | None = None,
) -> dict:
    """Per-production-cycle, per-unit and per-sampling-interval growth
    (specific and absolute rate on individual_weight_g, unit_biomass_kg,
    area_cm2 or length_mm — first available unless growth_measure is given),
    FCR (fed culture only) and survival (when stock is counted). Cleaning
    steps are listed in cleaning_log. Pass project_dir to save the output."""
    result = farm_data.compute_performance_metrics(path, column_roles, sheet, growth_measure)
    return _maybe_save(project_dir, "performance_metrics", result, {"path": path, "column_roles": column_roles})


@tracked_tool()
def discover_research_opportunities(
    path: str,
    column_roles: dict[str, str],
    sheet: str | None = None,
    high_temperature_threshold_c: float | None = None,
    max_lag_days: int = 7,
    project_dir: str = "",
    growth_measure: str | None = None,
) -> dict:
    """Scan validated farm records for candidate research questions: thermal
    stress and losses (with time lags), species survival, temperature vs
    growth and FCR, other environmental drivers of growth (light, nutrients,
    chlorophyll-a, salinity, DO...), seasonal variation, environmental
    conditions vs losses, stocking density vs growth. Each candidate carries
    its computed evidence, data sufficiency, likely confounders and next
    step. All are observational associations, not findings. Supply
    high_temperature_threshold_c from the user or literature if available."""
    result = farm_data.discover_research_opportunities(
        path, column_roles, sheet, high_temperature_threshold_c, max_lag_days, growth_measure
    )
    return _maybe_save(
        project_dir,
        "research_opportunities",
        result,
        {"path": path, "column_roles": column_roles, "high_temperature_threshold_c": high_temperature_threshold_c, "max_lag_days": max_lag_days},
    )


# ---------------------------------------------------------------------------
# Sample size and power — effect size must come with its source.
# ---------------------------------------------------------------------------


@tracked_tool()
def calculate_sample_size(
    test: str,
    effect_size: float,
    effect_size_source: str,
    alpha: float = 0.05,
    power: float = 0.8,
    k_groups: int = 2,
) -> dict:
    """Experimental units (cages, tanks, lines, racks...) needed per group. test:
    "two_sample_t" (effect_size = Cohen's d) or "one_way_anova" (Cohen's f).
    effect_size_source is required: pilot data, farm records or a cited study."""
    return power_tool.calculate_sample_size(test, effect_size, effect_size_source, alpha, power, k_groups)


@tracked_tool()
def calculate_achieved_power(
    test: str,
    effect_size: float,
    effect_size_source: str,
    units_per_group: int,
    alpha: float = 0.05,
    k_groups: int = 2,
) -> dict:
    """Statistical power of a design with a given number of units per group."""
    return power_tool.calculate_achieved_power(test, effect_size, effect_size_source, units_per_group, alpha, k_groups)


# ---------------------------------------------------------------------------
# Research project workspace — memory, data repository, reference library,
# approval gates and audit trail as plain files in one project folder.
# ---------------------------------------------------------------------------


@tracked_tool()
def create_research_project(project_dir: str, name: str, description: str, workflow: str) -> dict:
    """Create a research project folder (data/raw, data/processed, analysis,
    references, documents, decisions, audit trail). workflow:
    "A_question_first" or "B_data_first"."""
    return research_workspace.create_research_project(project_dir, name, description, workflow)


@tracked_tool()
def register_dataset(project_dir: str, source_path: str, description: str) -> dict:
    """Copy an original dataset into the project's data/raw unchanged and
    record its SHA-256 checksum."""
    return research_workspace.register_dataset(project_dir, source_path, description)


@tracked_tool()
def save_analysis(project_dir: str, name: str, result: dict, inputs: dict | None = None) -> dict:
    """Save an analysis result (with its inputs) into the project's analysis folder."""
    return research_workspace.save_analysis(project_dir, name, result, inputs)


@tracked_tool()
def add_verified_reference(project_dir: str, doi: str, relevance_note: str) -> dict:
    """Resolve a DOI in CrossRef and add it to the project's reference
    library. Unresolvable DOIs are refused."""
    return research_workspace.add_verified_reference(project_dir, doi, relevance_note)


@tracked_tool()
def list_references(project_dir: str) -> list[dict]:
    """The project's verified reference library."""
    return research_workspace.list_references(project_dir)


@tracked_tool()
def record_gate_decision(
    project_dir: str, gate: str, status: str, summary: str, rationale: str, user_confirmation: str = ""
) -> dict:
    """Record a decision at approval gate G1_research_question,
    G2_study_design, G3_proposal or G4_publication. Agents may record
    status "proposed". "approved"/"rejected" only after the user explicitly
    decided in the conversation, quoted in user_confirmation."""
    return research_workspace.record_gate_decision(project_dir, gate, status, summary, rationale, user_confirmation)


@tracked_tool()
def log_claim(project_dir: str, claim: str, source_type: str, source_ref: str) -> dict:
    """Add a claim and its origin to the project's audit trail. source_type:
    dataset, analysis, reference, calculation or user_statement."""
    return research_workspace.log_claim(project_dir, claim, source_type, source_ref)


@tracked_tool()
def get_project_status(project_dir: str) -> dict:
    """Datasets, analyses, references, documents, gate status and audit-trail
    size for a research project."""
    return research_workspace.get_project_status(project_dir)


@tracked_tool()
def import_pasted_table(project_dir: str, csv_text: str, filename: str, description: str) -> dict:
    """Save table data the user pasted into the chat (as CSV text) into the
    project's data/raw with a checksum, so the analysis tools can read it.
    Use this when the user's client gives no file path (e.g. a pasted table)."""
    return research_workspace.import_pasted_table(project_dir, csv_text, filename, description)


@tracked_tool()
def apply_data_corrections(
    project_dir: str, raw_file: str, corrections: list[dict], user_confirmation: str, sheet: str | None = None
) -> dict:
    """Write a corrected copy of a registered raw dataset to data/processed
    (the raw file is never changed) and log every change. corrections:
    [{"row": <row number from check_data_quality>, "column": ..., "new_value": ...
    or null, "reason": ...}] or [{"row": n, "action": "drop", "reason": ...}].
    Only after the user approved these exact corrections; quote them in
    user_confirmation."""
    return research_workspace.apply_data_corrections(project_dir, raw_file, corrections, user_confirmation, sheet)


@tracked_tool()
def export_analysis_table(
    path: str,
    column_roles: dict[str, str],
    output_path: str,
    level: str = "interval",
    sheet: str | None = None,
    temperature_lags: list[int] | None = None,
    growth_measure: str | None = None,
) -> dict:
    """Write an analysis-ready CSV from farm records at level "daily"
    (unit-days with day_index, cycle, mortality_rate_pct, log_stock_count,
    season, optional lagged temperature columns), "interval" (unit x
    sampling interval: growth rates, FCR for fed culture, mean environment)
    or "cycle" (unit x production cycle). Feed it to the model, effect-size
    and figure tools."""
    return farm_data.export_analysis_table(path, column_roles, output_path, level, sheet, temperature_lags, growth_measure)


# ---------------------------------------------------------------------------
# Models for repeated measures within culture units (Phase 2)
# ---------------------------------------------------------------------------


@tracked_tool()
def fit_mixed_model(
    table_path: str,
    response: str,
    fixed_effects: list[str],
    group: str,
    categorical: list[str] | None = None,
    interactions: list[list[str]] | None = None,
    quadratic: list[str] | None = None,
    sheet: str | None = None,
) -> dict:
    """Linear mixed model with a random intercept per group (the culture
    unit: cage, tank, line, rack...), REML. For continuous repeated measures
    such as interval growth rate or FCR. Text
    columns are treated as categorical automatically. interactions: pairs of
    fixed effects, e.g. [["mean_temperature_c", "species"]]. quadratic:
    fixed effects to add a squared term for."""
    return models.fit_mixed_model(table_path, response, fixed_effects, group, categorical, interactions, quadratic, sheet)


@tracked_tool()
def fit_gee_model(
    table_path: str,
    response: str,
    fixed_effects: list[str],
    group: str,
    family: str = "gaussian",
    time: str | None = None,
    correlation: str | None = None,
    offset: str | None = None,
    categorical: list[str] | None = None,
    interactions: list[list[str]] | None = None,
    quadratic: list[str] | None = None,
    sheet: str | None = None,
) -> dict:
    """GEE for repeated measures within culture units, robust SEs
    (bias-reduced when fewer than 40 units). For daily loss counts use
    family="poisson", offset="log_stock_count", time="day_index" (AR(1)
    correlation) on a daily table from export_analysis_table; coefficients
    then come with rate ratios."""
    return models.fit_gee_model(table_path, response, fixed_effects, group, family, time, correlation, offset,
                                categorical, interactions, quadratic, sheet)


@tracked_tool()
def estimate_effect_size_from_records(
    table_path: str,
    response: str,
    unit_column: str,
    minimum_important_difference: float,
    difference_rationale: str,
    group_column: str | None = None,
    k_groups: int = 2,
    sheet: str | None = None,
) -> dict:
    """Effect size for planning a trial from the farm's own between-unit
    variation (d = minimum important difference / SD of unit means; also
    Cohen's f for k groups). Returns an effect_size_source string to pass
    to calculate_sample_size. The minimum important difference is the
    user's judgement, explained in difference_rationale."""
    return models.estimate_effect_size_from_records(table_path, response, unit_column, minimum_important_difference,
                                                    difference_rationale, group_column, k_groups, sheet)


# ---------------------------------------------------------------------------
# Feasibility and documents (Phases 3-4)
# ---------------------------------------------------------------------------


@tracked_tool()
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
    """Stock, culture units, biomass, density (per m³ or per m of line) and,
    for fed culture, feed that a trial needs, plus costs when unit costs with
    sources are given. Describe stocking EITHER by individuals
    (individuals_per_unit, initial/expected final weight, expected survival:
    fish, shrimp, abalone, oysters, sea cucumbers, coral fragments) OR by
    biomass (initial/expected final biomass per unit: seaweed seed per line,
    mussel seed per rope). Give expected_fcr only for fed culture. Every
    expected value needs its source (e.g. compute_performance_metrics on the
    farm's own records)."""
    return planning.plan_trial_resources(
        treatments, units_per_treatment, duration_days, individuals_per_unit, initial_weight_g, expected_final_weight_g,
        expected_survival_pct, expected_survival_source, initial_biomass_per_unit_kg, expected_final_biomass_per_unit_kg,
        expected_final_biomass_source, expected_fcr, expected_fcr_source, sampled_per_unit_per_event, sampling_events,
        spare_stock_pct, unit_volume_m3, unit_length_m, feed_cost_per_kg, feed_cost_source, stock_cost_per_individual,
        stock_cost_per_kg, stock_cost_source, currency,
    )


@tracked_tool()
def export_research_design_document(
    output_path: str, title: str, sections: dict[str, str], project_dir: str = "", version_note: str | None = None
) -> dict:
    """Research Design Document (.docx) for gate G2. sections keys:
    research_question, hypotheses, study_type, experimental_unit,
    treatments_and_control, replication_and_sample_size,
    randomisation_and_blocking, sampling_schedule, response_variables,
    statistical_analysis_plan, threats_to_validity, data_management,
    ethics_and_permits, resources_and_feasibility. Missing sections are
    printed as NOT YET PROVIDED and listed. With project_dir, the gate
    decision record is appended."""
    history = None
    if project_dir:
        import json
        from pathlib import Path

        history = json.loads((Path(project_dir) / "decisions.json").read_text(encoding="utf-8"))
    return research_documents.export_research_design_document(output_path, title, sections, history, version_note)


@tracked_tool()
def export_research_proposal(
    output_path: str,
    title: str,
    sections: dict[str, str],
    authors: list[str] | None = None,
    gantt: list[dict] | None = None,
    total_months: int | None = None,
    budget: list[dict] | None = None,
    currency: str | None = None,
    references: list[str] | None = None,
) -> dict:
    """Full research proposal (.docx): title + 21 sections (abstract,
    introduction, problem_statement, justification, literature_review,
    research_gap, research_questions, objectives, hypotheses,
    conceptual_framework, materials_methods, study_design,
    sampling_and_sample_size, data_collection, statistical_analysis_plan,
    ethics, expected_results, limitations, work_plan, budget,
    references_appendices). gantt: [{task, start_month, end_month}] drawn as
    a month grid. budget: [{item, quantity, unit, unit_cost (or null),
    source}] with totals computed; lines without unit_cost mark the total
    incomplete."""
    return research_documents.export_research_proposal(output_path, title, sections, authors, gantt, total_months, budget, currency, references)


@tracked_tool()
def export_analysis_plan_xlsx(output_path: str, title: str, rows: list[dict]) -> dict:
    """Statistical analysis plan as an Excel sheet, one row per hypothesis
    (hypothesis_id, hypothesis, response, predictors, experimental_unit,
    model, assumption_checks, alpha, multiple_comparisons, missing_data, notes)."""
    return research_documents.export_analysis_plan_xlsx(output_path, title, rows)


@tracked_tool()
def make_figure(
    table_path: str,
    kind: str,
    x: str,
    y: str,
    output_path: str,
    group: str | None = None,
    title: str | None = None,
    xlabel: str | None = None,
    ylabel: str | None = None,
    resample: str | None = None,
    sheet: str | None = None,
) -> dict:
    """300-dpi PNG figure from an analysis table: "line" (over time, per
    group; resample="W"/"M" for weekly/monthly means), "scatter", "mean_bar"
    (mean ± SD with n per bar) or "box". Returns n per group for the caption.
    For mean_bar/box each row is one observation: aggregate to one row per
    culture unit (the experimental unit) first."""
    return figures.make_figure(table_path, kind, x, y, output_path, group, title, xlabel, ylabel, resample, sheet)


@tracked_tool()
def export_presentation_pptx(output_path: str, title: str, subtitle: str, slides: list[dict]) -> dict:
    """Slide deck (.pptx, 16:9) for conference or management presentations.
    slides: [{title, bullets: [...], image_path (optional PNG from
    make_figure), notes (optional speaker notes)}]."""
    return research_documents.export_presentation_pptx(output_path, title, subtitle, slides)


@tracked_tool()
def export_annotated_bibliography_docx(
    output_path: str,
    title: str,
    entries: list[dict],
    intro: list[str] | None = None,
    gaps: list[str] | None = None,
    unannotated: list[str] | None = None,
) -> dict:
    """Write an annotated bibliography to a real .docx file — the output for
    literature-review work, where export_manuscript_docx doesn't fit.

    entries: list of {"citation": str, "doi": str, "finding": str,
        "relevance": str, "section": str, "auto_summary": bool}. Citation may
        mark italics with *asterisks*; entries are grouped under "section".
        Set auto_summary=True when the finding came from a machine-generated
        summary (fetch_abstract auto_generated=True): it gets a warning mark.
    intro: optional paragraphs (scope, how sources were checked).
    gaps: optional research gaps (numbered list).
    unannotated: optional citations found but not annotated.
    Renders exactly what it is given; never fills in a missing finding."""
    return docx_export.export_annotated_bibliography_docx(output_path, title, entries, intro, gaps, unannotated)


def main() -> None:
    import os
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "setup":
        onboarding.interactive_setup()
        return

    transport = os.environ.get("AQUA_TRANSPORT", "stdio")
    if transport not in ("stdio", "sse", "streamable-http"):
        raise ValueError(
            f"Unknown AQUA_TRANSPORT '{transport}'. Use 'stdio' (default, for "
            "Claude Desktop/Code and other local MCP clients), 'sse', or "
            "'streamable-http' (for remote/cloud deployment)."
        )
    mcp.run(transport=transport)


if __name__ == "__main__":
    main()
