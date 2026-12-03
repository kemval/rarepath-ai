"""
Shared fixtures: a fake Gemini client and stubbed PubMed / ClinicalTrials tools,
so the whole pipeline runs offline, fast and without spending API quota.
"""

import asyncio
import json
from types import SimpleNamespace

import aiohttp
import pytest
from yarl import URL
from google.genai import types

from models import Article, ClinicalTrial, ResearchCenter

# Each route is matched against the prompt text; the first match answers.
ROUTES = {
    "symptoms": ("Extract every symptom mentioned", json.dumps({
        "primary_symptoms": ["joint hypermobility", "stretchy skin", "easy bruising"],
        "timeline": "3 years, progressive",
        "severity": "moderate",
        "family_history": "mother had similar symptoms",
        "questions_to_ask": ["Do you have dislocations?"],
    })),
    "queries": ("targeted PubMed search queries", json.dumps({
        "queries": ["hypermobility skin hyperextensibility", "bruising connective tissue"],
    })),
    "articles": ("Analyze these medical research articles", json.dumps({"conditions": [
        {"name": "Ehlers-Danlos Syndrome", "confidence": 0.85, "pmids": ["1", "99999"],
         "matching_symptoms": ["joint hypermobility"], "diagnostic_tests": ["genetic testing"]},
        {"name": "Marfan Syndrome", "confidence": 0.4},
    ]})),
    "specialty": ("Identify the medical specialists", json.dumps({
        "primary_specialty": "Geneticist", "secondary_specialties": ["Rheumatologist"],
        "reason": "EDS is a genetic connective tissue disorder.",
    })),
    "communities": ("patient organizations or support groups", json.dumps({"organizations": [
        {"name": "The Ehlers-Danlos Society", "url": "https://www.ehlers-danlos.com/", "description": "Global support"},
        {"name": "Invented EDS Group", "url": "https://invented.example/", "description": "Does not exist"},
    ]})),
    "summary": ("Create a concise executive summary", "Patient with hypermobility and skin fragility."),
    "analysis": ("Analyze these potential rare disease diagnoses", json.dumps({"conditions": [
        {"name": "Ehlers-Danlos Syndrome", "confidence": 0.8, "rationale": "Classic triad."},
    ]})),
    "next_steps": ("actionable next steps", '{"items": ["See a geneticist"]}'),
    "questions": ("questions a patient should ask", '{"items": ["Is genetic testing needed?"]}'),
}


class FakeGemini:
    """Stands in for genai.Client: client.aio.models.generate_content(...)"""

    def __init__(self):
        self.aio = SimpleNamespace(models=self)
        self.calls = {name: 0 for name in ROUTES}
        self.configs = {}  # route -> config of the last call
        self.prompts = {}  # route -> prompt of the last call
        self.responses = {}  # route -> override for ROUTES text
        self.in_flight = 0
        self.max_in_flight = 0
        self.failures = {}

    def fail(self, route: str, error: Exception, times: int = None, only_if: str = None):
        """Raise `error` on a route: the first `times` calls (default: every call),
        optionally only for prompts containing `only_if`"""
        self.failures[route] = (error, times, only_if)

    async def generate_content(self, model, contents, config=None):
        route = next(name for name, (marker, _) in ROUTES.items() if marker in contents)
        self.calls[route] += 1
        self.configs[route] = config
        self.prompts[route] = contents

        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(0.01)  # let concurrent calls overlap
        finally:
            self.in_flight -= 1

        if route in self.failures:
            error, times, only_if = self.failures[route]
            if (only_if is None or only_if in contents) and (times is None or self.calls[route] <= times):
                raise error

        candidate = {"content": {"role": "model", "parts": [{"text": self.responses.get(route, ROUTES[route][1])}]}}
        return types.GenerateContentResponse.model_validate({"candidates": [candidate]})


PUBMED_ARTICLES = [
    Article(pmid="1", title="Hypermobile EDS review", abstract="Joint hypermobility and skin findings.",
            year="2023", url="https://pubmed.ncbi.nlm.nih.gov/1/"),
]

CENTERS = [
    ResearchCenter(name="Boston Children's Hospital", city="Boston", country="United States",
                   study_url="https://clinicaltrials.gov/study/NCT00000001"),
]

# Websites the fake link checker treats as existing
LIVE_URLS = {"https://www.ehlers-danlos.com/"}

TRIALS = [
    ClinicalTrial(nct_id="NCT00000001", title="EDS natural history", status="RECRUITING",
                  locations=["Boston, Massachusetts, United States"],
                  url="https://clinicaltrials.gov/study/NCT00000001"),
]


_real_sleep = asyncio.sleep


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    """Skip retry back-off and rate-limit waits, but still yield to the event loop"""
    async def instant(_seconds, result=None):
        return await _real_sleep(0, result)
    monkeypatch.setattr(asyncio, "sleep", instant)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail any test that would reach the real Gemini API or a non-local host"""
    from google.genai import models as genai_models

    async def real_gemini_call(*args, **kwargs):
        raise AssertionError("A test tried to call the real Gemini API")
    monkeypatch.setattr(genai_models.AsyncModels, "generate_content", real_gemini_call)

    real_request = aiohttp.ClientSession._request

    async def local_only(self, method, url, *args, **kwargs):
        if URL(str(url)).host not in ("127.0.0.1", "localhost", "::1"):
            raise AssertionError(f"A test tried to reach {url}")
        return await real_request(self, method, url, *args, **kwargs)
    monkeypatch.setattr(aiohttp.ClientSession, "_request", local_only)


@pytest.fixture
def gemini():
    return FakeGemini()


@pytest.fixture
def orchestrator(gemini, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # rarepath.log is written to the working directory
    from agents import orchestrator as orchestrator_module

    monkeypatch.setattr(orchestrator_module.genai, "Client", lambda api_key: gemini)
    orch = orchestrator_module.RarePathOrchestrator("test-key")
    async def pubmed_search(query, max_results=20):
        return list(PUBMED_ARTICLES)

    async def trials_search(condition, max_results=10, location=""):
        return list(TRIALS)

    async def find_centers(condition, location, max_centers=5):
        return list(CENTERS)

    async def link_checker(urls):
        return {url for url in urls if url in LIVE_URLS}

    monkeypatch.setattr(orch.pubmed_tool, "search", pubmed_search)
    monkeypatch.setattr(orch.trials_tool, "search", trials_search)
    monkeypatch.setattr(orch.trials_tool, "find_centers", find_centers)
    orch.community_agent.link_checker = link_checker
    return orch
