import json

import pytest

from evaluation import run_evaluation
from evaluation.metrics import (
    EvaluationCase,
    evaluate_case,
    failed_case,
    load_cases,
    matches,
    summarize,
)
from models import Condition, Report, SearchWarnings, SpecialistRecommendation, SymptomProfile

CASE = EvaluationCase(
    id="eds", diagnosis="Ehlers-Danlos syndrome", aliases=["Ehlers-Danlos", "EDS"],
    specialties=["genetic"], description="Loose joints.",
)


def report(*names, warnings=SearchWarnings(), specialist="See a clinical geneticist"):
    return Report(
        executive_summary="", symptom_profile=SymptomProfile(primary_symptoms=[]),
        potential_diagnoses=[Condition(name=n, confidence=0.5 + i / 10, pmids=["1"] if i == 1 else [])
                             for i, n in enumerate(names)],
        specialist_recommendations=[SpecialistRecommendation(condition="x", recommendations=specialist)],
        clinical_trials=[], next_steps=[], questions_for_doctor=[], warnings=warnings,
    )


def test_cases_file_is_valid_and_ids_are_unique():
    cases = load_cases()

    assert len(cases) >= 10
    assert len({c.id for c in cases}) == len(cases)
    for case in cases:
        assert not any(matches(case.description, [alias]) for alias in case.aliases), (
            f"{case.id}: the description must not name the diagnosis"
        )


@pytest.mark.parametrize("name, expected", [
    ("Ehlers-Danlos Syndrome, hypermobile type", True),
    ("hEDS / EDS", True),
    ("Joint hypermobility that needs follow-up", False),  # "needs" must not match "EDS"
    ("Marfan syndrome", False),
])
def test_matching_uses_whole_words(name, expected):
    assert matches(name, CASE.aliases) is expected


def test_evaluate_case_finds_rank_confidence_and_citation():
    result = evaluate_case(CASE, report("Marfan syndrome", "Ehlers-Danlos syndrome"), seconds=12)

    assert (result.rank, result.confidence, result.cited) == (2, 0.6, True)
    assert result.specialist_match is True
    assert result.warnings == []


def test_evaluate_case_records_misses_and_failed_searches():
    result = evaluate_case(CASE, report("Marfan syndrome", warnings=SearchWarnings(trials_failed=True),
                                        specialist="See a cardiologist"), seconds=5)

    assert result.rank is None and result.confidence is None
    assert result.specialist_match is False
    assert result.warnings == ["trials_failed"]


def test_summary_counts_failed_runs_as_misses():
    results = [
        evaluate_case(CASE, report("Ehlers-Danlos syndrome"), seconds=10),
        evaluate_case(CASE, report("Marfan syndrome", "Loeys-Dietz", "EDS"), seconds=20),
        evaluate_case(CASE, report("Marfan syndrome"), seconds=30),
        failed_case(CASE, RuntimeError("quota"), seconds=1),
    ]

    summary = summarize(results)

    assert summary['cases'] == 4 and summary['completed'] == 3
    assert summary['top1_accuracy'] == 0.25
    assert summary['top3_accuracy'] == summary['top5_accuracy'] == 0.5
    assert summary['mean_seconds'] == 20
    assert summary['mean_confidence_when_correct'] == pytest.approx((0.5 + 0.7) / 2)


async def test_run_evaluation_writes_results(monkeypatch, tmp_path):
    from agents.orchestrator import RarePathOrchestrator

    async def journey(self, patient_input, session_id="default", patient_location="United States",
                      on_progress=None, symptoms=None):
        if session_id == "eval-pots":
            raise RuntimeError("quota exhausted")
        return report("Ehlers-Danlos syndrome")

    monkeypatch.setattr(RarePathOrchestrator, "run_diagnostic_journey", journey)
    monkeypatch.setattr(run_evaluation.Config, "GEMINI_API_KEY", "test-key")
    monkeypatch.chdir(tmp_path)
    output = tmp_path / "out.json"

    await run_evaluation.run(["eds", "pots"], "United States", output)

    saved = json.loads(output.read_text())
    assert [r['case_id'] for r in saved['results']] == ["eds", "pots"]
    assert saved['results'][0]['rank'] == 1
    assert saved['results'][1]['error'] == "RuntimeError: quota exhausted"
    assert saved['summary']['top1_accuracy'] == 0.5
