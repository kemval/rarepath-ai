import logging
from typing import List

from google import genai

from models import Article, Condition, ConditionList, SearchQueries, SymptomProfile
from tools.pubmed_tool import PubMedTool
from utils.llm import generate_structured

logger = logging.getLogger(f"rarepath.{__name__}")


class LiteratureSearchAgent:
    """Agent that searches medical literature for matching conditions"""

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

Queries should:
1. Combine key symptoms
2. Include relevant medical terms
3. Focus on rare/uncommon conditions
4. Use specific diagnostic terminology"""

        queries = (await generate_structured(self.client, query_generation_prompt, SearchQueries)).queries
        logger.debug("Generated %d search queries: %s", len(queries), queries[:3])

        all_articles = []
        for query in queries[:3]:
            articles = self.pubmed_tool.search(query, max_results=10)
            logger.debug("PubMed returned %d articles for %r", len(articles), query[:50])
            all_articles.extend(articles)

        conditions = await self._analyze_articles(all_articles, symptoms)
        logger.info("Extracted %d conditions from %d articles", len(conditions), len(all_articles))
        return conditions

    async def _analyze_articles(self, articles: List[Article], symptoms: SymptomProfile) -> List[Condition]:
        """Analyze articles to identify potential conditions"""

        analysis_prompt = f"""Analyze these medical research articles and identify rare diseases that match the patient's symptoms.

Patient symptoms: {symptoms.primary_symptoms}

Articles:
{self._format_articles_for_analysis(articles)}

For each potential rare disease, give its name, the patient symptoms it explains,
a confidence score from 0.0 to 1.0, the tests that would confirm or rule it out,
and the supporting evidence from the articles."""

        return (await generate_structured(self.client, analysis_prompt, ConditionList)).conditions

    def _format_articles_for_analysis(self, articles: List[Article]) -> str:
        """Format articles for LLM analysis"""
        return "\n\n".join(
            f"{i}. {article.title}\n   Abstract: {article.abstract[:200]}..."
            for i, article in enumerate(articles[:5], 1)
        )
