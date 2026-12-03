import time

from google import genai

from agents.symptom_aggregator import SymptomAggregatorAgent
from agents.literature_search_agent import LiteratureSearchAgent
from agents.specialist_finder import SpecialistFinderAgent
from agents.history_compiler import HistoryCompilerAgent
from agents.community_connector import CommunityConnectorAgent
from agents.trial_matcher import TrialMatcherAgent
from tools.pubmed_tool import PubMedTool
from tools.clinical_trials_tool import ClinicalTrialsTool
from utils.memory import SessionManager, MemoryBank
from utils.logger import RarePathLogger
from utils.retry_utils import RateLimiter
from config import Config
from models import Report, SearchWarnings

class RarePathOrchestrator:
    """
    Master orchestrator coordinating all agents in the diagnostic journey
    """
    
    def __init__(self, api_key: str):
        # Initialize Gemini client
        self.client = genai.Client(api_key=api_key)
        
        # Initialize tools
        self.pubmed_tool = PubMedTool(api_key=Config.NCBI_API_KEY)
        self.trials_tool = ClinicalTrialsTool()
        
        # Initialize ALL agents
        self.symptom_agent = SymptomAggregatorAgent(self.client)
        self.literature_agent = LiteratureSearchAgent(self.client, self.pubmed_tool)
        self.specialist_agent = SpecialistFinderAgent(self.client)
        self.history_agent = HistoryCompilerAgent(self.client)
        self.community_agent = CommunityConnectorAgent(self.client)
        self.trial_matcher = TrialMatcherAgent(self.trials_tool)
        
        # Initialize memory and logging
        self.session_manager = SessionManager()
        self.memory_bank = MemoryBank()
        self.logger = RarePathLogger()
        
        # Initialize rate limiter to prevent quota exhaustion
        self.rate_limiter = RateLimiter(calls_per_minute=Config.RATE_LIMIT_CALLS_PER_MINUTE)
    
    async def run_diagnostic_journey(
        self, 
        patient_input: str, 
        session_id: str = "default",
        patient_location: str = "United States"
    ) -> Report:
        """
        Complete diagnostic journey with all agents
        """
        
        start_time = time.time()
        
        print("🏥 RarePath AI - Starting comprehensive diagnostic journey...")
        print("=" * 60)
        
        # Create session
        self.session_manager.create_session(session_id)
        self.logger.log_agent_call("Orchestrator", "start_journey")
        
        # Track warnings for failed API calls
        warnings = SearchWarnings()
        
        try:
            # STEP 1: Symptom Collection (Sequential)
            print("\n📋 Step 1: Collecting symptom information...")
            self.logger.log_agent_call("SymptomAggregator", "collect")
            
            await self.rate_limiter.acquire()  # Rate limit
            symptoms = await self.symptom_agent.collect_symptoms(patient_input, session_id)
            self.memory_bank.store_session(session_id, {'symptoms': symptoms.model_dump()})
            
            print(f"✓ Identified {len(symptoms.primary_symptoms)} primary symptoms")
            
            # STEP 2: Literature search
            print("\n🔍 Step 2: Searching medical literature...")
            self.logger.log_agent_call("LiteratureSearch", "search")

            await self.rate_limiter.acquire()
            try:
                literature_results = await self.literature_agent.search_conditions(symptoms)
            except Exception as e:
                self.logger.log_error(e, "literature_search")
                print(f"⚠️  Literature search failed: {type(e).__name__}: {str(e)[:200]}")
                literature_results = []
                warnings.conditions_failed = True
            print(f"✓ Found {len(literature_results)} potential conditions")

            # STEP 2b: Clinical trials for the conditions found
            print("\n🧪 Matching clinical trials...")
            self.logger.log_agent_call("TrialMatcher", "find")
            try:
                trial_results, trials_near_location = self.trial_matcher.find_trials(
                    literature_results, symptoms, patient_location
                )
            except Exception as e:
                self.logger.log_error(e, "clinical_trials_search")
                print(f"⚠️  Clinical trials search failed: {type(e).__name__}: {str(e)[:200]}")
                trial_results, trials_near_location = [], False
                warnings.trials_failed = True
            print(f"✓ Found {len(trial_results)} relevant clinical trials")

            self.memory_bank.store_session(session_id, {
                'conditions': [c.model_dump() for c in literature_results],
                'trials': [t.model_dump() for t in trial_results]
            })

            # STEP 3: Find specialists (depends on conditions)
            print("\n👨‍⚕️ Step 3: Finding specialists...")
            self.logger.log_agent_call("SpecialistFinder", "find")
            
            await self.rate_limiter.acquire()  # Rate limit
            try:
                specialists = await self.specialist_agent.find_specialists(
                    literature_results,
                    patient_location
                )
                print(f"✓ Found {len(specialists)} specialist recommendations")
            except Exception as e:
                self.logger.log_error(e, "specialists_search")
                print(f"⚠️  Specialist search failed: {str(e)[:100]}")
                specialists = []
                warnings.specialists_failed = True
            
            # STEP 4: Find communities
            print("\n🤝 Step 4: Connecting with patient communities...")
            self.logger.log_agent_call("CommunityConnector", "find")
            
            await self.rate_limiter.acquire()  # Rate limit
            try:
                communities = await self.community_agent.find_communities(literature_results)
                print(f"✓ Found {len(communities)} community resources")
            except Exception as e:
                self.logger.log_error(e, "communities_search")
                print(f"⚠️  Community search failed: {str(e)[:100]}")
                communities = []
                warnings.communities_failed = True
            
            # STEP 5: Compile comprehensive report
            print("\n📊 Step 5: Compiling comprehensive report...")
            self.logger.log_agent_call("HistoryCompiler", "compile")
            
            await self.rate_limiter.acquire()  # Rate limit
            report = await self.history_agent.compile_report(
                symptoms,
                literature_results,
                specialists,
                trial_results
            )
            
            total_time = time.time() - start_time
            self.logger.log_api_call("Orchestrator", "complete_journey", total_time)

            report.community_resources = communities
            report.trials_near_location = trials_near_location
            report.warnings = warnings
            report.total_time_seconds = total_time
            
            print("\n✓ Diagnostic journey complete!")
            print(f"  Total time: {total_time:.2f} seconds")
            print("=" * 60)
            
            # Print metrics summary
            self.logger.print_summary()
            
            return report
            
        except Exception as e:
            self.logger.log_error(e, "diagnostic_journey")
            print(f"\n❌ Error during diagnostic journey: {str(e)}")
            print("\n💡 Troubleshooting tips:")
            print("  • Check your internet connection")
            print("  • Verify your Gemini API key is valid and has quota remaining")
            print("  • Visit https://ai.google.dev/gemini-api/docs/rate-limits for rate limit info")
            print("  • Consider waiting a few minutes if you hit rate limits")
            raise
