"""Learn from HOW people use this server, never from WHAT they put into it.

When a user has said yes to technique learning (see onboarding), each tool
call appends one line to a local JSONL file recording:

- the tool name and whether it succeeded (and the error type if not),
- the user's objective key,
- a random per-process session id, so the order of steps can be studied,
- a small whitelist of method choices (e.g. paired / Welch t-test, the
  confidence level, the journal profile key, how many groups were compared).

It never records measurements, manuscript text, sources, file paths,
search queries, DOIs, factor names or author names: arguments are dropped
unless they are on the whitelist below, and whitelisted values are reduced
to booleans, enum keys or small numbers.

review_summary() turns the log into something a maintainer can act on:
which tools each objective really uses, common step sequences, error
rates, and method gaps (e.g. ANOVA run without an assumption check first).
Nothing is sent anywhere; a user can choose to share the summary.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections import Counter, defaultdict
from datetime import date

from aquaculture_manuscript_mcp import agents, journals, onboarding

SESSION_ID = uuid.uuid4().hex[:8]

_PARAMETRIC = {"analyze_anova", "analyze_ttest", "analyze_two_way_anova", "analyze_posthoc_tukey"}
_ASSUMPTION_CHECKS = {"check_normality", "check_variance_homogeneity"}
_MAX_NOTE_CHARS = 2000


def log_path():
    return onboarding.home_dir() / "technique_log.jsonl"


def enabled() -> bool:
    if os.environ.get("AQUA_TECHNIQUE_LOG", "").strip().lower() in ("off", "0", "false", "no"):
        return False
    return onboarding.technique_learning_allowed()


def _method_choices(tool_name: str, kwargs: dict) -> dict:
    """Keep only method choices; drop everything that could be user data."""
    choices: dict = {}
    for key in ("paired", "equal_var"):
        if key in kwargs and (kwargs[key] is None or isinstance(kwargs[key], bool)):
            choices[key] = kwargs[key]
    if isinstance(kwargs.get("confidence"), (int, float)):
        choices["confidence"] = round(float(kwargs["confidence"]), 3)
    if isinstance(kwargs.get("max_revisions"), int):
        choices["max_revisions"] = kwargs["max_revisions"]
    if "journal" in kwargs:
        j = kwargs["journal"]
        choices["journal"] = j if j in journals.JOURNALS else ("none" if not j else "other")
    if "agent_name" in kwargs:
        a = kwargs["agent_name"]
        choices["agent"] = a if a in agents.AGENTS else "unknown"
    if isinstance(kwargs.get("groups"), list):
        choices["n_groups"] = len(kwargs["groups"])
    if tool_name == "analyze_two_way_anova" and isinstance(kwargs.get("factor1"), list):
        choices["levels"] = [len(set(kwargs.get("factor1") or [])), len(set(kwargs.get("factor2") or []))]
    if "source_texts" in kwargs:
        choices["had_sources"] = bool(kwargs["source_texts"])
    if tool_name == "search_citations":
        choices["title_filter"] = bool(kwargs.get("title_terms"))
        choices["year_filter"] = kwargs.get("from_year") is not None or kwargs.get("until_year") is not None
        wt = kwargs.get("work_type")
        choices["work_type"] = wt if wt in (None, "journal-article", "book-chapter", "book", "proceedings-article", "dissertation", "posted-content") else "other"
    if tool_name == "export_annotated_bibliography_docx":
        entries = kwargs.get("entries") or []
        choices["n_entries"] = len(entries)
        choices["n_auto_summary"] = sum(1 for e in entries if isinstance(e, dict) and e.get("auto_summary"))
        choices["had_gaps"] = bool(kwargs.get("gaps"))
    if tool_name == "export_manuscript_docx":
        choices["n_sections"] = len(kwargs.get("sections") or [])
        choices["had_tables"] = bool(kwargs.get("tables"))
        choices["had_ai_disclosure"] = bool(kwargs.get("ai_disclosure"))
    return choices


def _append(entry: dict) -> None:
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def record_tool_use(tool_name: str, kwargs: dict, ok: bool, error: BaseException | None = None) -> None:
    """Never raises: logging must not break the tool it observes."""
    try:
        if not enabled():
            return
        entry = {
            "kind": "tool",
            "day": date.today().isoformat(),
            "session": SESSION_ID,
            "objective": onboarding.current_objective(),
            "tool": tool_name,
            "ok": ok,
            "choices": _method_choices(tool_name, kwargs),
        }
        if error is not None:
            entry["error_type"] = type(error).__name__
        _append(entry)
    except Exception:
        pass


_SCRUB_PATTERNS = [
    (re.compile(r"\b10\.\d{4,9}/\S+", re.I), "[doi]"),
    (re.compile(r"https?://\S+|www\.\S+", re.I), "[url]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[email]"),
    (re.compile(r"(?:[A-Za-z]:\\|\\\\|/)(?:[^\s/\\]+[/\\])+[^\s/\\]*"), "[path]"),
    (re.compile(r"\d+[.,]\d+"), "[number]"),
    (re.compile(r"\b\d{3,}\b"), "[number]"),
]


def scrub(text: str) -> str:
    """Strip things that are data rather than technique from a feedback note:
    decimal values, long numbers, DOIs, URLs, emails and file paths."""
    for pattern, repl in _SCRUB_PATTERNS:
        text = pattern.sub(repl, text)
    text = " ".join(text.split())
    return text[:_MAX_NOTE_CHARS]


def record_feedback(what_worked: str = "", what_to_improve: str = "") -> dict:
    if not enabled():
        return {
            "recorded": False,
            "reason": (
                "Technique learning is off (the user said no, has not chosen "
                "yet, or AQUA_TECHNIQUE_LOG=off). Nothing was stored."
            ),
        }
    entry = {
        "kind": "feedback",
        "day": date.today().isoformat(),
        "session": SESSION_ID,
        "objective": onboarding.current_objective(),
        "what_worked": scrub(what_worked),
        "what_to_improve": scrub(what_to_improve),
    }
    _append(entry)
    return {"recorded": True, "stored": entry}


def _read() -> list[dict]:
    try:
        lines = log_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def review_summary() -> dict:
    entries = _read()
    tool_entries = [e for e in entries if e.get("kind") == "tool"]
    feedback = [e for e in entries if e.get("kind") == "feedback"]

    sessions: dict[str, list[dict]] = defaultdict(list)
    for e in tool_entries:
        sessions[e.get("session", "?")].append(e)

    tool_counts = Counter(e["tool"] for e in tool_entries)
    errors = Counter(e["tool"] for e in tool_entries if not e.get("ok"))
    by_objective: dict[str, Counter] = defaultdict(Counter)
    for e in tool_entries:
        by_objective[e.get("objective") or "unset"][e["tool"]] += 1

    transitions: Counter = Counter()
    for steps in sessions.values():
        names = [s["tool"] for s in steps]
        transitions.update(f"{a} -> {b}" for a, b in zip(names, names[1:]) if a != b)

    choice_counts: dict[str, Counter] = defaultdict(Counter)
    for e in tool_entries:
        for key, value in (e.get("choices") or {}).items():
            choice_counts[f"{e['tool']}.{key}"][json.dumps(value)] += 1

    return {
        "log_file": str(log_path()),
        "enabled": enabled(),
        "tool_calls": len(tool_entries),
        "sessions": len(sessions),
        "objectives": dict(Counter(e.get("objective") or "unset" for e in tool_entries)),
        "tool_usage": dict(tool_counts.most_common()),
        "tool_usage_by_objective": {k: dict(v.most_common()) for k, v in by_objective.items()},
        "common_step_sequences": dict(transitions.most_common(10)),
        "method_choices": {k: dict(v) for k, v in choice_counts.items()},
        "error_rates": {
            t: f"{errors[t]}/{tool_counts[t]}" for t in sorted(errors)
        },
        "feedback": [
            {k: e[k] for k in ("day", "objective", "what_worked", "what_to_improve")}
            for e in feedback
        ],
        "improvement_insights": _insights(sessions, tool_entries, errors, tool_counts),
    }


def _insights(sessions, tool_entries, errors, tool_counts) -> list[str]:
    notes: list[str] = []

    parametric_sessions = 0
    unchecked = 0
    exported = 0
    exported_unchecked = 0
    for steps in sessions.values():
        seen: set[str] = set()
        flagged_param = flagged_export = False
        for s in steps:
            t = s["tool"]
            if t in _PARAMETRIC and not flagged_param:
                flagged_param = True
                parametric_sessions += 1
                if not (seen & _ASSUMPTION_CHECKS):
                    unchecked += 1
            if t == "export_manuscript_docx" and not flagged_export:
                flagged_export = True
                exported += 1
                if "check_citation_integrity" not in seen:
                    exported_unchecked += 1
            seen.add(t)
    if unchecked:
        notes.append(
            f"{unchecked} of {parametric_sessions} sessions ran a parametric test "
            "(t-test/ANOVA/Tukey) before any normality or variance check. "
            "Consider prompting for assumption checks first."
        )
    if exported_unchecked:
        notes.append(
            f"{exported_unchecked} of {exported} sessions exported a .docx without "
            "running check_citation_integrity first."
        )

    searched = summarised = 0
    for steps in sessions.values():
        names = {s["tool"] for s in steps}
        if "search_citations" in names or "search_reference_publications" in names:
            searched += 1
            if "fetch_abstract" in names:
                summarised += 1
    if searched > summarised:
        notes.append(
            f"{searched - summarised} of {searched} sessions searched for literature without "
            "fetching any abstract; findings may have been summarised from titles."
        )
    unfiltered = sum(
        1 for e in tool_entries
        if e["tool"] == "search_citations" and (e.get("choices") or {}).get("title_filter") is False
    )
    filtered = sum(
        1 for e in tool_entries
        if e["tool"] == "search_citations" and (e.get("choices") or {}).get("title_filter") is True
    )
    if unfiltered >= 10 and unfiltered > 3 * filtered:
        notes.append(
            f"{unfiltered} CrossRef searches ran without title_terms; many calls per session "
            "suggests noisy results. Prompt for a title filter earlier."
        )

    no_journal = sum(
        1 for e in tool_entries
        if e["tool"] == "draft_ai_disclosure" and (e.get("choices") or {}).get("journal") == "none"
    )
    if no_journal:
        notes.append(
            f"draft_ai_disclosure was called {no_journal} time(s) without a journal; "
            "the journal question may need to come earlier."
        )
    unknown_journal = sum(1 for e in tool_entries if (e.get("choices") or {}).get("journal") == "other")
    if unknown_journal:
        notes.append(
            f"{unknown_journal} call(s) named a journal with no profile; consider "
            "adding profiles for the journals people actually target."
        )

    off_route: Counter = Counter()
    for e in tool_entries:
        obj = e.get("objective")
        if obj in onboarding.OBJECTIVES and e["tool"] not in onboarding.OBJECTIVES[obj]["recommended"]:
            off_route[f"{obj}: {e['tool']}"] += 1
    for item, n in off_route.most_common(5):
        notes.append(
            f"Tool used outside its objective's recommended list ({item}, {n}x); "
            "the recommended list for that objective may need it."
        )

    for tool, n in errors.most_common(5):
        notes.append(f"{tool} failed {n} of {tool_counts[tool]} calls; check its input guidance.")

    if not notes and tool_entries:
        notes.append("No method gaps detected in the logged sessions.")
    return notes


def clear() -> dict:
    path = log_path()
    existed = path.exists()
    if existed:
        path.unlink()
    return {"cleared": existed, "log_file": str(path)}
