import aiohttp
import pytest

from agents.history_compiler import DEFAULT_NEXT_STEPS
from config import Config
from models import Article, ConditionList, OrganizationList, Report, SearchWarnings, SymptomProfile

RATE_LIMITED = Exception("429 RESOURCE_EXHAUSTED")


async def run(orchestrator) -> Report:
    return await orchestrator.run_diagnostic_journey("joint pain, stretchy skin, bruising for 3 years")


async def test_full_journey_builds_report(orchestrator):
    report = await run(orchestrator)

    assert isinstance(report, Report)
    assert report.warnings == SearchWarnings()
    assert report.symptom_profile.primary_symptoms[0] == "joint hypermobility"
    top = report.potential_diagnoses[0]
    assert (top.name, top.confidence, top.rationale) == ("Ehlers-Danlos Syndrome", 0.8, "Classic triad.")
    assert report.clinical_trials[0].nct_id == "NCT00000001"
    specialist = report.specialist_recommendations[0]
    assert (specialist.primary_specialty, specialist.secondary_specialties) == ("Geneticist", ["Rheumatologist"])
    assert specialist.centers[0].name == "Boston Children's Hospital"
    assert specialist.centers_search_url.startswith("https://clinicaltrials.gov/search?cond=Ehlers-Danlos")
    assert report.next_steps == ["See a geneticist"]
    assert report.questions_for_doctor == ["Is genetic testing needed?"]
    assert report.trials_near_location is True


async def test_conditions_cite_only_articles_retrieved_from_pubmed(orchestrator):
    report = await run(orchestrator)

    # "99999" was invented by the model; "1" was restored after the report analysis dropped it
    assert report.potential_diagnoses[0].pmids == ["1"]
    assert report.potential_diagnoses[0].pubmed_urls == ["https://pubmed.ncbi.nlm.nih.gov/1/"]


async def test_literature_analysis_gets_each_article_once_with_full_abstract(orchestrator, gemini, monkeypatch):
    long_abstract = "BACKGROUND: " + "hypermobility " * 100 + "CONCLUSIONS: end"
    article = Article(pmid="7", title="EDS cohort", abstract=long_abstract)
    async def search(query, max_results=20):
        return [article]
    monkeypatch.setattr(orchestrator.pubmed_tool, "search", search)

    await run(orchestrator)

    prompt = gemini.prompts["articles"]
    assert prompt.count("PMID 7 ") == 1  # same article from every query, sent once
    assert "CONCLUSIONS: end" in prompt


async def test_organizations_with_unreachable_websites_are_dropped(orchestrator):
    report = await run(orchestrator)

    assert [o.name for o in report.community_resources[0].organizations] == ["The Ehlers-Danlos Society"]


async def test_specialty_advice_survives_a_failed_centers_search(orchestrator, monkeypatch):
    async def down(condition, location, max_centers=5):
        raise aiohttp.ClientConnectionError("ClinicalTrials.gov unreachable")
    monkeypatch.setattr(orchestrator.trials_tool, "find_centers", down)

    report = await run(orchestrator)

    assert report.warnings.specialists_failed is False
    assert report.specialist_recommendations[0].primary_specialty == "Geneticist"
    assert report.specialist_recommendations[0].centers == []


async def test_no_call_needs_google_search(orchestrator, gemini):
    await run(orchestrator)

    assert not any(config.get("tools") for config in gemini.configs.values())


async def test_gemini_calls_use_schema_and_system_instruction(orchestrator, gemini):
    await run(orchestrator)

    assert gemini.configs["symptoms"]["response_schema"] is SymptomProfile
    assert gemini.configs["articles"]["response_schema"] is ConditionList
    assert gemini.configs["communities"]["response_schema"] is OrganizationList
    assert all(config["system_instruction"] == Config.SYSTEM_PROMPT for config in gemini.configs.values())


async def test_response_violating_schema_is_reported_not_retried(orchestrator, gemini):
    gemini.responses["articles"] = '{"conditions": [{"name": "EDS", "confidence": 7}]}'

    report = await run(orchestrator)

    assert report.warnings.conditions_failed is True
    assert gemini.calls["articles"] == 1


async def test_rate_limited_gemini_call_is_retried(orchestrator, gemini):
    gemini.fail("symptoms", RATE_LIMITED, times=1)

    report = await run(orchestrator)

    assert gemini.calls["symptoms"] == 2
    assert report.executive_summary


async def test_retries_stop_after_max_retries(orchestrator, gemini):
    gemini.fail("articles", RATE_LIMITED)

    await run(orchestrator)

    assert gemini.calls["articles"] == Config.MAX_RETRIES + 1


async def test_literature_failure_is_reported_not_hidden(orchestrator, gemini):
    gemini.fail("articles", RATE_LIMITED)

    report = await run(orchestrator)

    assert report.warnings.conditions_failed is True
    assert report.potential_diagnoses == []
    assert report.clinical_trials  # the parallel trials search still succeeded


