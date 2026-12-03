import asyncio
import logging
from typing import Awaitable, List, TypeVar

from google import genai

from models import (
    ClinicalTrial,
    Condition,
    ConditionList,
    Report,
    SpecialistRecommendation,
    SymptomProfile,
    TextList,
)
from agents.literature_search_agent import cite_only
from utils.llm import generate_structured, generate_text

logger = logging.getLogger(f"rarepath.{__name__}")

T = TypeVar("T")

DEFAULT_SUMMARY = "Patient presents with multiple chronic symptoms requiring specialist evaluation."
DEFAULT_NEXT_STEPS = [
    "Schedule appointment with primary care physician to discuss findings",
    "Request referrals to recommended specialists",
    "Keep detailed symptom diary including triggers and patterns",
    "Gather all previous medical records and test results",
    "Research patient advocacy groups for support"
]
DEFAULT_DOCTOR_QUESTIONS = [
    "What tests can help confirm or rule out these conditions?",
    "Should I see a specialist, and if so, what type?",
    "Are there any treatments available for these conditions?",
    "What symptoms should I monitor most closely?",
    "Are there any lifestyle changes that could help?"
]


class HistoryCompilerAgent:
    """Agent that compiles comprehensive medical reports"""

    def __init__(self, client: genai.Client):
        self.client = client

    async def compile_report(
        self,
        symptoms: SymptomProfile,
        conditions: List[Condition],
        specialists: List[SpecialistRecommendation],
        trials: List[ClinicalTrial]
    ) -> Report:
        """
        Compile all findings into a report. Each generated section falls back to
        a safe default if Gemini fails after retries, so a report is always produced.
        """
        patient_summary, condition_analysis = await asyncio.gather(
            self._with_fallback(self._generate_patient_summary(symptoms), DEFAULT_SUMMARY, "summary"),
            self._with_fallback(self._analyze_conditions(conditions, symptoms), conditions, "condition analysis"),
        )
        next_steps, questions = await asyncio.gather(
            self._with_fallback(
                self._generate_next_steps(condition_analysis, symptoms), DEFAULT_NEXT_STEPS, "next steps"),
            self._with_fallback(
                self._generate_doctor_questions(condition_analysis), DEFAULT_DOCTOR_QUESTIONS, "doctor questions"),
        )

        return Report(
            executive_summary=patient_summary,
            symptom_profile=symptoms,
            potential_diagnoses=condition_analysis,
            specialist_recommendations=specialists,
            clinical_trials=trials[:5],
            next_steps=next_steps,
            questions_for_doctor=questions,
        )

    @staticmethod
    async def _with_fallback(section: Awaitable[T], fallback: T, name: str) -> T:
        """Use a fallback for one report section once Gemini retries are exhausted"""
        try:
            return await section
        except Exception as e:
            logger.warning("Report section '%s' failed, using fallback: %s", name, e)
            return fallback

    async def _generate_patient_summary(self, symptoms: SymptomProfile) -> str:
        """Generate executive summary of patient case"""
        prompt = f"""Create a concise executive summary (2-3 sentences) of this patient's case:

Primary Symptoms: {symptoms.primary_symptoms}
Timeline: {symptoms.timeline}
Severity: {symptoms.severity}
Family History: {symptoms.family_history}

Write it for the patient, addressing them as "you", in plain, warm language a non-medical reader
understands. Avoid jargon; if a medical term is needed, explain it in a few words. Do not state a
diagnosis: say what is worth looking into and with whom."""

        return (await generate_text(self.client, prompt)).strip()

    async def _analyze_conditions(self, conditions: List[Condition], symptoms: SymptomProfile) -> List[Condition]:
        """Re-rank the candidate conditions and explain each one"""
        if not conditions:
            return []

        candidates = ConditionList(conditions=conditions[:5]).model_dump_json(indent=2)
        analysis_prompt = f"""Analyze these potential rare disease diagnoses in the context of the patient's symptoms.

Patient Symptoms: {symptoms.primary_symptoms}

Potential Conditions:
{candidates}

Return the same conditions, keeping their names and PMIDs, ordered from most to least likely. For each:
1. Explain in 1-2 plain-language sentences, addressing the patient as "you", why it fits their symptoms
2. List the key diagnostic tests needed to confirm or rule it out
3. Give a confidence score from 0.0 to 1.0
4. List additional symptoms that would increase confidence"""

        analyzed = (await generate_structured(self.client, analysis_prompt, ConditionList)).conditions
        if not analyzed:
            return conditions

        # Citations come from the literature search: restore any the model dropped
        # and never keep one it made up
        known = {pmid for c in conditions for pmid in c.pmids}
        by_name = {c.name.casefold(): c.pmids for c in conditions}
        return [
            cite_only(c if c.pmids else c.model_copy(update={'pmids': by_name.get(c.name.casefold(), [])}), known)
            for c in analyzed
        ]

    async def _generate_next_steps(self, conditions: List[Condition], symptoms: SymptomProfile) -> List[str]:
        """Generate actionable next steps for patient"""
        prompt = f"""Based on these potential diagnoses and symptoms, generate 5-7 actionable next steps for the patient.

Potential Diagnoses: {[c.name for c in conditions[:3]]}
Symptoms: {symptoms.primary_symptoms}

Steps should be:
- Specific and actionable
- Prioritized by urgency
- Practical for a patient to accomplish
- Include both medical and self-care actions"""

        return (await generate_structured(self.client, prompt, TextList)).items

    async def _generate_doctor_questions(self, conditions: List[Condition]) -> List[str]:
        """Generate questions for patient to ask their doctor"""
        prompt = f"""Generate 5 important questions a patient should ask their doctor about these potential diagnoses:
{', '.join(c.name for c in conditions[:3])}

Questions should:
- Help confirm or rule out diagnoses
- Address treatment options
- Clarify next diagnostic steps
- Be clear and direct"""

        return (await generate_structured(self.client, prompt, TextList)).items
