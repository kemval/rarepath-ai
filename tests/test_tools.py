from types import SimpleNamespace

import pytest
import requests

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


def fake_response(status=200, json_data=None, text=""):
    def raise_for_status():
        if status >= 400:
            raise requests.HTTPError(f"{status} Error")
    return SimpleNamespace(json=lambda: json_data, text=text, raise_for_status=raise_for_status)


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


def test_clinical_trials_location_filter_is_sent(monkeypatch):
    sent = []
    def get(url, params, timeout):
        sent.append(params)
        return fake_response(json_data={'studies': []})
    monkeypatch.setattr(requests, "get", get)

    ClinicalTrialsTool().search("Ehlers-Danlos Syndrome", location="Spain")
    ClinicalTrialsTool().search("Ehlers-Danlos Syndrome")

    assert sent[0]['query.locn'] == "Spain"
    assert 'query.locn' not in sent[1]


def test_pubmed_search_fetches_ids_then_articles(monkeypatch):
    responses = iter([
        fake_response(json_data={'esearchresult': {'idlist': ["12345"]}}),
        fake_response(text=PUBMED_XML),
    ])
    sent = []
    def get(url, params, timeout):
        sent.append(params)
        return next(responses)
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr("tools.pubmed_tool.time.sleep", lambda _s: None)

    articles = PubMedTool(api_key="k").search("hypermobility")

    assert [a.pmid for a in articles] == ["12345"]
    assert all(p['api_key'] == "k" for p in sent)


def test_pubmed_http_error_is_raised(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda url, params, timeout: fake_response(status=429))

    with pytest.raises(requests.HTTPError):
        PubMedTool().search("hypermobility")


def test_clinical_trials_parses_studies(monkeypatch):
    study = {'protocolSection': {
        'identificationModule': {'nctId': "NCT01", 'briefTitle': "EDS study"},
        'statusModule': {'overallStatus': "RECRUITING"},
        'contactsLocationsModule': {'locations': [
            {'city': "Boston", 'state': "Massachusetts", 'country': "United States"},
            {'city': "Madrid", 'country': "Spain"},
        ]},
    }}
    monkeypatch.setattr(requests, "get", lambda url, params, timeout: fake_response(json_data={'studies': [study]}))

    trial, = ClinicalTrialsTool().search("Ehlers-Danlos Syndrome")

    assert trial.nct_id == "NCT01"
    assert trial.status == "RECRUITING"
    assert trial.locations == ["Boston, Massachusetts, United States", "Madrid, Spain"]
    assert trial.url == "https://clinicaltrials.gov/study/NCT01"


def test_clinical_trials_http_error_is_raised(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda url, params, timeout: fake_response(status=503))

    with pytest.raises(requests.HTTPError):
        ClinicalTrialsTool().search("Ehlers-Danlos Syndrome")
