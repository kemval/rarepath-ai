import logging
from itertools import combinations
from typing import Dict, List, Set

from google import genai

from models import Article, Condition, ConditionList, SearchQueries, SymptomProfile
from tools.pubmed_tool import PubMedTool
from utils.gather import gather_partial
from utils.llm import generate_structured

logger = logging.getLogger(f"rarepath.{__name__}")


class LiteratureSearchAgent:
    """Agent that searches medical literature for matching conditions"""

    MAX_ARTICLES = 15  # analyzed by the LLM, after removing duplicates
    MIN_ARTICLES = 5  # below this, broader searches are tried
    MAX_ABSTRACT_CHARS = 2000

    def __init__(self, client: genai.Client, pubmed_tool: PubMedTool):
        self.client = client
        self.pubmed_tool = pubmed_tool

    async def search_conditions(self, symptoms: SymptomProfile) -> List[Condition]:
        """
        Search medical literature for conditions matching symptoms.

        Raises on Gemini or PubMed failure so the orchestrator can report it.
        """

        query_generation_prompt = f"""Generate 3-5 targeted PubMed search queries to find rare diseases that match these symptoms:

Symptoms: {symptoms.primary_symptoms}
Timeline: {symptoms.timeline}
Severity: {symptoms.severity}

Each query must be short: 2-4 key medical terms (PubMed requires every term to match,
so long queries find nothing). Combine the most distinctive symptoms, using standard
medical terminology, e.g. "joint hypermobility skin hyperextensibility"."""

        queries = (await generate_structured(self.client, query_generation_prompt, SearchQueries)).queries
        logger.debug("Generated %d search queries: %s", len(queries), queries[:3])

        articles = await self._search(queries[:3])
        if len(articles) < self.MIN_ARTICLES:
            broader = queries[3:] + broad_queries(symptoms.primary_symptoms)
            logger.info("Only %d articles found; trying broader searches", len(articles))
            articles.update({pmid: a for pmid, a in (await self._search(broader[:3])).items() if pmid not in articles})

        selected = list(articles.values())[:self.MAX_ARTICLES]
        conditions = await self._analyze_articles(selected, symptoms)
        logger.info("Extracted %d conditions from %d articles", len(conditions), len(selected))
        return conditions

    async def _search(self, queries: List[str]) -> Dict[str, Article]:
        """Articles found by the queries, run in parallel, each PMID once"""
        if not queries:
            return {}
        searches = await gather_partial(
            (self.pubmed_tool.search(query, max_results=10) for query in queries), "PubMed search"
        )
        articles = {}
        for results in searches:
            for article in results:
                articles.setdefault(article.pmid, article)
        return articles

    async def _analyze_articles(self, articles: List[Article], symptoms: SymptomProfile) -> List[Condition]:
        """Analyze articles to identify potential conditions"""

        analysis_prompt = f"""Analyze these medical research articles and identify rare diseases that match the patient's symptoms.

Patient symptoms: {symptoms.primary_symptoms}

Articles:
{self._format_articles_for_analysis(articles)}

For each potential rare disease, give its name, the patient symptoms it explains,
a confidence score from 0.0 to 1.0, the tests that would confirm or rule it out,
the supporting evidence from the articles, and the PMIDs of the articles above
that support it. Cite only PMIDs listed above."""

        conditions = (await generate_structured(self.client, analysis_prompt, ConditionList)).conditions
        return [cite_only(condition, {a.pmid for a in articles}) for condition in conditions]

    def _format_articles_for_analysis(self, articles: List[Article]) -> str:
        """Format articles for LLM analysis"""
        return "\n\n".join(
            f"PMID {article.pmid} ({article.year}): {article.title}\n"
            f"Abstract: {article.abstract[:self.MAX_ABSTRACT_CHARS]}"
            for article in articles
        )


def cite_only(condition: Condition, known_pmids: Set[str]) -> Condition:
    """Drop PMIDs the model did not get from PubMed: a citation must be real"""
    unknown = set(condition.pmids) - known_pmids
    if unknown:
        logger.warning("Dropped unknown PMIDs for %s: %s", condition.name, unknown)
    cited = [pmid for pmid in dict.fromkeys(condition.pmids) if pmid in known_pmids]
    return condition.model_copy(update={'pmids': cited})


def broad_queries(symptoms: List[str]) -> List[str]:
    """Pairs of the main symptoms: short queries PubMed is likely to match"""
    return [f"{a} {b}" for a, b in combinations(symptoms[:3], 2)]
