import asyncio
import time
from typing import Awaitable, Callable, Optional, TypeVar

from google import genai

from agents.community_connector import CommunityConnectorAgent
from agents.history_compiler import HistoryCompilerAgent
from agents.literature_search_agent import LiteratureSearchAgent
from agents.specialist_finder import SpecialistFinderAgent
from agents.symptom_aggregator import SymptomAggregatorAgent
from agents.trial_matcher import TrialMatcherAgent
from config import Config
from models import Report, SearchWarnings, SymptomProfile
from tools.clinical_trials_tool import ClinicalTrialsTool
from tools.pubmed_tool import PubMedTool
from utils.logger import RarePathLogger
from utils.memory import MemoryBank, SessionManager

T = TypeVar("T")

ProgressCallback = Callable[[str], None]


class RarePathOrchestrator:
    """
    Coordinates the agents of a diagnostic journey:

    1. symptoms  ->  2. literature (conditions)  ->  3. trials, specialists and
    communities in parallel  ->  4. report
    """

    def __init__(self, api_key: str):
        self.client = genai.Client(api_key=api_key)

        self.pubmed_tool = PubMedTool(api_key=Config.NCBI_API_KEY)
        self.trials_tool = ClinicalTrialsTool()

        self.symptom_agent = SymptomAggregatorAgent(self.client)
        self.literature_agent = LiteratureSearchAgent(self.client, self.pubmed_tool)
        self.trial_matcher = TrialMatcherAgent(self.trials_tool)
        self.specialist_agent = SpecialistFinderAgent(self.client, self.trials_tool)
        self.community_agent = CommunityConnectorAgent(self.client)
        self.history_agent = HistoryCompilerAgent(self.client)

        self.session_manager = SessionManager()
        self.memory_bank = MemoryBank()
        self.logger = RarePathLogger()

    async def analyze_symptoms(self, patient_input: str, session_id: str = "default") -> SymptomProfile:
        """
        First step on its own, so the UIs can ask the clarifying questions in
        profile.questions_to_ask before running the rest of the journey.
        """
        symptoms = await self.symptom_agent.collect_symptoms(patient_input, session_id)
        self.memory_bank.store_session(session_id, {'symptoms': symptoms.model_dump()})
        return symptoms

    async def run_diagnostic_journey(
        self,
        patient_input: str,
        session_id: str = "default",
        patient_location: str = "United States",
        on_progress: Optional[ProgressCallback] = None,
        symptoms: Optional[SymptomProfile] = None,
    ) -> Report:
        """
        Run the complete diagnostic journey. Pass `symptoms` from
        analyze_symptoms() to skip analyzing the same input again.

        Raises only if the symptoms cannot be analyzed; any later failure is
        recorded in report.warnings and the report is still produced.
        """
        progress = on_progress or (lambda _message: None)
        start_time = time.time()
        warnings = SearchWarnings()
        self.session_manager.create_session(session_id)
        self.logger.log_agent_call("Orchestrator", "start_journey")

        try:
            if symptoms is None:
                progress("📋 Analyzing your symptoms...")
                symptoms = await self.analyze_symptoms(patient_input, session_id)
            progress(f"✓ Working with {len(symptoms.primary_symptoms)} symptoms")

            progress("🔍 Searching medical literature...")
            conditions = await self._attempt(
                "literature_search", self.literature_agent.search_conditions(symptoms),
                [], warnings, "conditions_failed")
            progress(f"✓ Found {len(conditions)} potential conditions")

            progress("🧪 Finding clinical trials, specialists and patient communities...")
            (trials, trials_near_location), specialists, communities = await asyncio.gather(
                self._attempt(
                    "clinical_trials_search",
                    self.trial_matcher.find_trials(conditions, symptoms, patient_location),
                    ([], False), warnings, "trials_failed"),
                self._attempt(
                    "specialists_search",
                    self.specialist_agent.find_specialists(conditions, patient_location),
                    [], warnings, "specialists_failed"),
                self._attempt(
                    "communities_search",
                    self.community_agent.find_communities(conditions, patient_location),
                    [], warnings, "communities_failed"),
            )
            self.memory_bank.store_session(session_id, {
                'conditions': [c.model_dump() for c in conditions],
                'trials': [t.model_dump() for t in trials],
            })
            organizations = sum(len(c.organizations) for c in communities)
            progress(f"✓ Found {len(trials)} clinical trials, specialists for {len(specialists)} "
                     f"conditions and {organizations} patient organizations")

            progress("📊 Compiling your report...")
            report = await self.history_agent.compile_report(symptoms, conditions, specialists, trials)

        except Exception as e:
            self.logger.log_error(e, "diagnostic_journey")
            raise

        total_time = time.time() - start_time
        self.logger.log_api_call("Orchestrator", "complete_journey", total_time)

        report.community_resources = communities
        report.trials_near_location = trials_near_location
        report.warnings = warnings
        report.total_time_seconds = total_time
        progress(f"✓ Report ready in {total_time:.0f} seconds")
        return report

    async def _attempt(
        self, step: str, task: Awaitable[T], default: T, warnings: SearchWarnings, warning: str
    ) -> T:
        """Run one search step; on failure log it, flag the warning and use `default`"""
        self.logger.log_agent_call(step, "start")
        try:
            return await task
        except Exception as e:
            self.logger.log_error(e, step)
            setattr(warnings, warning, True)
            return default
