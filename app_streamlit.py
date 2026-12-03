"""
RarePath AI - Streamlit web interface

The page moves through three stages kept in st.session_state.stage:
"describe" (symptoms) -> "follow_up" (clarifying questions) -> "report".
"""

import asyncio
import uuid
from typing import List

import streamlit as st

from agents.symptom_aggregator import with_follow_up_answers
from config import Config
from evaluation.metrics import load_cases
from models import Condition, Report
from utils.usage_limiter import UsageLimiter

st.set_page_config(
    page_title="RarePath AI - Rare disease symptom navigator",
    page_icon="🧬",
    layout="centered",
    initial_sidebar_state="collapsed",
)

st.markdown("""
<style>
    .block-container { padding-top: 2.5rem; max-width: 760px; }
    .rp-brand { font-size: 0.95rem; font-weight: 700; color: #0F766E; letter-spacing: 0.02em; }
    .rp-title { font-size: 2.1rem; font-weight: 750; line-height: 1.2; margin: 0.25rem 0 0.5rem; }
    .rp-lead { font-size: 1.08rem; color: #475569; margin-bottom: 1.25rem; }
    .rp-steps { display: flex; gap: 0.5rem; margin: 0.25rem 0 1.5rem; flex-wrap: wrap; }
    .rp-step { font-size: 0.85rem; padding: 0.3rem 0.75rem; border-radius: 999px;
               background: #F2F7F6; color: #64748B; border: 1px solid #D9E4E2; }
    .rp-step.done { color: #0F766E; }
    .rp-step.active { background: #0F766E; color: #FFFFFF; border-color: #0F766E; font-weight: 600; }
    .rp-features { display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.75rem; margin-bottom: 1.5rem; }
    .rp-feature { background: #F2F7F6; border-radius: 0.75rem; padding: 0.85rem; font-size: 0.9rem; color: #334155; }
    .rp-feature b { display: block; color: #1E293B; margin-bottom: 0.2rem; }
    [data-testid="stHeaderActionElements"] { display: none; }
    /* Hide what the previous step drew while a long analysis runs, instead of greying it out */
    [data-stale="true"] { display: none !important; }
    .rp-footer { text-align: center; color: #94A3B8; font-size: 0.8rem; padding: 2.5rem 0 1rem; }
    @media (max-width: 640px) { .rp-features { display: none; } .rp-title { font-size: 1.7rem; } }
</style>
""", unsafe_allow_html=True)

STEPS = {"describe": "1 · Describe", "follow_up": "2 · Questions", "report": "3 · Report"}

# Example patients from the evaluation set, labelled without naming the diagnosis
EXAMPLES = {
    "Loose joints & stretchy skin": "eds",
    "Racing heart when standing": "pots",
    "Droopy eyelids & tiring muscles": "myasthenia",
}

LIKELIHOOD_COLORS = {"Strong match": "green", "Possible match": "orange", "Weaker match": "gray"}

if 'stage' not in st.session_state:
    st.session_state.stage = "describe"
if 'results' not in st.session_state:
    st.session_state.results = None
if 'session_id' not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())


# --- Helpers -----------------------------------------------------------------

def start_over(keep_description: bool = False):
    for key in ('results', 'error', 'symptoms', 'journey_input', 'journey_symptoms'):
        st.session_state[key] = None
    # Streamlit drops a widget's value once it is no longer shown, so restore it from the saved input
    st.session_state.symptoms_text = st.session_state.get('patient_input', "") if keep_description else ""
    st.session_state.stage = "describe"


@st.cache_resource
def get_usage_limiter() -> UsageLimiter:
    """Shared by all sessions of this server process"""
    return UsageLimiter(
        per_client=Config.JOURNEYS_PER_CLIENT_PER_HOUR,
        global_limit=Config.JOURNEYS_PER_INSTANCE_PER_HOUR,
    )


@st.cache_data
def example_descriptions() -> dict:
    cases = {case.id: case.description for case in load_cases()}
    return {label: cases[case_id] for label, case_id in EXAMPLES.items()}


def get_session_orchestrator():
    """
    One orchestrator per browser session. Its agents and memory hold the
    patient's health data, so it must never be shared between users.
    """
    if 'orchestrator' not in st.session_state:
        from agents.orchestrator import RarePathOrchestrator
        st.session_state.orchestrator = RarePathOrchestrator(Config.GEMINI_API_KEY)
    return st.session_state.orchestrator


def client_key() -> str:
    """
    Identify the client for usage limits: the address the proxy appended last
    to X-Forwarded-For (Cloud Run), else the socket address, else the session.
    """
    forwarded = st.context.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return st.context.ip_address or st.session_state.session_id


