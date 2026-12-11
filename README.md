# Aquaculture Manuscript MCP

An [MCP](https://modelcontextprotocol.io) server that exposes aquaculture
manuscript-writing agents — derived from this project's RACI matrix — to Claude
Desktop, Claude Code, or any other MCP-compatible client. Once installed and
connected, the agents show up inside your normal chat; no copy-pasting prompts.
They also hand work to each other on real defects (see "Agents talking to each
other" below) rather than drafting everything in one uncoordinated pass.

## What it is

Six writing agents, one per AI-automatable role in the RACI matrix, plus an
orchestrator that hands work between them:

| Agent | RACI role | Does |
|---|---|---|
| `literature-agent` | Information & Lit Experts | Finds/vets real citations, never fabricates them |
| `drafting-agent` | Writing & Editorial | Drafts Introduction, Materials & Methods, Discussion |
| `results-agent` | Writing & Editorial (from supplied data) | Turns your real data/tables into Results prose |
| `abstract-agent` | Writing & Editorial | Title, Abstract, Keywords (journal-specific limits) |
| `copyedit-agent` | Writing & Editorial | Sentence-level polishing, never changes claims/data |
| `integrity-agent` | AI & Plagiarism | Real citation-overlap check + journal-aware AI-use disclosure |
| `orchestrator-agent` | — | Coordinates the six above using real handoff rules |

Roles that stay human-only regardless of model (PI accountability, IACUC/legal,
physical data collection, grant sign-off, peer review, running an actual
similarity-scan tool) are listed via the `aquaculture://human-only-roles`
resource — the server does not attempt them.

**Journal rules are not hard-coded.** Abstract word limits, keyword counts,
citation style, and whether an AI-use declaration is required all differ by
journal (confirmed: Elsevier's *Aquaculture* requires a 250-word abstract, 5-7
keywords, and a mandatory AI-disclosure statement; Wiley's *Aquaculture
Research* is a 200-word abstract, 4-6 keywords, APA citations, and its
AI-disclosure policy wasn't visible in the guide pages checked). The
`abstract-agent`, `drafting-agent`, and `integrity-agent` prompts take an
optional `journal` argument (a key from `list_supported_journals`); without
one, they're instructed to ask you which journal applies rather than default
to a number from a different one.

**This server does not help evade AI-detection or plagiarism-scan tools.** Every
agent is built to disclose AI assistance (see `integrity-agent` /
`draft_ai_disclosure`) and to never fabricate data or citations. See
`src/aquaculture_manuscript_mcp/agents.py` for the exact rules baked into each one.

**New here?** Follow the step-by-step guide: [docs/how-to-use.md](docs/how-to-use.md).

## Install

Requires Python 3.10+.

```bash
git clone https://github.com/oceanfarm1992-design/aquaculture-manuscript-mcp.git
cd aquaculture-manuscript-mcp
pip install -e .
```

This installs the `aquaculture-manuscript-mcp` command, which runs the server
over stdio (the standard MCP transport for desktop clients).

### First run: tell it your objective

Right after installing, run:

```bash
aquaculture-manuscript-mcp setup
```

It asks **what your objective is** and routes you to the agents and tools
that fit:

| Objective key | What you get |
|---|---|
| `literature_review` | Literature review only: find, vet and summarise published work |
| `literature_for_my_data` | Literature matching your own species, treatments and variables (you describe the design; raw numbers aren't needed) |
| `data_analysis` | Calculators, water-quality checks and statistics, no drafting |
| `farm_data_research` | Research opportunities in your own farm records (quality checks, growth/FCR/survival, candidate topics) |
| `research_planning` | Hypotheses, experimental design, sample size, resources and a full proposal |
| `draft_sections` | Draft or revise particular sections |
| `full_manuscript` | End-to-end manuscript, integrity checks and .docx export |
| `submission_check` | Pre-submission citation, BibTeX, journal-limit and AI-disclosure checks |

If you skip `setup`, the server asks the same question in chat: its MCP
instructions tell the client model to call `get_current_objective` first,
the `start-here` prompt asks it, and every agent prompt asks for the
objective before working until one is chosen. Run `setup` again, or ask in
chat, to change it.

### Technique learning (how you work, never your data)

During setup you're also asked whether the server may keep an anonymous,
**local** log of *how* you work, so the workflow can be reviewed and
improved. It's off unless you say yes.

- **Kept:** which tool ran, whether it succeeded (and the error type if not),
  your objective key, a random per-run session id (to see step order), and
  method choices only: paired/Welch t-test, confidence level, journal
  profile key, number of groups or factor levels, whether sources, tables or
  an AI disclosure were supplied.
- **Never kept:** measurements, group labels, factor names, manuscript text,
  sources, search queries, DOIs, file paths or author names. Arguments are
  dropped unless they're on a short allow-list.
- **Your feedback:** `record_technique_feedback` stores notes about the
  workflow, after removing decimal values, long numbers, DOIs, URLs, emails
  and file paths.
- **Review:** `review_technique_summary` shows tool use per objective,
  common step sequences, error rates, feedback, and detected method gaps
  (e.g. ANOVA run before any normality/variance check, .docx exported
  without a citation-integrity check, journals people use that have no
  profile yet).
- **Control:** everything lives in `~/.aquaculture-manuscript-mcp/`
  (override with `AQUA_HOME`). `clear_technique_log` deletes the log;
  `AQUA_TECHNIQUE_LOG=off` disables it regardless of your answer. Nothing is
  sent anywhere. If you want to help improve the project, share the
  summary yourself.

### Find the right `command` path for your MCP client — read this before wiring it up

This is the step that actually trips people up, so it gets its own section.
**Your MCP client (Claude Desktop, Claude Code, etc.) launches the server as
its own process — it does NOT inherit your terminal's activated virtualenv.**

- If you installed with **no virtualenv** (system/user Python) and your
  Python Scripts/bin directory is on `PATH`, the bare command
  `aquaculture-manuscript-mcp` will work as-is in the config below.
- If you installed inside a **virtualenv** (recommended, and what these docs'
  own testing used), the bare command will silently fail to launch — the
  client has no way to find it. Use the **absolute path** to that venv's copy
  of the entry point instead:
  - Windows: `<path-to-repo>\.venv\Scripts\aquaculture-manuscript-mcp.exe`
  - macOS/Linux: `<path-to-repo>/.venv/bin/aquaculture-manuscript-mcp`

  Find it quickly with `where aquaculture-manuscript-mcp` (Windows, venv
  activated) or `which aquaculture-manuscript-mcp` (macOS/Linux).

## Connect it to Claude Desktop

Edit Claude Desktop's config file:

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

Add an entry under `mcpServers`, using whichever `command` applies from the
section above (Windows paths need double backslashes in JSON):

```json
{
  "mcpServers": {
    "aquaculture-manuscript-writing": {
      "command": "aquaculture-manuscript-mcp"
    }
  }
}
```

or, for a virtualenv install on Windows:

```json
{
  "mcpServers": {
    "aquaculture-manuscript-writing": {
      "command": "C:\\path\\to\\aquaculture-manuscript-mcp\\.venv\\Scripts\\aquaculture-manuscript-mcp.exe"
    }
  }
}
```

Restart Claude Desktop. The manuscript and research agents now appear as
prompts you can attach to a conversation (paperclip / prompts menu), and the
tools are available for Claude to call directly.

When run this way, **the prompts use Claude itself** to draft — no API key needed.

## Connect it to Claude Code or any other MCP client

Any MCP-compatible client works the same way — point it at the same `command`
(same caveat about venv vs. system Python applies). For Claude Code
specifically, add the same `mcpServers` block to a `.mcp.json` file in your
project root instead of editing a global config file. Consult other clients'
docs for where they keep MCP server config.

### Verify it's working before wiring it into a client

The [MCP Inspector](https://github.com/modelcontextprotocol/inspector) can
connect directly to the installed command and let you call tools by hand —
useful for confirming the install before trusting a client's UI. Its exact
CLI flags differ between v1 and v2 and are moving targets, so check its own
README for the current invocation; point it at the same `command` path from
the section above.

## Using a different / specific model (bring your own token)

If you want a particular agent to run against a specific model — not just
whatever model your MCP client happens to use — call the
`run_agent_with_external_model` tool. It talks to **any OpenAI-compatible
endpoint** (OpenAI itself, a local Ollama/LM Studio server, or any other provider
that mirrors the OpenAI chat-completions API).

Set these as environment variables in your MCP client's server config (`env`
block) — **never** pass the API key as a tool argument or in chat:

```json
{
  "mcpServers": {
    "aquaculture-manuscript-writing": {
      "command": "aquaculture-manuscript-mcp",
      "env": {
        "AQUA_API_KEY": "sk-...",
        "AQUA_BASE_URL": "https://api.openai.com/v1",
        "AQUA_MODEL": "gpt-4o-mini"
      }
    }
  }
}
```

`AQUA_BASE_URL` defaults to `https://api.openai.com/v1` if omitted; point it at
any other OpenAI-compatible base URL to use a different provider. See
`.env.example` for a local-development template (useful if you run/test the
server outside an MCP client).

## Agents talking to each other

The agents hand work back and forth when a *specific, nameable defect* is
found — not to make accurate text merely read as less AI-generated. Full rules
are in `aquaculture://handoff-rules` (also in `agents.HANDOFF_RULES`); the
short version:

- `drafting-agent` output goes to `copyedit-agent`, then `integrity-agent`.
- `integrity-agent` (or `check_citation_integrity`) finds a verbatim overlap
  with a source -> the flagged phrase goes back to `drafting-agent` with an
  explicit instruction to paraphrase in original sentence structure -> re-check.
- `integrity-agent` finds an unsupported *background* claim -> handed to
  `literature-agent` to find a real citation. An unsupported *results* claim is
  never handed off to be invented — the loop stops and asks you instead.
- `abstract-agent`'s numbers get cross-checked against `results-agent`'s actual
  output before anything is called final.

Two ways to use this:

1. **`orchestrator-agent` prompt** — attach it in Claude Desktop (or any MCP
   client) instead of an individual agent prompt. It instructs the connected
   model to call the other prompts/tools in the right order and actually
   perform the handoffs, using no API key (it runs on your client's model).
2. **`run_pipeline` tool** — a concrete, bounded implementation of the
   citation-overlap handoff (rules 1–2 above) that runs headlessly against an
   external model via `AQUA_API_KEY`: draft -> check -> revise (only if a real
   overlap was found) -> re-check -> copyedit, capped at `max_revisions` and
   returning a full step-by-step log so nothing happens silently.

## Aquaculture Research Intelligence System (12 research agents)

A second team of agents works *upstream* of the manuscript agents: it takes a
farm's own records (or a research idea) through to a research proposal. One
`research-director` prompt routes work to eleven specialists and stops for
your approval at four gates (G1 research question, G2 study design, G3
proposal, G4 publication). Full design: [docs/research-intelligence-system.md](docs/research-intelligence-system.md).

| Phase | Agent prompts | What backs them |
|---|---|---|
| 0 | `research-director` | project workspace + every agent |
| 1 — research intelligence | `data-intelligence-agent`, `opportunity-discovery-agent`, `literature-review-agent` | farm-data tools, approved corrections, CrossRef, reference library |
| 2 — research design | `question-hypothesis-agent`, `statistical-analysis-agent`, `experimental-design-agent`, `methodology-agent` | GEE and mixed models, effect size from farm records, sample size, design document, analysis plan |
| 3 — proposal | `feasibility-agent`, `proposal-writing-agent`, `ethics-validation-agent` | resource planner, 22-part proposal (.docx) with Gantt and budget, integrity check |
| 4 — publication | `publication-agent` | the six manuscript agents, figures, slides |

Two starting points: **Workflow A** (question first, e.g. heat stress in
Sobaity, Shaam and Gabit) and **Workflow B** (data first: upload years of
growth, feeding, mortality and water-quality records). Farm data are treated
as observational: the system reports candidate associations with data
sufficiency and confounders, and recommends a controlled study when a
question is causal.

Worked run, from synthetic cage-farm records to a research proposal: [examples/cage_farm_workflow](examples/cage_farm_workflow/README.md).

**Giving it your data.** The tools read files on the computer running the
server, so give a path (e.g. `D:\farm\records.xlsx`). If your client only lets
you attach or paste a table, paste it as CSV and the Director saves it into
the project with `import_pasted_table`.

### Not only fish

The research system covers every cultured group: finfish, crustaceans and
other marine arthropods, bivalves, gastropods, cephalopods, echinoderms (sea
cucumbers, urchins), seaweeds, microalgae, corals, sponges and others.
`list_species_groups` gives, for each group, the usual culture units, how
growth is measured, whether it is fed (so whether FCR applies), how losses
are recorded, the key environmental variables and welfare notes.

| Group | Typical unit | Growth measured as | FCR? |
|---|---|---|---|
| Finfish, crustaceans, gastropods, cephalopods | cage, tank, pond, raceway | individual weight (and length) | yes |
| Bivalves | longline, raft, rack, bag | shell length, whole weight, biomass per bag | no (open water) |
| Sea cucumbers, urchins | pond, pen, tank, IMTA | individual weight, test diameter | only if fed |
| Seaweeds | longline, raft, net, tank | fresh biomass per line (RGR) | no |
| Corals | nursery table or tree, tank | fragment area, extension, buoyant weight | no |
| Microalgae | photobioreactor, raceway | biomass or cell density | no |

Species-specific thresholds are never assumed: they come from you or a
verified reference.

### Farm-data tools (Phase 1)

Every analysis tool takes a `column_roles` mapping from roles to your file's
own column names, so any spreadsheet layout works (Excel and CSV):

- **identity:** `date`, `unit` (cage, tank, pond, longline, raft, rack, bag,
  nursery table, bioreactor), `species`, `batch`, `event` (stocking, harvest,
  partial harvest, outplant, transfer, grading: these start a new production cycle)
- **environment:** `temperature_c`, `salinity_ppt`, `do_mg_l`, `ph`, `light_par`,
  `nitrate_mg_l`, `phosphate_mg_l`, `ammonia_mg_l`, `chlorophyll_a_ug_l`,
  `turbidity_ntu`, `alkalinity`, `stocking_density_kg_m3`
- **stock and growth:** `individual_weight_g`, `length_mm`, `area_cm2`,
  `unit_biomass_kg`, `stock_count`, `mortality_count`, `feed_kg` (fed culture only), `cost`

Older names (`cage`, `abw_g`, `fish_count`, `biomass_kg`) still work.

- `suggest_column_roles(path)` — guesses the mapping from column names; confirm it before use.
- `profile_dataset(path)` — rows, types, missing values, duplicates, date ranges.
- `check_data_quality(path, column_roles)` — implausible values, conflicting
  unit-day rows, gaps, falls in the growth measure (incl. likely unit errors such
  as kg entered for g, or a harvest not recorded as an event), restocking and cycle events.
- `compute_performance_metrics(path, column_roles, growth_measure=None)` —
  specific and absolute growth rate on the chosen measure, FCR (fed culture
  only) and survival (counted stock), per sampling interval and per production
  cycle. Nothing is computed across a restock, harvest or outplant.
- `discover_research_opportunities(path, column_roles, high_temperature_threshold_c=None)`
  — thermal stress vs losses (with lags), species survival, temperature vs
  growth and FCR, other environmental drivers of growth (light, nutrients,
  chlorophyll-a, ...), seasonal variation, environment vs losses, density vs
  growth, each with evidence, data sufficiency and confounders.
- `calculate_growth_rates(initial, final, days, measure)` — specific/relative and
  absolute growth for weight, biomass (seaweed RGR), length, area or cell density.

The analysis tools accept `project_dir` to save their output into a research project.

- `export_analysis_table(path, column_roles, output_path, level)` — analysis-ready
  CSV at `daily` (with `day_index`, `log_stock_count`, cycle, season, optional
  lagged temperature), `interval` or `cycle` level.

### Models, effect size and planning (Phases 2–3)

- `fit_gee_model` — repeated measures within culture units; Poisson with
  `log_stock_count` offset for daily losses (rate ratios), AR(1) over
  `day_index`, bias-reduced robust SEs with few units.
- `fit_mixed_model` — random intercept per unit for interval/cycle outcomes.
- `estimate_effect_size_from_records` — effect size from between-unit
  variation and your minimum important difference, ready for `calculate_sample_size`.
- `plan_trial_resources` — stock by individuals (fish, shrimp, oysters, coral
  fragments) or by biomass (seaweed seed per line), units, density per m³ or per
  m of line, feed only for fed culture; costs only from unit costs you supply
  with a source.

### Research documents

- `export_research_design_document` — the G2 design document (.docx).
- `export_research_proposal` — 22-part proposal (.docx) with a Gantt chart and
  a budget table whose totals are computed; uncosted lines mark it incomplete.
- `export_analysis_plan_xlsx`, `make_figure` (300-dpi PNG), `export_presentation_pptx`.
- Missing sections are printed as **NOT YET PROVIDED** and listed, never filled in.

### Research project workspace

`create_research_project`, `register_dataset` (raw data copied unchanged with
SHA-256), `import_pasted_table`, `apply_data_corrections` (by row number, with
your quoted approval; writes a corrected copy), `save_analysis`, `add_verified_reference` (CrossRef-resolved only),
`list_references`, `record_gate_decision` (approval needs the user's quoted
decision), `log_claim` (audit trail; needs a source), `get_project_status`.

### Sample size and power

`calculate_sample_size` and `calculate_achieved_power` (two-sample t-test,
one-way ANOVA), counted in cages/tanks. Both require `effect_size_source`, so
every sample size in a proposal traces to pilot data, farm records or a
cited study.

## Tools reference

### Onboarding and technique learning

- `get_current_objective()` — the saved objective and its recommended
  workflow, or an instruction to ask the user first.
- `get_objective_options()` / `set_objective(objective, technique_learning)`
  — the onboarding question and saving the user's answer.
- `record_technique_feedback(what_worked, what_to_improve)`,
  `review_technique_summary()`, `clear_technique_log()` — see "Technique
  learning" above.
- `start-here` prompt — asks the objective question in chat.

- `check_citation_integrity(draft_text, source_texts)` — flags any run of 3+
  consecutive words shared between your draft and a source, no LLM call
  involved. A real paraphrase check.
- `list_supported_journals()` — returns the known journal profiles (abstract
  limit, keyword count, citation style, AI-disclosure requirement), each with
  only facts confirmed by actually reading that journal's author guide.
- `draft_ai_disclosure(tool_name, reason, journal="")` — returns the exact
  "Declaration of generative AI use" paragraph text, but only once `journal`
  identifies a profile confirmed to require one; otherwise it tells you to ask
  rather than guessing.
- `run_agent_with_external_model(agent_name, task_input, journal="", model=None, base_url=None)`
  — runs any of the six agents against an external OpenAI-compatible model using
  `AQUA_API_KEY`.
- `run_pipeline(task_input, source_texts=None, journal="", max_revisions=2, model=None, base_url=None)`
  — the bounded draft/check/revise/copyedit loop described above; returns
  `{final_text, revisions_used, clean, log}`.

### Domain calculators (pure math, no LLM call, fully unit-tested)

- `calculate_fcr`, `calculate_biomass_corrected_fcr`, `calculate_economic_fcr`
  — feed conversion ratio and its variants (formula documented per function;
  terminology for "eFCR"/"bFCR" varies by source, so state your exact method
  in Methods rather than relying on the label).
- `calculate_sgr` — specific growth rate, `SGR = (ln(Wf) - ln(Wi)) / days x 100`.
- `calculate_stocking_density` — biomass per volume (kg/m3) and/or area (kg/m2).
- `calculate_survival_rate` — survival % and cumulative mortality %.
- `calculate_unionized_ammonia` — NH3-N fraction/concentration from TAN, pH,
  and temperature (Emerson et al. 1975 equilibrium equation — general aquatic
  chemistry, not species-specific).
- `check_water_parameter(species, parameter, measured_value)` /
  `list_water_quality_reference_species()` — checks a value against a cited
  reference range. **Only two species are covered** (Nile tilapia, Pacific
  whiteleg shrimp) because those are what a source-backed range could
  actually be found for — an unlisted species means "not yet sourced," not
  "no threshold exists." Every result carries its source and a caveat that
  it's a sanity check, not a citable threshold by itself.

### Real citation tools

- `resolve_doi_metadata(doi)` / `search_citations(query, rows=5)` — real
  lookups against the CrossRef registry (api.crossref.org), so the
  literature-agent's "never fabricate a citation" rule has an actual external
  source to check against instead of relying on model memory.
- `search_citations` also takes `title_terms`, `from_year`, `until_year`
  and `work_type`. CrossRef's keyword ranking is loose: a broad query such
  as "rabbitfish aquaculture United Arab Emirates" returns mostly papers
  about the UAE. `title_terms=["Siganus"]` adds the term to the query and
  keeps only titles that contain it; `work_type="journal-article"` drops
  theses, reports and front matter.
- `fetch_abstract(doi)` — the paper's abstract from OpenAlex, then Semantic
  Scholar, so findings are summarised from the paper rather than its title.
  When only Semantic Scholar's machine-written TLDR exists it comes back with
  `auto_generated: true`: flag that finding and check it in the full paper
  (these summaries can be wrong). When nothing is found, `abstract` is
  `null`, and the paper should be read or left unannotated.
- `validate_bibtex(bibtex_text)` — parse errors, missing required fields per
  entry type, duplicate keys, entries with no DOI/URL.

### Public reference data (Aquaculture_Data archive)

[Aquaculture_Data](https://github.com/oceanfarm1992-design/Aquaculture_Data)
collects open public data and keeps weekly snapshots as GitHub Releases. These
tools download the tables into a local cache **outside this repository**
(`~/.aquaculture-manuscript-mcp/reference-data`, or `AQUA_REFERENCE_DATA_DIR`)
and answer lookups from it. No key is needed. To raise GitHub's limit of 60
requests per hour, set `GITHUB_TOKEN` in the server's environment. Use
`AQUA_REFERENCE_DATA_REPO` to point at a fork.

- `sync_reference_data(tables=None, force=False)` downloads or refreshes the
  tables. With no `tables` it fetches the default set:
  - FAO aquaculture production
  - World Bank capture fisheries
  - OpenAlex research publications
  - Norwegian salmon prices
  - UN Comtrade trade
  - the WoRMS and FishBase species tables, once they are archived

  Tables that have not changed are skipped. Big tables such as
  `eurostat_aquaculture_production` (about 190 MB) are fetched only when you
  name them in `tables`.
- `reference_data_status()` lists the cached tables, the release they came
  from and their licences.
- `lookup_aquaculture_production(species, country, year_from, year_to, measure, environment, group_by)`
  returns FAO FishStat totals for the Introduction and Discussion. It also
  returns:
  - the species and countries that matched, so you can check a partial name
    did not catch extra species;
  - which cells FAO imputed or estimated;
  - the FAO release to cite.
- `search_reference_publications(query, year_from, open_access_only, work_type)`
  searches recent OpenAlex papers and datasets. The results are only
  candidates: verify each one with `resolve_doi_metadata` before citing it.
- `lookup_species_reference(scientific_name)` returns:
  - WoRMS taxonomy and authority;
  - FishBase maximum size;
  - growth parameters (L∞, K) and length-weight parameters (a, b) for each
    population.

  It needs the archive's monthly species tables.

FAO and FishBase data are licensed for **non-commercial use with
attribution**. Every result carries its source, the page to cite and the
licence. The archive holds open data only. Your farm records are never sent
to it, and nothing from the cache is committed here.

### Real statistics (scipy/statsmodels — the model never computes a p-value itself)

- `descriptive_stats`, `check_normality` (Shapiro-Wilk), `check_variance_homogeneity` (Levene's).
- `analyze_ttest` (Welch's by default), `analyze_anova`, `analyze_kruskal_wallis`.
- `analyze_posthoc_tukey` — pairwise Tukey HSD with adjusted p-values and CIs
  for 3+ groups. **Does not auto-generate a/b/c significance letters.**
  Naive greedy letter-assignment gets this wrong in cases where a group must
  share a letter with two other groups that are themselves significantly
  different from each other — this is exactly why R's `multcompView` package
  exists as dedicated, carefully-verified machinery rather than a one-line
  loop. Getting it wrong would silently mislabel a published table, so this
  tool returns the full, unambiguous pairwise matrix instead and leaves
  letter-assignment to a human (or a future, properly-verified
  implementation) — see the module docstring in `tools/statistics.py`.
- `calculate_effect_size_cohens_d`, `calculate_eta_squared`,
  `calculate_confidence_interval`.
- `analyze_two_way_anova` — two-way factorial ANOVA with interaction term
  (Type II SS), for crossed two-treatment designs (e.g. diet x feeding
  frequency) — the standard layout for most nutrition trials, not an edge
  case. Validated against an independently hand-written statsmodels script
  on a real 18-tank tilapia trial (exact match on F/eta-squared for every
  term). Factor names are never interpolated into the underlying formula
  string.
- `calculate_pearson_correlation`.

### Manuscript export

- `export_manuscript_docx(output_path, title, abstract, keywords, sections, authors=None, tables=None, references=None, ai_disclosure=None)`
  — assembles real structured content into an actual `.docx` file (Times New
  Roman, title/abstract/keywords block, heading-per-section, native Word
  tables, hanging-indent references, AI-disclosure section). Renders exactly
  what it's given — a missing section stays missing rather than being filled
  with something plausible-sounding.
- `export_annotated_bibliography_docx(output_path, title, entries, intro=None, gaps=None, unannotated=None)`
  — the output for literature-review work. Each entry is
  `{citation, doi, finding, relevance, section, auto_summary}`: entries are
  grouped by section, references get a hanging indent and a clickable DOI,
  and `auto_summary` findings are marked ⚠ with a note to check the paper.
  Missing findings are left out, never filled in.

## Deployment

Default transport is `stdio` (what Claude Desktop/Code and most local MCP
clients expect). For a remote/cloud deployment, set `AQUA_TRANSPORT=sse` or
`AQUA_TRANSPORT=streamable-http` in the environment before running the
server. A `Dockerfile` is included:

```bash
docker build -t aquaculture-manuscript-mcp .
docker run -e AQUA_TRANSPORT=stdio -i aquaculture-manuscript-mcp
```

## Development

```bash
python -m venv .venv
source .venv/bin/activate   # or .venv\Scripts\activate on Windows
pip install -e ".[dev]"
pytest -q                    # or: pytest -q -m "not network" to skip CrossRef calls
aquaculture-manuscript-mcp   # runs the stdio server directly, for manual testing
```

`mcp dev src/aquaculture_manuscript_mcp/server.py` also works (launches the
MCP Inspector against this file directly) as long as the package itself is
installed in the environment `mcp dev` runs in — it imports `server.py` in a
way that requires `aquaculture_manuscript_mcp` to already be a real,
importable package, not just a loose file.

## License

MIT — see `LICENSE`.
