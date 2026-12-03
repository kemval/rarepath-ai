"""
Data passed between agents, the orchestrator and the UIs.

The LLM-facing models double as Gemini response schemas, so the shape the
model must produce and the shape the code reads are defined once, here.
"""

from typing import List

from pydantic import BaseModel, Field


# --- Gemini response schemas -------------------------------------------------

class SymptomProfile(BaseModel):
    primary_symptoms: List[str] = Field(description="Each symptom the patient reports, as a short medical phrase")
    timeline: str = Field("", description="When symptoms started and how they progressed")
    severity: str = Field("", description="Overall severity: mild, moderate or severe, with a short note")
    frequency: str = Field("", description="Constant, intermittent or triggered, and by what")
    family_history: str = Field("", description="Relevant family history, or empty if none mentioned")
    previous_diagnoses: List[str] = Field(default_factory=list)
    questions_to_ask: List[str] = Field(
        default_factory=list,
        description="Clarifying questions about details the patient did not mention",
    )


class SearchQueries(BaseModel):
    queries: List[str] = Field(description="PubMed search queries, most specific first")


class Condition(BaseModel):
    name: str = Field(description="Standard name of the condition")
    confidence: float = Field(ge=0, le=1, description="How well the condition fits the symptoms, from 0.0 to 1.0")
    matching_symptoms: List[str] = Field(default_factory=list, description="Patient symptoms this condition explains")
    diagnostic_tests: List[str] = Field(default_factory=list, description="Tests that would confirm or rule it out")
    evidence: str = Field("", description="Supporting evidence from the articles")
    rationale: str = Field("", description=(
        "1-2 plain-language sentences for the patient, addressing them as 'you', on why this condition "
        "fits their symptoms; no medical jargon"))
    additional_symptoms_to_check: List[str] = Field(
        default_factory=list,
        description="Symptoms that, if present, would make this diagnosis more likely",
    )
    pmids: List[str] = Field(
        default_factory=list,
        description="PMIDs of the provided articles that support this condition; only PMIDs from the articles given",
    )

    @property
    def pubmed_urls(self) -> List[str]:
        return [f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" for pmid in self.pmids]

    @property
    def likelihood(self) -> str:
        """
        How well the condition fits, in words. The model's score is not a
        probability of having the disease, so it is not shown on its own.
        """
        if self.confidence >= 0.7:
            return "Strong match"
        if self.confidence >= 0.4:
            return "Possible match"
        return "Weaker match"


class ConditionList(BaseModel):
    conditions: List[Condition]


class SpecialtyInfo(BaseModel):
    primary_specialty: str = Field(description="Specialist type that usually diagnoses the condition, e.g. Geneticist")
    secondary_specialties: List[str] = Field(default_factory=list)
    reason: str = Field("", description="One plain-language sentence: why this specialist")
    what_to_look_for: List[str] = Field(
        default_factory=list, description="What makes a specialist a good fit, e.g. experience with the condition")


class Organization(BaseModel):
    name: str
    url: str = Field(description="Official homepage")
    description: str = Field("", description="One sentence: what it offers patients")


class OrganizationList(BaseModel):
    organizations: List[Organization]


class TextList(BaseModel):
    items: List[str]


# --- Tool results ------------------------------------------------------------

class Article(BaseModel):
    pmid: str
    title: str
    abstract: str
    authors: List[str] = Field(default_factory=list)
    year: str = "Unknown"
    url: str = ""


class ClinicalTrial(BaseModel):
    nct_id: str
    title: str
    description: str = ""
    status: str = ""
    eligibility: str = ""
    locations: List[str] = Field(default_factory=list)
    url: str = ""


class ResearchCenter(BaseModel):
    """A hospital or clinic running a study on the condition, from ClinicalTrials.gov"""
    name: str
    city: str = ""
    country: str = ""
    study_url: str = ""


# --- Report ------------------------------------------------------------------

class SpecialistRecommendation(SpecialtyInfo):
    condition: str
    centers: List[ResearchCenter] = Field(default_factory=list)
    centers_search_url: str = ""  # ClinicalTrials.gov search with every study site


class CommunityResources(BaseModel):
    """Patient organizations suggested by Gemini whose websites were checked to exist"""
    condition: str
    organizations: List[Organization]


class SearchWarnings(BaseModel):
    """Which searches failed, so the UI can say results are incomplete"""
    conditions_failed: bool = False
    trials_failed: bool = False
    specialists_failed: bool = False
    communities_failed: bool = False


DISCLAIMER = (
    "IMPORTANT DISCLAIMER: This report is generated by an AI system for informational purposes only. "
    "It is NOT a medical diagnosis and should NOT replace professional medical advice. "
    "Always consult with qualified healthcare providers before making any medical decisions."
)


class Report(BaseModel):
    executive_summary: str
    symptom_profile: SymptomProfile
    potential_diagnoses: List[Condition]
    specialist_recommendations: List[SpecialistRecommendation]
    clinical_trials: List[ClinicalTrial]
    trials_near_location: bool = Field(False, description="False when no trials matched the patient's location")
    next_steps: List[str]
    questions_for_doctor: List[str]
    community_resources: List[CommunityResources] = Field(default_factory=list)
    warnings: SearchWarnings = Field(default_factory=SearchWarnings)
    total_time_seconds: float = 0.0
    disclaimer: str = DISCLAIMER

    def to_markdown(self) -> str:
        """The report as a Markdown document the patient can take to a doctor"""
        lines = ["# RarePath AI report", "", f"> {self.disclaimer}", "", "## Summary", "", self.executive_summary]

        profile = self.symptom_profile
        lines += ["", "## Symptoms", ""] + [f"- {s}" for s in profile.primary_symptoms]
        for label, value in (("Timeline", profile.timeline), ("Severity", profile.severity),
                             ("Frequency", profile.frequency), ("Family history", profile.family_history)):
            if value:
                lines.append(f"- **{label}:** {value}")

        lines += ["", "## Conditions to discuss with a doctor", ""]
        if self.warnings.conditions_failed:
            lines.append("_The literature search failed; this list is incomplete._")
        for i, condition in enumerate(self.potential_diagnoses, 1):
            lines += ["", f"### {i}. {condition.name} ({condition.likelihood}, score {condition.confidence:.0%})"]
            if condition.rationale:
                lines += ["", condition.rationale]
            for label, items in (("Matching symptoms", condition.matching_symptoms),
                                 ("Tests to confirm or rule out", condition.diagnostic_tests),
                                 ("Symptoms worth checking", condition.additional_symptoms_to_check)):
                if items:
                    lines.append(f"- **{label}:** {', '.join(items)}")
            if condition.pmids:
                links = ", ".join(f"[PMID {p}]({u})" for p, u in zip(condition.pmids, condition.pubmed_urls))
                lines.append(f"- **Supporting articles:** {links}")

        lines += ["", "## Clinical trials", ""]
        if self.warnings.trials_failed:
            lines.append("_The clinical trials search failed; this list may be incomplete._\n")
        if self.clinical_trials and not self.trials_near_location:
            lines.append("_No recruiting trials were found near you; these are in other locations._\n")
        lines += [f"- [{t.title}]({t.url}) ({t.nct_id}, {t.status})" for t in self.clinical_trials]

        lines += ["", "## Specialists"]
        if self.warnings.specialists_failed:
            lines += ["", "_The specialists search failed; this section may be incomplete._"]
        for spec in self.specialist_recommendations:
            lines += ["", f"### {spec.condition}", "", f"**See a {spec.primary_specialty}.** {spec.reason}".rstrip()]
            if spec.secondary_specialties:
                lines.append(f"- **Also involved:** {', '.join(spec.secondary_specialties)}")
            if spec.what_to_look_for:
                lines.append(f"- **What to look for:** {'; '.join(spec.what_to_look_for)}")
            if spec.centers:
                lines += ["", "Centers near you with studies on this condition:"]
                lines += [f"- [{c.name}]({c.study_url}), {', '.join(p for p in (c.city, c.country) if p)}"
                          for c in spec.centers]
            if spec.centers_search_url:
                lines.append(f"\n[All study sites on ClinicalTrials.gov]({spec.centers_search_url})")

        lines += ["", "## Patient organizations"]
        if self.warnings.communities_failed:
            lines += ["", "_The patient organizations search failed; this section may be incomplete._"]
        for community in self.community_resources:
            lines += ["", f"### {community.condition}", ""]
            lines += [f"- [{o.name}]({o.url}): {o.description}".rstrip(": ") for o in community.organizations]
        if self.community_resources:
            lines += ["", "_Suggested by AI; every website was checked to exist._"]

        lines += ["", "## Next steps", ""] + [f"- {step}" for step in self.next_steps]
        lines += ["", "## Questions for your doctor", ""] + [f"- {q}" for q in self.questions_for_doctor]
        return "\n".join(lines) + "\n"
