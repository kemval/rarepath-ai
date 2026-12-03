import logging
from typing import List

from google import genai

from models import Condition, SpecialistRecommendation, SpecialtyInfo
from tools.clinical_trials_tool import ClinicalTrialsTool
from utils.gather import gather_partial
from utils.llm import generate_structured

logger = logging.getLogger("rarepath.specialist_finder")


class SpecialistFinderAgent:
    """
    Which specialist to see for each suspected condition, and real centers
    near the patient with experience of it (study sites on ClinicalTrials.gov).
    """

    def __init__(self, client: genai.Client, trials_tool: ClinicalTrialsTool):
        self.client = client
        self.trials_tool = trials_tool

    async def find_specialists(
        self,
        conditions: List[Condition],
        location: str = "United States"
    ) -> List[SpecialistRecommendation]:
        """
        Conditions are handled concurrently. A failure for one condition is
        logged and skipped; if every condition fails, the error is raised so
        the orchestrator can report it.
        """
        top_conditions = sorted(conditions, key=lambda c: c.confidence, reverse=True)[:3]
        names = list(dict.fromkeys(c.name for c in top_conditions))
        return await gather_partial((self._find_for(name, location) for name in names), "Specialist search")

    async def _find_for(self, condition_name: str, location: str) -> SpecialistRecommendation:
        specialty = await self._get_specialty_info(condition_name)
        try:
            centers = await self.trials_tool.find_centers(condition_name, location)
        except Exception as e:  # the specialty advice is still useful without centers
            logger.warning(f"Research centers search failed for {condition_name}: {e}")
            centers = []
        return SpecialistRecommendation(
            condition=condition_name,
            centers=centers,
            centers_search_url=self.trials_tool.search_page_url(condition_name, location),
            **specialty.model_dump(),
        )

    async def _get_specialty_info(self, condition_name: str) -> SpecialtyInfo:
        """Ask which specialties diagnose and treat the condition"""
        prompt = f"""A patient has suspected {condition_name}.

Identify the medical specialists who typically diagnose and treat {condition_name}:
1. The primary specialist type to see first (e.g., "Geneticist", "Rheumatologist")
2. Other specialists that may be involved
3. In one plain-language sentence, why the primary specialist is the right one
4. Up to 3 things to look for when choosing a specialist"""
        return await generate_structured(self.client, prompt, SpecialtyInfo)
