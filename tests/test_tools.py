"""
The tools are tested against a local aiohttp server standing in for PubMed and
ClinicalTrials.gov, so the real HTTP code (params, status errors) runs.
"""

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer, unused_port

from config import Config
from models import Article
from tools.clinical_trials_tool import ClinicalTrialsTool
from tools.pubmed_tool import PubMedTool

PUBMED_XML = """<?xml version="1.0"?>
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <PMID>12345</PMID>
      <Article>
        <ArticleTitle>Vascular <i>COL3A1</i> variants</ArticleTitle>
        <Abstract><AbstractText>Patients with <sup>2</sup> findings.</AbstractText></Abstract>
        <AuthorList><Author><LastName>Doe</LastName><ForeName>Jane</ForeName></Author></AuthorList>
        <Journal><JournalIssue><PubDate><Year>2024</Year></PubDate></JournalIssue></Journal>
      </Article>
    </MedlineCitation>
  </PubmedArticle>
</PubmedArticleSet>"""

STUDY = {'protocolSection': {
    'identificationModule': {'nctId': "NCT01", 'briefTitle': "EDS study"},
    'statusModule': {'overallStatus': "RECRUITING"},
    'contactsLocationsModule': {'locations': [
        {'facility': "Boston Children's Hospital", 'city': "Boston", 'state': "Massachusetts",
         'country': "United States"},
        {'facility': "Hospital La Paz", 'city': "Madrid", 'country': "Spain"},
        {'facility': "Hospital Clínic", 'city': "Barcelona", 'country': "Spain"},
    ]},
}}


@pytest.fixture
async def server():
    """Fake PubMed and ClinicalTrials.gov; set state['status'] to force an error"""
    state = {'status': 200, 'requests': []}

    def handler(body):
        async def respond(request):
            state['requests'].append((request.path, dict(request.query)))
            if state['status'] != 200:
                return web.Response(status=state['status'])
            return web.json_response(body['json']) if 'json' in body else web.Response(text=body['text'])
        return respond

    app = web.Application()
    routes = {
        "/eutils/esearch.fcgi": {'json': {'esearchresult': {'idlist': ["12345"]}}},
        "/eutils/efetch.fcgi": {'text': PUBMED_XML},
        "/studies": {'json': {'studies': [STUDY]}},
    }
    for path, body in routes.items():
        app.router.add_get(path, handler(body))

    async with TestServer(app) as test_server:
        state['url'] = str(test_server.make_url("")).rstrip("/")
        yield state


@pytest.fixture
def pubmed(server, monkeypatch):
    monkeypatch.setattr(PubMedTool, "BASE_URL", f"{server['url']}/eutils/")
    return PubMedTool(api_key="k")


@pytest.fixture
def trials(server, monkeypatch):
    monkeypatch.setattr(ClinicalTrialsTool, "BASE_URL", f"{server['url']}/studies")
    return ClinicalTrialsTool()


def test_pubmed_parses_titles_and_abstracts_with_inline_markup():
    article, = PubMedTool()._parse_pubmed_xml(PUBMED_XML)

    assert article == Article(
        pmid="12345",
        title="Vascular COL3A1 variants",
        abstract="Patients with 2 findings.",
        authors=["Jane Doe"],
        year="2024",
        url="https://pubmed.ncbi.nlm.nih.gov/12345/",
    )


def test_pubmed_joins_labelled_abstract_sections():
    xml = PUBMED_XML.replace(
        "<Abstract><AbstractText>Patients with <sup>2</sup> findings.</AbstractText></Abstract>",
        '<Abstract><AbstractText Label="BACKGROUND">Rare.</AbstractText>'
        '<AbstractText Label="CONCLUSIONS">Test early.</AbstractText></Abstract>',
    )

    article, = PubMedTool()._parse_pubmed_xml(xml)

    assert article.abstract == "BACKGROUND: Rare.\nCONCLUSIONS: Test early."


async def test_pubmed_search_fetches_ids_then_articles(pubmed, server):
    articles = await pubmed.search("hypermobility", max_results=5)

    assert [a.pmid for a in articles] == ["12345"]
    (search_path, search), (fetch_path, fetch) = server['requests']
    assert (search_path, search['term'], search['retmax']) == ("/eutils/esearch.fcgi", "hypermobility", "5")
    assert (fetch_path, fetch['id']) == ("/eutils/efetch.fcgi", "12345")
    assert search['api_key'] == fetch['api_key'] == "k"