def run_async(coroutine):
    """Run one coroutine on a fresh event loop (Streamlit scripts are synchronous)"""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coroutine)
    finally:
        loop.close()


def friendly_error(error: str) -> str:
    """What went wrong, in words a patient understands"""
    if "503" in error or "UNAVAILABLE" in error or "overloaded" in error.lower():
        return "The AI service is very busy right now. Please try again in a minute or two."
    if "429" in error or "RESOURCE_EXHAUSTED" in error:
        return "The demo has reached its AI usage limit for now. Please try again later."
    if "API key" in error or "PERMISSION_DENIED" in error:
        return "The demo is not configured correctly. Please let the maintainers know."
    return "Something went wrong while analyzing your symptoms. Please try again."


def stepper(current: str):
    keys = list(STEPS)
    pills = []
    for key, label in STEPS.items():
        state = "active" if key == current else "done" if keys.index(key) < keys.index(current) else ""
        pills.append(f'<span class="rp-step {state}">{label}</span>')
    st.markdown(f'<div class="rp-steps">{"".join(pills)}</div>', unsafe_allow_html=True)


def chips(items: List[str], color: str = "blue"):
    if items:
        with st.container(horizontal=True, gap="small"):
            for item in items:
                st.badge(item, color=color)


def use_example():
    label = st.session_state.example
    if label:
        st.session_state.symptoms_text = example_descriptions()[label]
    st.session_state.example = None


def region(location: str) -> str:
    """The country part of "Madrid, Spain": centers are searched country-wide"""
    return location.split(",")[-1].strip() or location


def place(*parts: str) -> str:
    return ", ".join(part for part in parts if part)


# --- Report sections -----------------------------------------------------------

def show_condition(rank: int, condition: Condition):
    with st.container(border=True):
        st.markdown(f"#### {rank}. {condition.name}")
        st.badge(condition.likelihood, color=LIKELIHOOD_COLORS[condition.likelihood],
                 help=f"Match score from the AI: {condition.confidence:.0%}. This is not the chance "
                      "that you have the condition.")
        if condition.rationale:
            st.markdown(condition.rationale)
        if condition.matching_symptoms:
            st.caption("Explains these symptoms")
            chips(condition.matching_symptoms, "green")
        if condition.diagnostic_tests or condition.additional_symptoms_to_check:
            with st.expander("Tests and other signs to discuss"):
                if condition.diagnostic_tests:
                    st.markdown("**Tests that can confirm or rule it out**")
                    st.markdown("\n".join(f"- {test}" for test in condition.diagnostic_tests))
                if condition.additional_symptoms_to_check:
                    st.markdown("**Other symptoms that would make it more likely**")
                    st.markdown("\n".join(f"- {s}" for s in condition.additional_symptoms_to_check))
        if condition.pmids:
            shown = 3
            links = " · ".join(f"[PMID {p}]({u})" for p, u in list(zip(condition.pmids, condition.pubmed_urls))[:shown])
            more = len(condition.pmids) - shown
            st.markdown(f"📚 **Research:** {links}" + (f" · and {more} more in the downloaded report" if more > 0 else ""))
        else:
            st.caption("No research article was cited for this condition.")


def show_conditions(report: Report):
    if report.warnings.conditions_failed:
        st.warning("The literature search failed, so this list may be incomplete. Please try again in a minute.")
    if not report.potential_diagnoses:
        st.info("We couldn't find research matching this description. Try again adding more detail: when "
                "it started, how it has changed, other symptoms, family history and any test results. "
                "A primary care doctor is also a good place to start.")
    for rank, condition in enumerate(report.potential_diagnoses[:5], 1):
        show_condition(rank, condition)


def show_specialists(report: Report, location: str):
    if report.warnings.specialists_failed:
        st.warning("The specialist search failed. Please try again in a minute.")
    if not report.specialist_recommendations:
        st.info("Ask your primary care doctor for a referral to the right specialist.")
    for spec in report.specialist_recommendations:
        with st.container(border=True):
            st.caption(spec.condition)
            st.markdown(f"#### See a {spec.primary_specialty}")
            if spec.reason:
                st.markdown(spec.reason)
            if spec.secondary_specialties:
                st.caption("Other specialists who may be involved")
                chips(spec.secondary_specialties, "gray")
            if spec.what_to_look_for:
                st.markdown("**What to look for**\n" + "\n".join(f"- {item}" for item in spec.what_to_look_for))
            if spec.centers:
                st.markdown(f"**Centers in {region(location)} with studies on this condition**")
                st.markdown("\n".join(
                    f"- [{c.name}]({c.study_url}) · {place(c.city, c.country)}" for c in spec.centers))
            elif spec.centers_search_url:
                st.caption(f"No study sites were found in {region(location)}.")
            if spec.centers_search_url:
                st.markdown(f"[See all study sites on ClinicalTrials.gov ↗]({spec.centers_search_url})")
    if any(spec.centers for spec in report.specialist_recommendations):
        st.caption("Centers come from ClinicalTrials.gov: they have run studies on the condition. "
                   "Call ahead to check they see new patients.")


