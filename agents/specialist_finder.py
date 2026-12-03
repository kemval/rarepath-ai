from typing import List

from google import genai

from models import Condition, SpecialistRecommendation, SpecialtyInfo
from utils.gather import gather_partial
from utils.llm import generate_grounded, generate_structured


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

        Conditions are searched concurrently. A failure for one condition is
        logged and skipped; if every condition fails, the error is raised so
        the orchestrator can report it.
        """
        top_conditions = sorted(conditions, key=lambda c: c.confidence, reverse=True)[:3]
        names = list(dict.fromkeys(c.name for c in top_conditions))
        return await gather_partial((self._find_for(name, location) for name in names), "Specialist search")

    async def _find_for(self, condition_name: str, location: str) -> SpecialistRecommendation:
        specialty_info = await self._get_specialty_info(condition_name)
        text, sources = await self._search_specialists(specialty_info, condition_name, location)
        return SpecialistRecommendation(condition=condition_name, recommendations=text, sources=sources)

    async def _get_specialty_info(self, condition_name: str) -> SpecialtyInfo:
        """Ask which specialties diagnose and treat the condition"""
        specialist_prompt = f"""A patient has suspected {condition_name}.

Identify the types of medical specialists who typically diagnose and treat {condition_name}:
1. Primary specialist type (e.g., "Geneticist", "Rheumatologist", "Cardiologist")
2. Secondary specialist types that may be involved
3. What to look for in a specialist (experience, certifications, research focus)
4. Search terms to find these specialists"""
        return await generate_structured(self.client, specialist_prompt, SpecialtyInfo)

    async def _search_specialists(self, specialty_info: SpecialtyInfo, condition: str, location: str):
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

        return await generate_grounded(self.client, search_prompt)
