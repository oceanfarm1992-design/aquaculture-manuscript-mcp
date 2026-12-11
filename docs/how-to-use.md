# How to use the Aquaculture Manuscript MCP

A step-by-step guide for new users: install it, connect it to Claude, tell it your objective, then follow the workflow for that objective.

---

## Step 1: Install (once)

You need Python 3.10 or newer and Git.

```powershell
git clone https://github.com/oceanfarm1992-design/aquaculture-manuscript-mcp.git
cd aquaculture-manuscript-mcp
python -m venv .venv
.venv\Scripts\activate
pip install -e .
```

On macOS or Linux, activate with `source .venv/bin/activate`.

## Step 2: Tell it your objective (once)

Still in the same terminal, run:

```powershell
aquaculture-manuscript-mcp setup
```

It asks two questions.

**1. What is your objective?** Pick the closest one; you can change it later.

| # | Objective | Choose it when you want to… |
|---|---|---|
| 1 | Literature review only | Find, check and summarise published work on a topic |
| 2 | Literature related to my own data | Find studies that match your species, treatments and variables |
| 3 | Analyse my trial data | Calculate growth, FCR, survival and water quality, and run statistics |
| 4 | Research opportunities in farm records | Turn your farm's Excel/CSV records into research topics |
| 5 | Plan a study or proposal | Get hypotheses, a design, a sample size, resources and a proposal |
| 6 | Draft or revise sections | Write Methods, Results, Discussion or Abstract from your material |
| 7 | Full manuscript | Go end to end, from analysis to a Word manuscript |
| 8 | Pre-submission check | Check citations, overlap, BibTeX, journal limits and the AI declaration |

**2. May it keep technique learning?** Saying yes keeps a log, only on your computer, of *how* you work: which tools, in what order, and which statistical options. It never stores your data, text, search terms, file paths or citations. See step 7.

If you skip this step, Claude asks the same two questions the first time you use the server.

## Step 3: Connect it to Claude (once)

Find the full path to the command you installed:

```powershell
where.exe aquaculture-manuscript-mcp
```

It looks like `C:\...\aquaculture-manuscript-mcp\.venv\Scripts\aquaculture-manuscript-mcp.exe`.

**Claude Desktop:** open `%APPDATA%\Claude\claude_desktop_config.json` and add the server. In JSON, write each backslash twice:

```json
{
  "mcpServers": {
    "aquaculture-manuscript-writing": {
      "command": "C:\\path\\to\\aquaculture-manuscript-mcp\\.venv\\Scripts\\aquaculture-manuscript-mcp.exe"
    }
  }
}
```

**Claude Code:** put the same `mcpServers` block in a file named `.mcp.json` in your project folder.

Use the full path, not just `aquaculture-manuscript-mcp`. Claude starts the server outside your terminal, so it can't find a command that only exists inside the virtual environment.

## Step 4: Restart Claude and check

Restart Claude Desktop, or start a new Claude Code session. Then ask:

> What is my current objective in the aquaculture server?

Claude should name your objective, or ask you to choose one. If it doesn't know the server, see Troubleshooting below.

## Step 5: Work in plain language

You don't need to know tool names: describe what you want and Claude picks the tools. The examples below show what to say for each objective and what happens.

### Literature review (objectives 1 and 2)

> I want a literature review on rabbitfish (safi) farming in the UAE: culture systems, feeds, breeding and market. Peer-reviewed, all years, as an annotated bibliography in Word.

What happens:
1. Claude asks about focus, years, source quality and output format.
2. It searches CrossRef narrowly, with the species name required in the title.
3. It fetches each paper's abstract and summarises the finding **from the abstract**. Findings that rest on a machine-written summary are marked ⚠.
4. It writes a Word file with a citation, finding and relevance for each source, followed by the research gaps.

For objective 2, describe your study design: species, life stage, treatments and measured variables. Raw numbers aren't needed.

Tip: to compare with published growth values, first ask Claude to "sync the reference data". That downloads the species tables used for taxonomy and growth lookups.

### Analyse trial data (objective 3)

> Here is my tilapia trial: 3 diets × 2 feeding frequencies, 3 tanks each. Weights are in the attached CSV. Calculate SGR, FCR and survival and test the effects.

What happens:
1. Claude calculates growth, FCR and survival with the built-in calculators.
2. It checks normality and equal variances **before** ANOVA.
3. It runs the right test (one-way or two-way ANOVA, Tukey, Kruskal-Wallis or a t-test).
4. All numbers come from scipy/statsmodels, never from the model's own arithmetic.

### Farm records to research topics (objective 4)

> Here are 2 years of cage records for Sobaity (Excel). What research could this data support?

What happens:
1. Claude creates a research project folder.
2. It asks you to confirm what each column means (date, cage, temperature, feed, mortality…).
3. It checks the data quality and lists problems for you to approve fixes.
4. It computes performance and proposes research topics.

Key decisions wait for your approval at four gates (G1–G4).

### Plan a study or proposal (objective 5)

> I want to test whether a lower stocking density reduces summer mortality in safi cages. Help me design the trial and write a proposal.

What happens:
1. Claude turns the question into hypotheses.
2. It designs treatments, replication and randomisation.
3. It calculates the sample size from a pilot or published effect size, which it asks you for.
4. It plans stock, feed and budget, and exports the design document and proposal to Word.

### Drafting, full manuscript, pre-submission check (objectives 6–8)

> Draft the Results section from this ANOVA table for Elsevier *Aquaculture*.

> Check my manuscript's citations and draft the AI-use declaration for *Aquaculture*.

What happens:
1. Claude asks which journal you're targeting. Abstract length, keyword count, citation style and AI-disclosure rules differ between journals.
2. Drafts go through copy-editing and an integrity check. Any wording copied verbatim from a source is sent back for real paraphrasing.
3. Missing data is **asked for, never invented**.

## Step 6: Change your objective

Either run `aquaculture-manuscript-mcp setup` again, or tell Claude:

> Change my objective to data analysis.

## Step 7: Control technique learning

| You want to… | Say or do |
|---|---|
| See what it has learned | "Show the technique summary" |
| Give feedback on the workflow | "Record feedback: the journal question came too late" |
| Delete the log | "Clear the technique log" |
| Turn it off completely | Add `"env": {"AQUA_TECHNIQUE_LOG": "off"}` to the server's config entry |

The log is a local file in `~/.aquaculture-manuscript-mcp/`, and nothing is sent anywhere. Numbers, DOIs, links, emails and file paths are removed from feedback before it is saved.

## Step 8: Update to the latest version

Close Claude first; Windows locks the server's `.exe` while it's running. Then:

```powershell
cd aquaculture-manuscript-mcp
git pull
.venv\Scripts\pip install -e .
```

Restart Claude.

---

## What the server will not do

- **Invent data, statistics, sample sizes or citations.** It asks you for anything missing.
- **Help evade AI-detection or similarity checks.** It drafts the journal's AI-use declaration instead.
- **Do human-only work:** ethics or IACUC approval, legal review, collecting data, submitting to a journal, peer review, or running iThenticate or Turnitin.

## Troubleshooting

| Problem | Fix |
|---|---|
| Claude doesn't see the server | Use the **full path** to the `.exe` in the config, then restart Claude. |
| `pip install` fails with "file in use" | Close Claude (it is running the server), then install again. |
| Species lookup says the tables aren't cached | Ask Claude to "sync the reference data" first. |
| Literature search returns off-topic papers | Name the species or genus. Claude can require it in titles (`title_terms`) and limit results to journal articles. |
| A finding is marked ⚠ | It came from a machine-written summary. Check it in the full paper before citing. |