def show_trials(report: Report, location: str):
    if report.warnings.trials_failed:
        st.warning("The clinical trials search failed. Please try again in a minute.")
    if not report.clinical_trials:
        st.info("No recruiting clinical trials were found for these conditions right now.")
        return
    if not report.trials_near_location:
        st.caption(f"No recruiting trials were found near {location}, so these are in other locations.")
    for trial in report.clinical_trials[:5]:
        with st.container(border=True):
            st.markdown(f"**[{trial.title or trial.nct_id}]({trial.url})**")
            with st.container(horizontal=True, gap="small"):
                st.badge(trial.status.replace("_", " ").capitalize() or "Unknown status", color="blue")
                st.badge(trial.nct_id, color="gray")
            if trial.locations:
                st.caption("📍 " + " · ".join(trial.locations[:3]))


def show_support(report: Report):
    if report.warnings.communities_failed:
        st.warning("The patient organizations search failed. Please try again in a minute.")
    if not report.community_resources:
        if not report.warnings.communities_failed:
            st.info("No patient organizations were found for these conditions.")
        return
    for community in report.community_resources:
        st.caption(community.condition)
        for org in community.organizations:
            with st.container(border=True):
                st.markdown(f"**[{org.name}]({org.url})**")
                if org.description:
                    st.markdown(org.description)
    st.caption("Suggested by AI. Every website was checked to exist, but review the organization yourself.")


def show_next_steps(report: Report):
    st.markdown("#### What to do next")
    st.markdown("\n".join(f"{i}. {step.lstrip('0123456789. ')}" for i, step in enumerate(report.next_steps, 1)))
    if report.questions_for_doctor:
        st.markdown("#### Questions to ask your doctor")
        st.markdown("\n".join(f"- {question}" for question in report.questions_for_doctor))
    profile = report.symptom_profile
    with st.expander("How we understood your symptoms"):
        chips(profile.primary_symptoms)
        for label, value in (("Timeline", profile.timeline), ("Severity", profile.severity),
                             ("Frequency", profile.frequency), ("Family history", profile.family_history)):
            if value:
                st.markdown(f"**{label}:** {value}")


def show_report(report: Report, location: str):
    st.markdown('<div class="rp-title">Your report</div>', unsafe_allow_html=True)
    st.caption(f"Ready in {report.total_time_seconds:.0f} seconds · Not a diagnosis: take it to your doctor")

    with st.container(horizontal=True, gap="small"):
        st.download_button("Download report", data=report.to_markdown(), file_name="rarepath-report.md",
                           mime="text/markdown", type="primary", icon=":material/download:")
        if st.button("New analysis", icon=":material/restart_alt:"):
            start_over()
            st.rerun()

    if report.executive_summary:
        with st.container(border=True):
            st.markdown(report.executive_summary)

    trials_label = f"Trials ({len(report.clinical_trials)})" if report.clinical_trials else "Trials"
    tabs = st.tabs([f"Conditions ({len(report.potential_diagnoses[:5])})", "Specialists", trials_label,
                    "Support", "Next steps"])
    with tabs[0]:
        show_conditions(report)
    with tabs[1]:
        show_specialists(report, location)
    with tabs[2]:
        show_trials(report, location)
    with tabs[3]:
        show_support(report)
    with tabs[4]:
        show_next_steps(report)

    st.info(f"**{report.disclaimer}**", icon=":material/info:")


# --- Page ----------------------------------------------------------------------

st.markdown('<div class="rp-brand">🧬 RarePath AI</div>', unsafe_allow_html=True)

if not Config.GEMINI_API_KEY:
    st.error("GEMINI_API_KEY is not set. Add it to your .env file or the app's secrets.")
    st.stop()

if st.session_state.get('error'):
    st.error(friendly_error(st.session_state.error), icon=":material/error:")
    with st.expander("Technical details"):
        st.code(st.session_state.error, language=None)
    if st.button("Start over", type="primary"):
        start_over(keep_description=True)
        st.rerun()
    st.stop()

stage = st.session_state.stage