async def test_pubmed_outage_is_reported(orchestrator, monkeypatch):
    async def outage(query, max_results=20):
        raise aiohttp.ClientConnectionError("PubMed unreachable")
    monkeypatch.setattr(orchestrator.pubmed_tool, "search", outage)

    report = await run(orchestrator)

    assert report.warnings.conditions_failed is True


async def test_trials_outage_is_reported(orchestrator, monkeypatch):
    async def outage(condition, max_results=10, location=""):
        raise aiohttp.ClientConnectionError("ClinicalTrials.gov unreachable")
    monkeypatch.setattr(orchestrator.trials_tool, "search", outage)

    report = await run(orchestrator)

    assert report.warnings.trials_failed is True
    assert report.potential_diagnoses


async def test_symptom_failure_aborts_journey(orchestrator, gemini):
    gemini.fail("symptoms", ValueError("invalid API key"))

    with pytest.raises(ValueError):
        await run(orchestrator)
    assert gemini.calls["symptoms"] == 1  # not retriable


async def test_specialists_tolerate_one_failing_condition(orchestrator, gemini):
    gemini.fail("specialty", RATE_LIMITED, only_if="Marfan")

    report = await run(orchestrator)

    assert report.warnings.specialists_failed is False
    assert [s.condition for s in report.specialist_recommendations] == ["Ehlers-Danlos Syndrome"]


async def test_specialists_failing_for_every_condition_is_reported(orchestrator, gemini):
    gemini.fail("specialty", RATE_LIMITED)

    report = await run(orchestrator)

    assert report.warnings.specialists_failed is True
    assert report.specialist_recommendations == []


async def test_communities_failing_for_every_condition_is_reported(orchestrator, gemini):
    gemini.fail("communities", RATE_LIMITED)

    report = await run(orchestrator)

    assert report.warnings.communities_failed is True


async def test_report_section_uses_fallback_after_retries(orchestrator, gemini):
    gemini.fail("next_steps", RATE_LIMITED)

    report = await run(orchestrator)

    assert report.next_steps == DEFAULT_NEXT_STEPS
    assert gemini.calls["next_steps"] == Config.MAX_RETRIES + 1


def test_ncbi_api_key_reaches_pubmed(gemini, monkeypatch):
    from agents import orchestrator as orchestrator_module
    monkeypatch.setattr(orchestrator_module.genai, "Client", lambda api_key: gemini)
    monkeypatch.setattr(Config, "NCBI_API_KEY", "ncbi-test-key")

    orch = orchestrator_module.RarePathOrchestrator("test-key")

    assert orch.pubmed_tool.api_key == "ncbi-test-key"


async def test_independent_gemini_calls_run_concurrently_within_the_cap(orchestrator, gemini, monkeypatch):
    monkeypatch.setattr(Config, "MAX_CONCURRENT_GEMINI_CALLS", 3)

    await run(orchestrator)

    assert gemini.max_in_flight == 3  # specialists, communities and report sections overlap


async def test_progress_is_reported_step_by_step(orchestrator):
    messages = []

    await orchestrator.run_diagnostic_journey("joint pain and bruising", on_progress=messages.append)

    assert messages[0] == "📋 Analyzing your symptoms..."
    assert "✓ Found 2 potential conditions" in messages
    assert messages[-1].startswith("✓ Report ready")


async def test_precomputed_symptoms_are_not_analyzed_again(orchestrator, gemini):
    symptoms = await orchestrator.analyze_symptoms("joint pain and bruising")
    assert symptoms.questions_to_ask == ["Do you have dislocations?"]

    report = await orchestrator.run_diagnostic_journey("joint pain and bruising", symptoms=symptoms)

    assert gemini.calls["symptoms"] == 1
    assert report.symptom_profile == symptoms


async def test_each_organization_is_listed_once(orchestrator):
    report = await run(orchestrator)  # both conditions get the same organizations from the fake

    assert [c.condition for c in report.community_resources] == ["Ehlers-Danlos Syndrome"]


async def test_broader_searches_run_when_pubmed_finds_too_little(orchestrator, monkeypatch):
    queries = []
    async def search(query, max_results=20):
        queries.append(query)
        if query.count(" ") > 2:  # long generated queries find nothing
            return []
        return [Article(pmid=str(len(queries)), title=query, abstract="")]
    monkeypatch.setattr(orchestrator.pubmed_tool, "search", search)

    report = await run(orchestrator)

    # 2 generated queries, then pairs of the 3 main symptoms
    assert queries[2:] == ["joint hypermobility stretchy skin", "joint hypermobility easy bruising",
                           "stretchy skin easy bruising"]
    assert report.potential_diagnoses


async def test_no_broader_search_when_enough_articles(orchestrator, monkeypatch):
    queries = []
    async def search(query, max_results=20):
        queries.append(query)
        return [Article(pmid=f"{query}-{i}", title=query, abstract="") for i in range(5)]
    monkeypatch.setattr(orchestrator.pubmed_tool, "search", search)

    await run(orchestrator)

    assert len(queries) == 2
