from cli import display_report
from models import Condition, Report, SearchWarnings, SymptomProfile


def test_display_report_shows_diagnoses_and_warnings(capsys):
    display_report(Report(
        executive_summary="Summary",
        symptom_profile=SymptomProfile(primary_symptoms=["joint pain"]),
        potential_diagnoses=[
            Condition(name="Ehlers-Danlos Syndrome", confidence=0.85, rationale="Classic triad."),
            Condition(name="Marfan Syndrome", confidence=0.4),
        ],
        specialist_recommendations=[], clinical_trials=[],
        next_steps=["See a geneticist"], questions_for_doctor=[],
        warnings=SearchWarnings(trials_failed=True),
    ))

    out = capsys.readouterr().out
    assert "1. Ehlers-Danlos Syndrome" in out
    assert "Confidence: 85%" in out
    assert "Why: Classic triad." in out
    assert "Confidence: 40%" in out
    assert "Clinical trials search failed" in out
