from typing import List, Tuple

from models import ClinicalTrial, Condition, SymptomProfile
from tools.clinical_trials_tool import ClinicalTrialsTool
from utils.gather import gather_partial


class TrialMatcherAgent:
    """Finds recruiting clinical trials for the suspected conditions"""

    MAX_TRIALS = 5
    TRIALS_PER_TERM = 3

    def __init__(self, trials_tool: ClinicalTrialsTool):
        self.trials_tool = trials_tool

    async def find_trials(
        self,
        conditions: List[Condition],
        symptoms: SymptomProfile,
        location: str,
    ) -> Tuple[List[ClinicalTrial], bool]:
        """
        Search trials for the top 3 conditions, near the patient first.

        Rare disease trials are scarce, so when none recruit near `location`
        the search is repeated without it. Falls back to the main symptom when
        the literature search found no conditions.

        Returns the trials and whether they match the patient's location.
        Raises if every search failed.
        """
        top = sorted(conditions, key=lambda c: c.confidence, reverse=True)[:3]
        terms = [c.name for c in top] or symptoms.primary_symptoms[:1]
        if not terms:
            return [], False

        if location:
            nearby = await self._search(terms, location)
            if nearby:
                return nearby, True
        return await self._search(terms, ""), False

    async def _search(self, terms: List[str], location: str) -> List[ClinicalTrial]:
        searches = await gather_partial(
            (self.trials_tool.search(term, max_results=self.TRIALS_PER_TERM, location=location) for term in terms),
            "Clinical trials search",
        )
        trials = {}
        for results in searches:
            for trial in results:
                trials.setdefault(trial.nct_id, trial)
        return list(trials.values())[:self.MAX_TRIALS]
