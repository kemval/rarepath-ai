import pytest
import requests

from agents.history_compiler import DEFAULT_NEXT_STEPS
from config import Config

RATE_LIMITED = Exception("429 RESOURCE_EXHAUSTED")
NO_WARNINGS = {
    'conditions_failed': False,
    'trials_failed': False,
    'specialists_failed': False,
    'communities_failed': False,
}


async def run(orchestrator):
    return await orchestrator.run_diagnostic_journey("joint pain, stretchy skin, bruising for 3 years")


async def test_full_journey_builds_report(orchestrator):
    report = await run(orchestrator)

    assert report['_warnings'] == NO_WARNINGS
    assert report['potential_diagnoses'][0]['name'] == "Ehlers-Danlos Syndrome"
    assert report['clinical_trials'][0]['nct_id'] == "NCT00000001"
    assert report['specialist_recommendations'][0]['recommendations']
    assert report['community_resources'][0]['resources']
    assert report['next_steps'] == ["See a geneticist"]
    assert report['questions_for_doctor'] == ["Is genetic testing needed?"]


async def test_rate_limited_gemini_call_is_retried(orchestrator, gemini):
    gemini.fail("symptoms", RATE_LIMITED, times=1)

    report = await run(orchestrator)

    assert gemini.calls["symptoms"] == 2
    assert report['executive_summary']


async def test_retries_stop_after_max_retries(orchestrator, gemini):
    gemini.fail("articles", RATE_LIMITED)

    await run(orchestrator)

    assert gemini.calls["articles"] == Config.MAX_RETRIES + 1


async def test_literature_failure_is_reported_not_hidden(orchestrator, gemini):
    gemini.fail("articles", RATE_LIMITED)

    report = await run(orchestrator)

    assert report['_warnings']['conditions_failed'] is True
    assert report['potential_diagnoses'] == []
    assert report['clinical_trials']  # the parallel trials search still succeeded


async def test_pubmed_outage_is_reported(orchestrator, monkeypatch):
    def outage(query, max_results=20):
        raise requests.ConnectionError("PubMed unreachable")
    monkeypatch.setattr(orchestrator.pubmed_tool, "search", outage)

    report = await run(orchestrator)

    assert report['_warnings']['conditions_failed'] is True


async def test_trials_outage_is_reported(orchestrator, monkeypatch):
    def outage(condition, max_results=10):
        raise requests.HTTPError("503 Server Error")
    monkeypatch.setattr(orchestrator.trials_tool, "search", outage)

    report = await run(orchestrator)

    assert report['_warnings']['trials_failed'] is True
    assert report['potential_diagnoses']


async def test_symptom_failure_aborts_journey(orchestrator, gemini):
    gemini.fail("symptoms", ValueError("invalid API key"))

    with pytest.raises(ValueError):
        await run(orchestrator)
    assert gemini.calls["symptoms"] == 1  # not retriable


async def test_specialists_tolerate_one_failing_condition(orchestrator, gemini):
    gemini.fail("specialists", RATE_LIMITED, only_if="Marfan")

    report = await run(orchestrator)

    assert report['_warnings']['specialists_failed'] is False
    assert [s['condition'] for s in report['specialist_recommendations']] == ["Ehlers-Danlos Syndrome"]


async def test_specialists_failing_for_every_condition_is_reported(orchestrator, gemini):
    gemini.fail("specialists", RATE_LIMITED)

    report = await run(orchestrator)

    assert report['_warnings']['specialists_failed'] is True
    assert report['specialist_recommendations'] == []


async def test_communities_failing_for_every_condition_is_reported(orchestrator, gemini):
    gemini.fail("communities", RATE_LIMITED)

    report = await run(orchestrator)

    assert report['_warnings']['communities_failed'] is True


async def test_report_section_uses_fallback_after_retries(orchestrator, gemini):
    gemini.fail("next_steps", RATE_LIMITED)

    report = await run(orchestrator)

    assert report['next_steps'] == DEFAULT_NEXT_STEPS
    assert gemini.calls["next_steps"] == Config.MAX_RETRIES + 1


def test_ncbi_api_key_reaches_pubmed(gemini, monkeypatch):
    from agents import orchestrator as orchestrator_module
    monkeypatch.setattr(orchestrator_module.genai, "Client", lambda api_key: gemini)
    monkeypatch.setattr(Config, "NCBI_API_KEY", "ncbi-test-key")

    orch = orchestrator_module.RarePathOrchestrator("test-key")

    assert orch.pubmed_tool.api_key == "ncbi-test-key"
