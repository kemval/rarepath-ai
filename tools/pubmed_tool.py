import asyncio
import json
import logging
import threading
import time
import xml.etree.ElementTree as ET
from typing import List

import aiohttp

from config import Config
from models import Article
from utils.retry_utils import async_retry_with_backoff

logger = logging.getLogger(f"rarepath.{__name__}")


class PubMedTool:
    """Tool for searching PubMed medical literature"""

    BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
    TIMEOUT = aiohttp.ClientTimeout(total=15)

    # NCBI allows 3 requests/second per IP without an API key, 10 with one.
    # The schedule is shared by every instance and thread of this process, with
    # a margin because concurrent requests can arrive closer than they left;
    # a 429 that still gets through is retried with backoff.
    _schedule_lock = threading.Lock()
    _next_request_at = 0.0

    def __init__(self, api_key: str = ""):
        self.api_key = api_key
        self.min_interval = 0.12 if api_key else 0.5

    async def search(self, query: str, max_results: int = 20) -> List[Article]:
        """
        Search PubMed for articles matching the query

        Args:
            query: Search terms (e.g., "Ehlers-Danlos syndrome joint hypermobility")
            max_results: Maximum number of results to return

        Returns:
            Articles with title, abstract, authors, etc.

        Raises:
            aiohttp.ClientError: if PubMed cannot be reached or returns an error
        """
        async with aiohttp.ClientSession(timeout=self.TIMEOUT) as session:
            search_results = json.loads(await self._get(session, "esearch.fcgi", {
                'db': 'pubmed',
                'term': query,
                'retmax': max_results,
                'retmode': 'json',
                'sort': 'relevance'
            }))
            id_list = search_results.get('esearchresult', {}).get('idlist', [])
            if not id_list:
                return []

            xml_text = await self._get(session, "efetch.fcgi", {
                'db': 'pubmed',
                'id': ','.join(id_list),
                'retmode': 'xml'
            })

        return self._parse_pubmed_xml(xml_text)

    @async_retry_with_backoff(max_retries=Config.MAX_RETRIES, initial_delay=Config.INITIAL_RETRY_DELAY)
    async def _get(self, session: aiohttp.ClientSession, endpoint: str, params: dict) -> str:
        await self._wait_for_slot()
        if self.api_key:
            params = {**params, 'api_key': self.api_key}
        async with session.get(f"{self.BASE_URL}{endpoint}", params=params) as response:
            response.raise_for_status()
            return await response.text()

    async def _wait_for_slot(self):
        """Space requests to respect NCBI's per-IP rate limit"""
        with PubMedTool._schedule_lock:
            now = time.monotonic()
            slot = max(now, PubMedTool._next_request_at)
            PubMedTool._next_request_at = slot + self.min_interval
        await asyncio.sleep(slot - now)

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
