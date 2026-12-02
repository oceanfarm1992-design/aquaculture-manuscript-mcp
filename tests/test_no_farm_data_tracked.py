"""Guard: farm data must never be committed.

Fails if git tracks any data-type file (spreadsheets, CSV, JSON, databases)
or results-bearing document (Word, PowerPoint, PDF, images) that is not on
the allowlist of SYNTHETIC example files. Runs in CI, so a pull request that
adds real farm data fails before it can be merged. To add a new synthetic
example file, add it here AND to the exceptions in .gitignore.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

GUARDED_SUFFIXES = {
    ".csv", ".tsv", ".xlsx", ".xlsm", ".xls", ".json", ".parquet", ".db", ".sqlite",
    ".docx", ".pptx", ".pdf", ".png", ".jpg", ".jpeg",
}

SYNTHETIC_ALLOWLIST = {
    "examples/tilapia_protein_feeding_frequency/synthetic_tank_data.csv",
    "examples/tilapia_protein_feeding_frequency/results.json",
    "examples/tilapia_protein_feeding_frequency/verified_references.json",
    "examples/tilapia_protein_feeding_frequency/example_manuscript_tilapia.docx",
    "examples/cage_farm_workflow/synthetic_cage_farm_records.xlsx",
    "examples/cage_farm_workflow/column_roles.json",
    "examples/cage_farm_workflow/phases2_3_summary.json",
    "examples/cage_farm_workflow/outputs/research_design_document.docx",
    "examples/cage_farm_workflow/outputs/research_proposal.docx",
    "examples/cage_farm_workflow/outputs/statistical_analysis_plan.xlsx",
    "examples/cage_farm_workflow/outputs/summary_slides.pptx",
    "examples/cage_farm_workflow/outputs/figures/fig1_temperature.png",
    "examples/cage_farm_workflow/outputs/figures/fig2_mortality.png",
    "examples/cage_farm_workflow/outputs/figures/fig3_sgr_temperature.png",
    "examples/cage_farm_workflow/outputs/figures/fig4_survival.png",
}


def _tracked_files() -> list[str]:
    if not shutil.which("git") or not (REPO / ".git").exists():
        pytest.skip("not a git checkout")
    out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True)
    return [f for f in out.stdout.decode("utf-8").split("\0") if f]


def test_no_unlisted_data_or_results_files_are_tracked():
    offenders = [
        f for f in _tracked_files()
        if Path(f).suffix.lower() in GUARDED_SUFFIXES and f not in SYNTHETIC_ALLOWLIST
    ]
    assert not offenders, (
        "Data or results files are tracked by git. Farm data must never be committed. "
        f"Remove them (git rm --cached <file>) or, only if they are synthetic examples, "
        f"add them to the allowlist: {offenders}"
    )


def test_gitignore_blocks_a_new_farm_file():
    """A real farm spreadsheet dropped anywhere in the repo is ignored."""
    if not shutil.which("git") or not (REPO / ".git").exists():
        pytest.skip("not a git checkout")
    for candidate in ("farm_records_2025.xlsx", "data/cage_log.csv", "projects/heat/data/raw/records.xlsx",
                      "examples/cage_farm_workflow/real_records.xlsx", "report.docx"):
        result = subprocess.run(["git", "check-ignore", "-q", candidate], cwd=REPO)
        assert result.returncode == 0, f"{candidate} would not be ignored by git"
