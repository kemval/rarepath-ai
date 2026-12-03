import logging
import time
import xml.etree.ElementTree as ET
from typing import List

import requests

from models import Article

logger = logging.getLogger(f"rarepath.{__name__}")


class PubMedTool:
    """Tool for searching PubMed medical literature"""

    BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"

    def __init__(self, api_key: str = ""):
        self.api_key = api_key

    def search(self, query: str, max_results: int = 20) -> List[Article]:
        """
        Search PubMed for articles matching the query

        Args:
            query: Search terms (e.g., "Ehlers-Danlos syndrome joint hypermobility")
            max_results: Maximum number of results to return

        Returns:
            Articles with title, abstract, authors, etc.

        Raises:
            requests.RequestException: if PubMed cannot be reached or returns an error
        """
        search_params = {
            'db': 'pubmed',
            'term': query,
            'retmax': max_results,
            'retmode': 'json',
            'sort': 'relevance'
        }
        if self.api_key:
            search_params['api_key'] = self.api_key

        response = requests.get(f"{self.BASE_URL}esearch.fcgi", params=search_params, timeout=10)
        response.raise_for_status()

        id_list = response.json().get('esearchresult', {}).get('idlist', [])
        if not id_list:
            return []

        # NCBI allows 3 requests/second without an API key
        time.sleep(0.34)

        fetch_params = {
            'db': 'pubmed',
            'id': ','.join(id_list),
            'retmode': 'xml'
        }
        if self.api_key:
            fetch_params['api_key'] = self.api_key

        fetch_response = requests.get(f"{self.BASE_URL}efetch.fcgi", params=fetch_params, timeout=15)
        fetch_response.raise_for_status()

        return self._parse_pubmed_xml(fetch_response.text)

    def _parse_pubmed_xml(self, xml_text: str) -> List[Article]:
        """Parse PubMed XML response into structured data"""
        articles = []

        for article in ET.fromstring(xml_text).findall('.//PubmedArticle'):
            try:
                title_elem = article.find('.//ArticleTitle')
                pmid_elem = article.find('.//PMID')
                year_elem = article.find('.//PubDate/Year')
                pmid = pmid_elem.text if pmid_elem is not None else ""

                authors = []
                for author in article.findall('.//Author'):
                    lastname = author.find('LastName')
                    firstname = author.find('ForeName')
                    if lastname is not None and firstname is not None:
                        authors.append(f"{firstname.text} {lastname.text}")

                articles.append(Article(
                    pmid=pmid,
                    title=self._text(title_elem) or "No title",
                    abstract=self._abstract(article) or "No abstract available",
                    authors=authors,
                    year=year_elem.text if year_elem is not None else "Unknown",
                    url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else "",
                ))
            except Exception as e:
                logger.warning("Skipping unparsable PubMed article: %s", e)

        return articles

    @classmethod
    def _abstract(cls, article) -> str:
        """All abstract sections, keeping labels such as BACKGROUND or CONCLUSIONS"""
        sections = []
        for elem in article.findall('.//Abstract/AbstractText'):
            text = cls._text(elem)
            if text:
                label = elem.get('Label')
                sections.append(f"{label}: {text}" if label else text)
        return "\n".join(sections)

    @staticmethod
    def _text(elem) -> str:
        """Full text of an element, including inline markup such as <i> or <sup>"""
        return "".join(elem.itertext()).strip() if elem is not None else ""
