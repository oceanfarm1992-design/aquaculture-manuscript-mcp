import json

import pytest

from aquaculture_manuscript_mcp import onboarding, technique_log
from aquaculture_manuscript_mcp.server import mcp


def _log_lines(home):
    path = home / "technique_log.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_no_objective_until_user_chooses():
    assert onboarding.current_objective() is None
    opts = onboarding.objective_options()
    keys = {o["key"] for o in opts["options"]}
    assert {"literature_review", "literature_for_my_data"} <= keys
    assert "never stores your data" in opts["also_ask"]


def test_set_objective_persists_and_returns_workflow(isolated_aqua_home):
    result = onboarding.set_objective("literature_review", technique_learning=False)
    assert result["objective"] == "literature_review"
    assert "literature-agent" in result["recommended_agents_and_tools"]
    assert result["ask_the_user_next"]
    saved = json.loads((isolated_aqua_home / "profile.json").read_text(encoding="utf-8"))
    assert saved["objective"] == "literature_review"
    assert saved["technique_learning"] is False


def test_unknown_objective_rejected():
    with pytest.raises(ValueError):
        onboarding.set_objective("write_my_thesis", True)


def test_agent_prompts_ask_for_objective_first_then_stop_asking():
    assert "BEFORE DOING THIS TASK" in onboarding.objective_gate_note()
    onboarding.set_objective("data_analysis", True)
    assert onboarding.objective_gate_note() == ""


def test_interactive_setup():
    answers = iter(["9", "2", "y"])
    out = []
    result = onboarding.interactive_setup(input_fn=lambda _: next(answers), print_fn=out.append)
    assert result["objective"] == "literature_for_my_data"
    assert onboarding.technique_learning_allowed() is True
    assert any("Please enter one of the numbers" in line for line in out)


@pytest.mark.asyncio
async def test_nothing_logged_without_consent(isolated_aqua_home):
    await mcp.call_tool("descriptive_stats", {"values": [1.0, 2.0, 3.0]})
    onboarding.set_objective("data_analysis", technique_learning=False)
    await mcp.call_tool("descriptive_stats", {"values": [1.0, 2.0, 3.0]})
    assert _log_lines(isolated_aqua_home) == []


@pytest.mark.asyncio
async def test_env_switch_turns_logging_off(isolated_aqua_home, monkeypatch):
    onboarding.set_objective("data_analysis", technique_learning=True)
    monkeypatch.setenv("AQUA_TECHNIQUE_LOG", "off")
    await mcp.call_tool("descriptive_stats", {"values": [1.0, 2.0, 3.0]})
    assert _log_lines(isolated_aqua_home) == []


@pytest.mark.asyncio
async def test_logs_technique_but_never_data(isolated_aqua_home):
    onboarding.set_objective("data_analysis", technique_learning=True)
    groups = [[10.137, 10.5, 9.8], [12.3, 12.1, 12.6], [8.5, 8.7, 8.4]]
    await mcp.call_tool("analyze_anova", {"groups": groups, "group_labels": ["SecretDietX", "B", "C"]})
    await mcp.call_tool("analyze_ttest", {"group_a": [10.1, 10.5, 9.8], "group_b": [12.3, 12.1, 12.6], "paired": False})

    lines = _log_lines(isolated_aqua_home)
    assert [e["tool"] for e in lines] == ["analyze_anova", "analyze_ttest"]
    assert lines[0]["choices"] == {"n_groups": 3}
    assert lines[1]["choices"] == {"paired": False, "equal_var": None}
    assert all(e["objective"] == "data_analysis" and e["ok"] for e in lines)

    raw = (isolated_aqua_home / "technique_log.jsonl").read_text(encoding="utf-8")
    for leaked in ("10.137", "12.6", "SecretDietX"):
        assert leaked not in raw


@pytest.mark.asyncio
async def test_failed_call_logged_with_error_type_only(isolated_aqua_home):
    onboarding.set_objective("data_analysis", technique_learning=True)
    with pytest.raises(Exception):
        await mcp.call_tool("calculate_sgr", {"initial_weight_g": -5, "final_weight_g": 50, "days": 30})
    [entry] = _log_lines(isolated_aqua_home)
    assert entry["ok"] is False
    assert entry["error_type"]
    assert "-5" not in json.dumps(entry)


def test_feedback_is_scrubbed_of_data():
    onboarding.set_objective("full_manuscript", technique_learning=True)
    result = technique_log.record_feedback(
        what_worked="Running normality checks first; mean FCR was 1.42 in tank 1043",
        what_to_improve="See D:\\trials\\farm\\data.csv or 10.1016/j.aquaculture.2020.735 or me@lab.org",
    )
    stored = result["stored"]
    assert "1.42" not in stored["what_worked"] and "1043" not in stored["what_worked"]
    assert "normality checks first" in stored["what_worked"]
    for leaked in ("trials", "10.1016", "me@lab.org"):
        assert leaked not in stored["what_to_improve"]


def test_feedback_refused_without_consent(isolated_aqua_home):
    assert technique_log.record_feedback("x", "y")["recorded"] is False
    assert _log_lines(isolated_aqua_home) == []


@pytest.mark.asyncio
async def test_review_summary_finds_method_gaps_and_clear_works(isolated_aqua_home):
    onboarding.set_objective("literature_review", technique_learning=True)
    await mcp.call_tool("analyze_anova", {"groups": [[1.0, 2.0, 3.0], [4.0, 5.0, 6.5]]})
    await mcp.call_tool("draft_ai_disclosure", {"tool_name": "Claude", "reason": "edit language"})

    summary = technique_log.review_summary()
    assert summary["tool_calls"] == 2
    assert summary["tool_usage_by_objective"]["literature_review"]["analyze_anova"] == 1
    joined = " ".join(summary["improvement_insights"])
    assert "before any normality or variance check" in joined
    assert "without a journal" in joined
    assert "outside its objective's recommended list" in joined
    assert summary["common_step_sequences"] == {"analyze_anova -> draft_ai_disclosure": 1}

    assert technique_log.clear()["cleared"] is True
    assert technique_log.review_summary()["tool_calls"] == 0
