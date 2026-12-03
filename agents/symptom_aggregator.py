from google import genai

from models import SymptomProfile
from utils.llm import generate_structured


class SymptomAggregatorAgent:
    """Agent responsible for collecting and organizing patient symptoms"""

    def __init__(self, client: genai.Client):
        self.client = client

    async def collect_symptoms(self, initial_input: str, session_id: str) -> SymptomProfile:
        """
        Extract a structured symptom profile from the patient's description.

        Raises if Gemini fails after retries: without symptoms the journey cannot continue.
        """

        prompt = f"""You are a compassionate medical assistant helping a patient describe their symptoms.

Patient's description: "{initial_input}"

Extract every symptom mentioned, and summarize the timeline, severity, frequency,
family history and previous diagnoses or tests the patient reports. Leave a field
empty when the patient did not mention it; do not guess.

Then list clarifying questions about what is missing, such as:
- Timeline (when did symptoms start, how have they progressed)
- Severity and frequency
- Associated symptoms they might not have mentioned
- Family history of similar conditions
- Previous diagnoses or tests"""

        return await generate_structured(self.client, prompt, SymptomProfile)
