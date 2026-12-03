from cli import display_report
from models import ClinicalTrial, Condition, Report, SearchWarnings, CommunityResources, Organization, ResearchCenter, SpecialistRecommendation, SymptomProfile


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
    assert "Strong match (score 85%)" in out
    assert "Why: Classic triad." in out
    assert "Possible match (score 40%)" in out
    assert "Clinical trials search failed" in out


def test_markdown_report_keeps_citations_sources_and_disclaimer():
    report = Report(
        executive_summary="Summary",
        symptom_profile=SymptomProfile(primary_symptoms=["joint pain"], timeline="3 years"),
        potential_diagnoses=[Condition(name="Ehlers-Danlos Syndrome", confidence=0.85, pmids=["123"])],
        specialist_recommendations=[SpecialistRecommendation(
            condition="Ehlers-Danlos Syndrome", primary_specialty="Geneticist", reason="It is genetic.",
            centers=[ResearchCenter(name="Clinic", city="Boston", study_url="https://clinicaltrials.gov/study/NCT1")])],
        community_resources=[CommunityResources(condition="Ehlers-Danlos Syndrome", organizations=[
            Organization(name="EDS Society", url="https://www.ehlers-danlos.com/", description="Support")])],
        clinical_trials=[ClinicalTrial(nct_id="NCT1", title="EDS study", status="RECRUITING",
                                       url="https://clinicaltrials.gov/study/NCT1")],
        next_steps=["See a geneticist"], questions_for_doctor=["Is genetic testing needed?"],
    )

    md = report.to_markdown()

    assert "### 1. Ehlers-Danlos Syndrome (Strong match, score 85%)" in md
    assert "[PMID 123](https://pubmed.ncbi.nlm.nih.gov/123/)" in md
    assert "- **Timeline:** 3 years" in md
    assert "[EDS study](https://clinicaltrials.gov/study/NCT1)" in md
    assert "_No recruiting trials were found near you" in md
    assert "**See a Geneticist.** It is genetic." in md
    assert "- [Clinic](https://clinicaltrials.gov/study/NCT1), Boston" in md
    assert "- [EDS Society](https://www.ehlers-danlos.com/): Support" in md
    assert report.disclaimer in md


async def test_cli_asks_follow_up_questions_and_saves_markdown(monkeypatch, tmp_path, capsys):
    import sys
    import cli
    from agents.orchestrator import RarePathOrchestrator
    from config import Config

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Config, "GEMINI_API_KEY", "test-key")
    profile = SymptomProfile(primary_symptoms=["joint pain"], questions_to_ask=["Since when?", "Bruising?"])
    journeys = []

    async def analyze(self, patient_input, session_id="default"):
        return profile

    async def journey(self, patient_input, session_id="default", patient_location="United States",
                      on_progress=None, symptoms=None):
        journeys.append((patient_input, symptoms, patient_location))
        return Report(executive_summary="Summary", symptom_profile=profile, potential_diagnoses=[],
                      specialist_recommendations=[], clinical_trials=[], next_steps=[], questions_for_doctor=[])

    monkeypatch.setattr(RarePathOrchestrator, "analyze_symptoms", analyze)
    monkeypatch.setattr(RarePathOrchestrator, "run_diagnostic_journey", journey)
    answers = iter(["My joints hurt a lot", "", "Madrid", "Three years", ""])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    monkeypatch.setattr(sys, "argv", ["cli.py", "--markdown", "report.md"])

    await cli.main()

    (patient_input, symptoms, location), = journeys
    assert patient_input == "My joints hurt a lot\n\nFollow-up answers:\nQ: Since when?\nA: Three years"
    assert symptoms is None and location == "Madrid"
    assert (tmp_path / "report.md").read_text().startswith("# RarePath AI report")


def test_markdown_flags_failed_sections():
    report = Report(
        executive_summary="", symptom_profile=SymptomProfile(primary_symptoms=[]), potential_diagnoses=[],
        specialist_recommendations=[], clinical_trials=[], next_steps=[], questions_for_doctor=[],
        warnings=SearchWarnings(trials_failed=True, specialists_failed=True, communities_failed=True),
    )

    md = report.to_markdown()

    assert "_The clinical trials search failed" in md
    assert "_The specialists search failed" in md
    assert "_The patient organizations search failed" in md