async def test_pubmed_rate_limit_is_retried_then_raised(pubmed, server):
    server['status'] = 429

    with pytest.raises(aiohttp.ClientResponseError):
        await pubmed.search("hypermobility")
    assert len(server['requests']) == Config.MAX_RETRIES + 1


async def test_pubmed_client_error_is_not_retried(pubmed, server):
    server['status'] = 400

    with pytest.raises(aiohttp.ClientResponseError):
        await pubmed.search("hypermobility")
    assert len(server['requests']) == 1


async def test_pubmed_requests_share_one_schedule_across_instances(monkeypatch):
    """NCBI limits requests per server IP, not per user session"""
    waits = []

    async def record(seconds):
        waits.append(round(seconds, 2))
    monkeypatch.setattr("tools.pubmed_tool.asyncio.sleep", record)
    monkeypatch.setattr("tools.pubmed_tool.time.monotonic", lambda: 1000.0)
    monkeypatch.setattr(PubMedTool, "_next_request_at", 0.0)

    first, second = PubMedTool(), PubMedTool()
    for tool in (first, second, first):
        await tool._wait_for_slot()

    assert waits == [0.0, 0.5, 1.0]


async def test_clinical_trials_parses_studies_and_sends_location(trials, server):
    trial, = await trials.search("Ehlers-Danlos Syndrome", location="Spain")
    await trials.search("Ehlers-Danlos Syndrome")

    assert trial.nct_id == "NCT01"
    assert trial.status == "RECRUITING"
    assert trial.locations == ["Boston, Massachusetts, United States", "Madrid, Spain", "Barcelona, Spain"]
    assert trial.url == "https://clinicaltrials.gov/study/NCT01"
    (_, near), (_, anywhere) = server['requests']
    assert near['query.locn'] == "Spain" and near['filter.overallStatus'] == "RECRUITING"
    assert 'query.locn' not in anywhere


async def test_clinical_trials_http_error_is_raised(trials, server):
    server['status'] = 503

    with pytest.raises(aiohttp.ClientResponseError):
        await trials.search("Ehlers-Danlos Syndrome")
    assert len(server['requests']) == Config.MAX_RETRIES + 1  # 503 is retried


async def test_research_centers_near_the_patient_come_first(trials, server):
    centers = await trials.find_centers("Ehlers-Danlos Syndrome", "Madrid, Spain")

    assert [c.name for c in centers] == ["Hospital La Paz", "Hospital Clínic"]  # Boston is not in Spain
    assert centers[0].study_url == "https://clinicaltrials.gov/study/NCT01"
    (_, params), = server['requests']
    assert params['query.locn'] == "Spain" and 'filter.overallStatus' not in params


def test_search_page_url_is_encoded():
    assert ClinicalTrialsTool.search_page_url("Ehlers-Danlos Syndrome", "Madrid, Spain") == (
        "https://clinicaltrials.gov/search?cond=Ehlers-Danlos+Syndrome&locStr=Madrid%2C+Spain"
    )


async def test_link_check_keeps_live_sites_and_drops_missing_ones():
    from utils.links import reachable

    def respond(status):
        async def handler(request):
            if status == 302:
                raise web.HTTPFound("/ok")
            return web.Response(status=status)
        return handler

    app = web.Application()
    for path, status in {"/ok": 200, "/blocked": 403, "/gone": 404, "/broken": 503, "/moved": 302}.items():
        app.router.add_get(path, respond(status))

    async with TestServer(app) as live:
        base = str(live.make_url("")).rstrip("/")
        closed = f"http://127.0.0.1:{unused_port()}/"
        urls = [f"{base}/ok", f"{base}/blocked", f"{base}/gone", f"{base}/broken", f"{base}/moved",
                closed, "not a url"]

        alive = await reachable(urls)

    assert alive == {f"{base}/ok", f"{base}/blocked", f"{base}/moved"}


@pytest.mark.parametrize("condition, term", [
    ("Ehlers-Danlos Syndrome (Hypermobile Type / EDS-HT)", "Ehlers-Danlos Syndrome"),
    ("Joint Hypermobility Syndrome / Hypermobility Spectrum Disorders", "Joint Hypermobility Syndrome"),
    ("Marfan syndrome", "Marfan syndrome"),
])
def test_condition_names_are_simplified_for_clinicaltrials_gov(condition, term):
    from tools.clinical_trials_tool import search_term
    assert search_term(condition) == term
