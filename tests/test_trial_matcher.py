import aiohttp
import pytest

from agents.trial_matcher import TrialMatcherAgent
from models import ClinicalTrial, Condition, SymptomProfile

SYMPTOMS = SymptomProfile(primary_symptoms=["joint hypermobility"])
CONDITIONS = [
    Condition(name="Marfan Syndrome", confidence=0.4),
    Condition(name="Ehlers-Danlos Syndrome", confidence=0.9),
    Condition(name="Loeys-Dietz Syndrome", confidence=0.3),
    Condition(name="Stickler Syndrome", confidence=0.1),
]


class FakeTrialsTool:
    def __init__(self, results=None, errors=()):
        self.results = results or {}  # (term, location) -> list of NCT ids
        self.errors = set(errors)  # terms that fail
        self.calls = []

    async def search(self, condition, max_results=10, location=""):
        self.calls.append((condition, location))
        if condition in self.errors:
            raise aiohttp.ClientConnectionError("ClinicalTrials.gov unreachable")
        return [ClinicalTrial(nct_id=nct, title=nct) for nct in self.results.get((condition, location), [])]


async def test_searches_top_three_conditions_near_patient_and_deduplicates():
    tool = FakeTrialsTool({
        ("Ehlers-Danlos Syndrome", "Boston"): ["NCT1", "NCT2"],
        ("Marfan Syndrome", "Boston"): ["NCT2", "NCT3"],
    })

    trials, near = await TrialMatcherAgent(tool).find_trials(CONDITIONS, SYMPTOMS, "Boston")

    assert [c for c, _ in tool.calls] == ["Ehlers-Danlos Syndrome", "Marfan Syndrome", "Loeys-Dietz Syndrome"]
    assert [t.nct_id for t in trials] == ["NCT1", "NCT2", "NCT3"]
    assert near is True


async def test_falls_back_to_any_location_when_none_nearby():
    tool = FakeTrialsTool({("Ehlers-Danlos Syndrome", ""): ["NCT9"]})

    trials, near = await TrialMatcherAgent(tool).find_trials(CONDITIONS, SYMPTOMS, "Madrid")

    assert [t.nct_id for t in trials] == ["NCT9"]
    assert near is False


async def test_uses_main_symptom_when_no_conditions_were_found():
    tool = FakeTrialsTool({("joint hypermobility", "Boston"): ["NCT5"]})

    trials, _ = await TrialMatcherAgent(tool).find_trials([], SYMPTOMS, "Boston")

    assert [t.nct_id for t in trials] == ["NCT5"]


async def test_one_failing_search_does_not_hide_the_others():
    tool = FakeTrialsTool({("Marfan Syndrome", "Boston"): ["NCT3"]}, errors={"Ehlers-Danlos Syndrome"})

    trials, _ = await TrialMatcherAgent(tool).find_trials(CONDITIONS, SYMPTOMS, "Boston")

    assert [t.nct_id for t in trials] == ["NCT3"]


async def test_raises_when_every_search_fails():
    tool = FakeTrialsTool(errors={c.name for c in CONDITIONS})

    with pytest.raises(aiohttp.ClientConnectionError):
        await TrialMatcherAgent(tool).find_trials(CONDITIONS, SYMPTOMS, "Boston")
