import json
import logging
import re
from typing import Dict, List

from google import genai

from utils.llm import generate_text

logger = logging.getLogger(f"rarepath.{__name__}")


class SpecialistFinderAgent:
    """Agent that finds medical specialists for suspected conditions"""

    def __init__(self, client: genai.Client):
        self.client = client

    async def find_specialists(
        self,
        conditions: List[Dict],
        location: str = "United States"
    ) -> List[Dict]:
        """
        Find specialists who treat the top suspected conditions.

        A failure for one condition is logged and skipped; if every condition
        fails, the last error is raised so the orchestrator can report it.
        """

        if not conditions:
            return []

        top_conditions = sorted(
            conditions,
            key=lambda x: x.get('confidence', 0) if isinstance(x.get('confidence'), (int, float)) else 0,
            reverse=True
        )[:3]

        all_specialists = []
        last_error = None

        for condition in top_conditions:
            condition_name = condition.get('name', '')
            try:
                specialty_info = await self._get_specialty_info(condition_name)
                all_specialists.extend(
                    await self._search_specialists(specialty_info, condition_name, location)
                )
            except Exception as e:
                logger.warning("Specialist search failed for %s: %s", condition_name, e)
                last_error = e

        if not all_specialists and last_error is not None:
            raise last_error

        return self._deduplicate_specialists(all_specialists)

    async def _get_specialty_info(self, condition_name: str) -> Dict:
        """Ask which specialties diagnose and treat the condition"""
        specialist_prompt = f"""You need to help find medical specialists for a patient with suspected {condition_name}.

Task: Identify the types of medical specialists who typically diagnose and treat {condition_name}.

Provide:
1. Primary specialist type (e.g., "Geneticist", "Rheumatologist", "Cardiologist")
2. Secondary specialist types that may be involved
3. What to look for in a specialist (experience, certifications, research focus)
4. Search terms to find these specialists

Return as JSON:
{{
    "primary_specialty": "...",
    "secondary_specialties": ["...", "..."],
    "key_qualifications": ["...", "..."],
    "search_terms": ["...", "..."]
}}"""
        return self._parse_specialty_info(await generate_text(self.client, specialist_prompt))

    def _parse_specialty_info(self, response: str) -> Dict:
        """Parse specialty information from LLM response"""
        json_match = re.search(r'\{.*\}', response, re.DOTALL)
        if json_match:
            try:
                return json.loads(json_match.group())
            except json.JSONDecodeError:
                pass

        return {
            "primary_specialty": "Specialist",
            "search_terms": []
        }

    async def _search_specialists(
        self,
        specialty_info: Dict,
        condition: str,
        location: str
    ) -> List[Dict]:
        """Search for specialists using Gemini with Google Search grounding"""

        primary_specialty = specialty_info.get('primary_specialty', '')

        search_prompt = f"""Find medical specialists and treatment centers for {condition} in {location}.

Focus on finding:
- Major medical centers with {primary_specialty} departments
- Individual specialists with {condition} expertise
- Academic medical centers doing research on {condition}

Provide top 5 results with:
- Name of doctor/center
- Location
- Specialty focus
- Contact information (if available)
- Why they're relevant for {condition}"""

        response_text = await generate_text(self.client, search_prompt, google_search=True)
        return [{
            'condition': condition,
            'search_results': response_text,
            'type': 'specialist_recommendations'
        }]

    def _deduplicate_specialists(self, specialists: List[Dict]) -> List[Dict]:
        """Keep one recommendation block per condition"""
        seen = set()
        unique = []

        for spec in specialists:
            condition = spec.get('condition', '')
            if condition not in seen:
                seen.add(condition)
                unique.append(spec)

        return unique
