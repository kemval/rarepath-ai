import json
import re
from typing import Dict

from google import genai

from utils.llm import generate_text


class SymptomAggregatorAgent:
    """Agent responsible for collecting and organizing patient symptoms"""

    def __init__(self, client: genai.Client):
        self.client = client

    async def collect_symptoms(self, initial_input: str, session_id: str) -> Dict:
        """
        Extract a structured symptom profile from the patient's description.

        Raises if Gemini fails after retries: without symptoms the journey cannot continue.
        """

        prompt = f"""You are a compassionate medical assistant helping a patient describe their symptoms.

Patient's initial description: "{initial_input}"

Your task:
1. Extract all symptoms mentioned
2. Ask clarifying questions about:
   - Timeline (when did symptoms start, how have they progressed)
   - Severity (mild, moderate, severe)
   - Frequency (constant, intermittent, triggered by specific activities)
   - Associated symptoms they might not have mentioned
   - Family history of similar conditions
   - Previous diagnoses or tests

Create a structured JSON output with:
{{
    "primary_symptoms": ["symptom1", "symptom2"],
    "timeline": "description of symptom progression",
    "severity": "overall severity assessment",
    "frequency": "frequency patterns",
    "family_history": "relevant family history",
    "previous_diagnoses": ["diagnosis1", "diagnosis2"],
    "questions_to_ask": ["question1", "question2"]
}}

Be empathetic and thorough."""

        response_text = await generate_text(self.client, prompt)
        return self._parse_symptom_response(response_text)

    def _parse_symptom_response(self, response: str) -> Dict:
        """Parse LLM response into structured symptom data"""
        json_match = re.search(r'\{.*\}', response, re.DOTALL)
        if json_match:
            try:
                return json.loads(json_match.group())
            except json.JSONDecodeError:
                pass

        return {
            "primary_symptoms": [],
            "timeline": "",
            "severity": "unknown",
            "questions_to_ask": [],
            "raw_response": response
        }
