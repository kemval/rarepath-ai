"""
Runs the real Streamlit script with streamlit.testing; only the orchestrator's
Gemini-backed steps are replaced, so no network or API key is used.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from agents.orchestrator import RarePathOrchestrator
from config import Config
from models import Condition, Report, ResearchCenter, SpecialistRecommendation, SymptomProfile

APP = Path(__file__).resolve().parent.parent / "app_streamlit.py"
SYMPTOMS = "Chronic joint pain, hypermobility and very stretchy skin for three years."
QUESTIONS = ["Do your joints dislocate?", "Does anyone in your family have similar symptoms?"]


class Journeys(list):
    """
    One entry per journey the app runs: orchestrator, session_id, patient_input
    and the precomputed symptoms passed in (None if they must be analyzed again).
    """
    should_fail = False
    questions = QUESTIONS


@pytest.fixture
def journeys(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Config, "GEMINI_API_KEY", "test-key")
    st.cache_resource.clear()  # fresh usage limiter per test

    calls = Journeys()

    async def fake_analyze(self, patient_input, session_id="default"):
        return SymptomProfile(primary_symptoms=["joint pain", "stretchy skin"], questions_to_ask=calls.questions)

    async def fake_journey(self, patient_input, session_id="default", patient_location="United States",
                           on_progress=None, symptoms=None):
        calls.append(SimpleNamespace(
            orchestrator=self, session_id=session_id, patient_input=patient_input, symptoms=symptoms))
        if calls.should_fail:
            raise RuntimeError("503 UNAVAILABLE. The model is overloaded.")
        on_progress("🔍 Searching medical literature...")
        return Report(
            executive_summary=f"Report for {session_id}",
            symptom_profile=symptoms or SymptomProfile(primary_symptoms=["joint pain"]),
            potential_diagnoses=[Condition(name="Ehlers-Danlos Syndrome", confidence=0.8, pmids=["123"])],
            specialist_recommendations=[SpecialistRecommendation(
                condition="Ehlers-Danlos Syndrome", primary_specialty="Geneticist",
                centers=[ResearchCenter(name="Hospital La Paz", city="Madrid",
                                        study_url="https://clinicaltrials.gov/study/NCT01")],
            )],
            clinical_trials=[],
            next_steps=["See a geneticist"], questions_for_doctor=[],
        )

    monkeypatch.setattr(RarePathOrchestrator, "analyze_symptoms", fake_analyze)
    monkeypatch.setattr(RarePathOrchestrator, "run_diagnostic_journey", fake_journey)
    yield calls
    st.cache_resource.clear()


def new_session() -> AppTest:
    return AppTest.from_file(str(APP), default_timeout=30)


def click(app: AppTest, label: str) -> AppTest:
    next(b for b in app.button if b.label == label).click()
    return app.run()


def describe_symptoms(app: AppTest) -> AppTest:
    app.run()
    app.text_area[0].input(SYMPTOMS)
    return click(app, "Analyze my symptoms")


def question_fields(app: AppTest):
    return [field for field in app.text_input if field.label != "Your location"]


def submit_follow_up(app: AppTest, answers=(), skip=False) -> AppTest:
    for field, answer in zip(question_fields(app), answers):
        field.input(answer)
    label = "Skip questions" if skip else "Continue analysis"
    next(b for b in app.button if b.label == label).click()
    return app.run()


def start_analysis(app: AppTest) -> AppTest:
    return submit_follow_up(describe_symptoms(app), skip=True)


def test_each_session_gets_its_own_orchestrator_and_session_id(journeys):
    first = start_analysis(new_session())
    second = start_analysis(new_session())

    assert not first.exception and not second.exception
    a, b = journeys
    assert a.orchestrator is not b.orchestrator
    assert a.session_id != b.session_id and "default" not in (a.session_id, b.session_id)
    assert first.session_state.results.executive_summary == f"Report for {a.session_id}"
    shown = "\n".join(m.value for m in first.markdown)
    assert f"Report for {a.session_id}" in shown  # report rendered
    assert "[PMID 123](https://pubmed.ncbi.nlm.nih.gov/123/)" in shown
    assert "[Hospital La Paz](https://clinicaltrials.gov/study/NCT01)" in shown
    assert "See a Geneticist" in shown


def test_follow_up_questions_are_asked_before_the_search(journeys):
    app = describe_symptoms(new_session())

    assert [field.label for field in question_fields(app)] == QUESTIONS
    assert journeys == []  # nothing searched yet


def test_answers_are_added_to_the_description_and_analyzed_again(journeys):
    app = submit_follow_up(describe_symptoms(new_session()), answers=["Yes, shoulders and knees", ""])

    journey, = journeys
    assert journey.patient_input == (
        f"{SYMPTOMS}\n\nFollow-up answers:\nQ: Do your joints dislocate?\nA: Yes, shoulders and knees"
    )
    assert journey.symptoms is None
    assert app.session_state.results is not None


def test_skipping_questions_reuses_the_first_analysis(journeys):
    start_analysis(new_session())

    journey, = journeys
    assert journey.patient_input == SYMPTOMS
    assert journey.symptoms.primary_symptoms == ["joint pain", "stretchy skin"]


def test_no_questions_goes_straight_to_the_report(journeys):
    journeys.questions = []

    app = describe_symptoms(new_session())

    assert len(journeys) == 1
    assert app.session_state.results is not None


def test_report_can_be_downloaded_as_markdown(journeys):
    app = start_analysis(new_session())

    download = app.get("download_button")[0]
    assert download.proto.label == "Download report"


def test_usage_limit_blocks_new_journeys(journeys, monkeypatch):
    monkeypatch.setattr(Config, "JOURNEYS_PER_INSTANCE_PER_HOUR", 1)

    start_analysis(new_session())
    blocked = describe_symptoms(new_session())

    assert len(journeys) == 1
    assert any("Usage limit reached" in e.value for e in blocked.error)
    assert blocked.session_state.stage == "describe"


def test_failed_analysis_shows_error_and_start_over_does_not_rerun_it(journeys):
    journeys.should_fail = True
    app = start_analysis(new_session())

    assert any("very busy" in e.value for e in app.error)  # plain-language message
    assert "503 UNAVAILABLE" in app.code[0].value  # technical details kept
    assert len(journeys) == 1

    click(app, "Start over")

    assert len(journeys) == 1  # no second, quota-consuming analysis
    assert app.text_area[0].value == SYMPTOMS  # description kept for another try


def test_example_fills_the_description(journeys):
    app = new_session()
    app.run()

    app.button_group[0].set_value("Racing heart when standing").run()

    assert "heart races" in app.text_area[0].value
    assert app.button_group[0].value is None  # ready to pick another example


def test_location_is_used_for_the_search(journeys):
    app = new_session()
    app.run()
    app.text_input[0].input("Madrid, Spain")
    app = submit_follow_up(describe_symptoms(app), skip=True)

    shown = "\n".join(m.value for m in app.markdown)
    assert "Centers in Spain" in shown


def test_conditions_show_a_match_label_not_a_bare_percentage(journeys):
    app = start_analysis(new_session())

    shown = "\n".join(m.value for m in app.markdown)
    assert "80%" not in shown
    assert ":green-badge[Strong match]" in shown
