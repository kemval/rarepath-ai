import json
import logging
import re
from typing import Dict, List

from google import genai

from tools.pubmed_tool import PubMedTool
from utils.llm import generate_text

logger = logging.getLogger(f"rarepath.{__name__}")


class LiteratureSearchAgent:
    """Agent that searches medical literature for matching conditions"""

    def __init__(self, client: genai.Client, pubmed_tool: PubMedTool):
        self.client = client
        self.pubmed_tool = pubmed_tool

    async def search_conditions(self, symptoms: Dict) -> List[Dict]:
        """
        Search medical literature for conditions matching symptoms.

        Raises on Gemini or PubMed failure so the orchestrator can report it.
        """

        query_generation_prompt = f"""Based on these symptoms, generate 3-5 targeted PubMed search queries to find rare diseases that match:

Symptoms: {symptoms.get('primary_symptoms', [])}
Timeline: {symptoms.get('timeline', '')}
Severity: {symptoms.get('severity', '')}

Generate queries that:
1. Combine key symptoms
2. Include relevant medical terms
3. Focus on rare/uncommon conditions
4. Use specific diagnostic terminology

Return as JSON array: ["query1", "query2", "query3"]"""

        queries = self._extract_queries(await generate_text(self.client, query_generation_prompt))
        logger.debug("Generated %d search queries: %s", len(queries), queries[:3])

        all_articles = []
        for query in queries[:3]:
            articles = self.pubmed_tool.search(query, max_results=10)
            logger.debug("PubMed returned %d articles for %r", len(articles), query[:50])
            all_articles.extend(articles)

        conditions = await self._analyze_articles(all_articles, symptoms)
        logger.info("Extracted %d conditions from %d articles", len(conditions), len(all_articles))
        return conditions

    def _extract_queries(self, response: str) -> List[str]:
        """Extract search queries from LLM response"""
        json_match = re.search(r'\[.*\]', response, re.DOTALL)
        if json_match:
            try:
                return json.loads(json_match.group())
            except json.JSONDecodeError:
                pass

        queries = [line.strip() for line in response.split('\n') if line.strip()]
        return queries[:5]

    async def _analyze_articles(self, articles: List[Dict], symptoms: Dict) -> List[Dict]:
        """Analyze articles to identify potential conditions"""

        analysis_prompt = f"""Analyze these medical research articles and identify rare diseases that match the patient's symptoms.

Patient symptoms: {symptoms.get('primary_symptoms', [])}

Articles:
{self._format_articles_for_analysis(articles[:10])}

For each potential rare disease, provide:
1. Condition name
2. Matching symptoms (how patient symptoms align)
3. Confidence score (0.0-1.0)
4. Key diagnostic criteria
5. Supporting evidence from articles

Return as JSON array of conditions."""

        return self._parse_conditions(await generate_text(self.client, analysis_prompt))

    def _format_articles_for_analysis(self, articles: List[Dict]) -> str:
        """Format articles for LLM analysis"""
        formatted = []
        for i, article in enumerate(articles[:5], 1):
            formatted.append(f"{i}. {article['title']}\n   Abstract: {article['abstract'][:200]}...")
        return "\n\n".join(formatted)

    def _parse_conditions(self, response: str) -> List[Dict]:
        """Parse conditions from LLM response"""
        json_match = re.search(r'\[.*\]', response, re.DOTALL)
        if json_match:
            try:
                conditions = json.loads(json_match.group())
                return [self._normalize_condition(cond) for cond in conditions if isinstance(cond, dict)]
            except json.JSONDecodeError as e:
                logger.warning("Could not parse conditions JSON: %s", e)

        # Fallback: extract condition names from text
        conditions = []
        for line in response.split('\n'):
            match = re.match(r'[\d\-\•]\s*\.?\s*([A-Z][^:\n]{5,80})', line.strip())
            if match:
                condition_name = match.group(1).strip()
                if any(keyword in condition_name.lower() for keyword in ['syndrome', 'disease', 'disorder', 'condition']):
                    conditions.append({
                        'name': condition_name,
                        'confidence': 0.6,
                        'matching_symptoms': [],
                        'diagnostic_tests': [],
                        'evidence': ''
                    })

        return conditions[:5]

    @staticmethod
    def _normalize_condition(cond: Dict) -> Dict:
        """Map the field names the LLM may use onto one format"""
        return {
            'name': (
                cond.get('name') or
                cond.get('condition') or
                cond.get('condition_name') or
                cond.get('diagnosis') or
                'Unknown Condition'
            ),
            'confidence': cond.get('confidence', cond.get('confidence_score', 0.5)),
            'matching_symptoms': cond.get('matching_symptoms', cond.get('symptoms', [])),
            'diagnostic_tests': cond.get('diagnostic_tests', cond.get('tests', [])),
            'evidence': cond.get('evidence', cond.get('supporting_evidence', ''))
        }