if stage == "describe":
    st.markdown('<div class="rp-title">Make sense of unexplained symptoms</div>', unsafe_allow_html=True)
    st.markdown('<div class="rp-lead">Describe what you are going through. RarePath searches medical research '
                'and gives you a clear, cited summary to take to your doctor.</div>', unsafe_allow_html=True)
    st.markdown("""
    <div class="rp-features">
      <div class="rp-feature"><b>🔬 Possible conditions</b>Rare diseases that fit, backed by PubMed research</div>
      <div class="rp-feature"><b>👩‍⚕️ Who to see</b>The right specialist and centers near you</div>
      <div class="rp-feature"><b>🤝 Support</b>Clinical trials and patient organizations</div>
    </div>
    """, unsafe_allow_html=True)
    stepper(stage)

    st.text_area(
        "Describe your symptoms",
        key="symptoms_text",
        height=180,
        placeholder="For example: For three years my joints have dislocated easily, my skin bruises "
                    "without reason and I'm always tired. My mother has similar problems.",
        help="Include when it started, how often it happens, how severe it is, family history and any tests.",
    )
    st.pills("Or try an example", list(EXAMPLES), key="example", on_change=use_example)
    st.text_input("Your location", value="United States", key="location",
                  placeholder="City, country", help="Used to find specialists, centers and trials near you.")

    if st.button("Analyze my symptoms", type="primary", width="stretch", icon=":material/arrow_forward:"):
        patient_input = st.session_state.symptoms_text.strip()
        if len(patient_input) < 20:
            st.error("Please describe your symptoms in a bit more detail (at least 20 characters).")
        elif (wait := get_usage_limiter().try_acquire(client_key())) is not None:
            st.error(f"Usage limit reached. Please try again in about {max(1, round(wait / 60))} minutes.")
        else:
            st.session_state.patient_input = patient_input
            st.session_state.report_location = st.session_state.location.strip() or "United States"
            try:
                with st.spinner("Reading your symptoms..."):
                    symptoms = run_async(get_session_orchestrator().analyze_symptoms(
                        patient_input, st.session_state.session_id))
            except Exception as e:
                st.session_state.error = str(e)
                st.rerun()
            st.session_state.symptoms = symptoms
            if symptoms.questions_to_ask:
                st.session_state.stage = "follow_up"
            else:
                st.session_state.journey_input = patient_input
                st.session_state.journey_symptoms = symptoms
                st.session_state.stage = "report"
            st.rerun()

    st.caption("🔒 RarePath does not save your description. It is sent to Google's Gemini AI to write the "
               "report, and on the free tier Google may use it to improve its products, so please leave out "
               "your name and other identifying details.")

elif stage == "follow_up":
    symptoms = st.session_state.symptoms
    st.markdown('<div class="rp-title">A few quick questions</div>', unsafe_allow_html=True)
    st.markdown('<div class="rp-lead">Answering them makes the search more precise. '
                'Skip any you are unsure about.</div>', unsafe_allow_html=True)
    stepper(stage)

    st.caption("Symptoms we picked up")
    chips(symptoms.primary_symptoms)

    with st.form("follow_up", border=False):
        answers = {
            question: st.text_input(question, key=f"answer_{i}")
            for i, question in enumerate(symptoms.questions_to_ask[:5])
        }
        with st.container(horizontal=True, gap="small"):
            continue_clicked = st.form_submit_button("Continue analysis", type="primary",
                                                     icon=":material/arrow_forward:")
            skip_clicked = st.form_submit_button("Skip questions")

    if st.button("Edit my description", type="tertiary", icon=":material/edit:"):
        start_over(keep_description=True)
        st.rerun()

    if continue_clicked or skip_clicked:
        patient_input = st.session_state.patient_input
        journey_input = with_follow_up_answers(patient_input, {} if skip_clicked else answers)
        st.session_state.journey_input = journey_input
        # Answers change the description, so it is analyzed again; otherwise reuse the profile
        st.session_state.journey_symptoms = symptoms if journey_input == patient_input else None
        st.session_state.stage = "report"
        st.rerun()

else:
    stepper(stage)
    location = st.session_state.get('report_location', "United States")

    if st.session_state.results is None:
        progress_slot = st.empty()
        with progress_slot.status("Searching medical research for you... this usually takes under a minute.",
                       expanded=True) as status:
            def show_progress(message: str):
                status.update(label=message)
                st.write(message)

            try:
                st.session_state.results = run_async(get_session_orchestrator().run_diagnostic_journey(
                    patient_input=st.session_state.journey_input,
                    session_id=st.session_state.session_id,
                    patient_location=location,
                    on_progress=show_progress,
                    symptoms=st.session_state.journey_symptoms,
                ))
            except Exception as e:
                status.update(label="Analysis failed", state="error")
                st.session_state.error = str(e)
                st.rerun()
        progress_slot.empty()

    if st.session_state.results:
        show_report(st.session_state.results, location)

st.markdown('<div class="rp-footer">RarePath AI is an open-source research project, not a medical device. '
            'Built for the Google × Kaggle AI Agents Intensive.</div>', unsafe_allow_html=True)
