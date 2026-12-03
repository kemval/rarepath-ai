import logging
from typing import List

from google import genai

from models import Condition, SpecialistRecommendation, SpecialtyInfo
from utils.llm import generate_structured, generate_text

logger = logging.getLogger(f"rarepath.{__name__}")


class SpecialistFinderAgent:
    """Agent that finds medical specialists for suspected conditions"""

    def __init__(self, client: genai.Client):
        self.client = client

    async def find_specialists(
        self,
        conditions: List[Condition],
        location: str = "United States"
    ) -> List[SpecialistRecommendation]:
        """
        Find specialists who treat the top suspected conditions.

        A failure for one condition is logged and skipped; if every condition
        fails, the last error is raised so the orchestrator can report it.
        """

        top_conditions = sorted(conditions, key=lambda c: c.confidence, reverse=True)[:3]
        recommendations = {}
        last_error = None

        for condition in top_conditions:
            if condition.name in recommendations:
                continue
            try:
                specialty_info = await self._get_specialty_info(condition.name)
                recommendations[condition.name] = await self._search_specialists(
                    specialty_info, condition.name, location
                )
            except Exception as e:
                logger.warning("Specialist search failed for %s: %s", condition.name, e)
                last_error = e

        if not recommendations and last_error is not None:
            raise last_error

        return [
            SpecialistRecommendation(condition=name, recommendations=text)
            for name, text in recommendations.items()
        ]

    async def _get_specialty_info(self, condition_name: str) -> SpecialtyInfo:
        """Ask which specialties diagnose and treat the condition"""
        specialist_prompt = f"""A patient has suspected {condition_name}.

Identify the types of medical specialists who typically diagnose and treat {condition_name}:
1. Primary specialist type (e.g., "Geneticist", "Rheumatologist", "Cardiologist")
2. Secondary specialist types that may be involved
3. What to look for in a specialist (experience, certifications, research focus)
4. Search terms to find these specialists"""
        return await generate_structured(self.client, specialist_prompt, SpecialtyInfo)

    async def _search_specialists(self, specialty_info: SpecialtyInfo, condition: str, location: str) -> str:
        """Search for specialists using Gemini with Google Search grounding"""
        primary_specialty = specialty_info.primary_specialty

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

        return await generate_text(self.client, search_prompt, google_search=True)
