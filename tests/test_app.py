"""
Runs the real Streamlit script with streamlit.testing; only the diagnostic
journey itself is replaced, so no network or API key is used.
"""

from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from agents.orchestrator import RarePathOrchestrator
from config import Config
from models import Condition, Report, Source, SpecialistRecommendation, SymptomProfile

APP = Path(__file__).resolve().parent.parent / "app_streamlit.py"
SYMPTOMS = "Chronic joint pain, hypermobility and very stretchy skin for three years."


class Journeys(list):
    """(orchestrator, session_id) of each journey started; set should_fail to make them raise"""
    should_fail = False


@pytest.fixture
def journeys(monkeypatch, tmp_path):
    """Record (orchestrator, session_id) for every journey the app starts"""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Config, "GEMINI_API_KEY", "test-key")
    st.cache_resource.clear()  # fresh usage limiter per test

    calls = Journeys()

    async def fake_journey(self, patient_input, session_id="default", patient_location="United States",
                           on_progress=None):
        calls.append((self, session_id))
        if calls.should_fail:
            raise RuntimeError("Gemini is unavailable")
        on_progress("🔍 Searching medical literature...")
        return Report(
            executive_summary=f"Report for {session_id}",
            symptom_profile=SymptomProfile(primary_symptoms=["joint pain"]),
            potential_diagnoses=[Condition(name="Ehlers-Danlos Syndrome", confidence=0.8, pmids=["123"])],
            specialist_recommendations=[SpecialistRecommendation(
                condition="Ehlers-Danlos Syndrome", recommendations="Genetics clinic",
                sources=[Source(title="Clinic page", url="https://example.org/clinic")],
            )],
            clinical_trials=[],
            next_steps=["See a geneticist"], questions_for_doctor=[],
        )

    monkeypatch.setattr(RarePathOrchestrator, "run_diagnostic_journey", fake_journey)
    yield calls
    st.cache_resource.clear()


def start_analysis(app: AppTest) -> AppTest:
    app.run()
    app.text_area[0].input(SYMPTOMS)
    app.button[0].click()
    return app.run()


def new_session() -> AppTest:
    return AppTest.from_file(str(APP), default_timeout=30)


def test_each_session_gets_its_own_orchestrator_and_session_id(journeys):
    first = start_analysis(new_session())
    second = start_analysis(new_session())

    assert not first.exception and not second.exception
    (orch_a, id_a), (orch_b, id_b) = journeys
    assert orch_a is not orch_b
    assert id_a != id_b and "default" not in (id_a, id_b)
    assert first.session_state.results.executive_summary == f"Report for {id_a}"
    assert any(f"Report for {id_a}" in i.value for i in first.info)  # report rendered
    shown = "\n".join(m.value for m in first.markdown)
    assert "[PMID 123](https://pubmed.ncbi.nlm.nih.gov/123/)" in shown
    assert "[Clinic page](https://example.org/clinic)" in shown


def test_usage_limit_blocks_new_journeys(journeys, monkeypatch):
    monkeypatch.setattr(Config, "JOURNEYS_PER_INSTANCE_PER_HOUR", 1)

    start_analysis(new_session())
    blocked = start_analysis(new_session())

    assert len(journeys) == 1
    assert any("Usage limit reached" in e.value for e in blocked.error)
    assert blocked.session_state.results is None


def test_failed_analysis_shows_error_and_start_over_does_not_rerun_it(journeys):
    journeys.should_fail = True
    app = start_analysis(new_session())

    assert any("Gemini is unavailable" in e.value for e in app.error)
    assert len(journeys) == 1

    app.button[0].click().run()  # "Start over"

    assert len(journeys) == 1  # no second, quota-consuming analysis
    assert app.text_area[0].label == "Enter your symptoms here:"
