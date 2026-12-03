"""
RarePath AI - Streamlit Web Interface
A user-friendly web interface for the rare disease diagnostic assistant
"""

import asyncio
import uuid

import streamlit as st

from agents.symptom_aggregator import with_follow_up_answers
from config import Config
from utils.usage_limiter import UsageLimiter

# Page configuration
st.set_page_config(
    page_title="RarePath AI - Rare Disease Diagnostic Assistant",
    page_icon="🏥",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS for beautiful styling
st.markdown("""
<style>
    .main-header {
        font-size: 2.5rem;
        color: #1f77b4;
        text-align: center;
        margin-bottom: 0.5rem;
    }
    .sub-header {
        text-align: center;
        color: #666;
        margin-bottom: 2rem;
    }
    .stButton>button {
        width: 100%;
        background-color: #1f77b4;
        color: white;
        font-size: 1.1rem;
        padding: 0.75rem;
        border-radius: 8px;
    }
    .stButton>button:hover {
        background-color: #1557a0;
    }
    .symptom-box {
        background-color: #f0f8ff;
        padding: 1.5rem;
        border-radius: 10px;
        border-left: 4px solid #1f77b4;
        margin: 1rem 0;
    }
    .result-card {
        background-color: #f9f9f9;
        padding: 1.5rem;
        border-radius: 10px;
        margin: 1rem 0;
        border-left: 4px solid #28a745;
    }
</style>
""", unsafe_allow_html=True)

# Initialize session state. The page moves through three stages:
# "describe" (symptoms text) -> "follow_up" (clarifying questions) -> "report"
if 'stage' not in st.session_state:
    st.session_state.stage = "describe"
if 'results' not in st.session_state:
    st.session_state.results = None
if 'session_id' not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())

def start_over():
    for key in ('results', 'error', 'symptoms', 'journey_input', 'journey_symptoms'):
        st.session_state[key] = None
    st.session_state.stage = "describe"

@st.cache_resource
def get_usage_limiter() -> UsageLimiter:
    """Shared by all sessions of this server process"""
    return UsageLimiter(
        per_client=Config.JOURNEYS_PER_CLIENT_PER_HOUR,
        global_limit=Config.JOURNEYS_PER_INSTANCE_PER_HOUR,
    )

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

def show_sources(sources):
    """List the web pages a grounded answer relied on"""
    if sources:
        st.markdown("**Sources:** " + " · ".join(f"[{source.title}]({source.url})" for source in sources[:8]))

# Main UI
st.markdown('<h1 class="main-header">RarePath AI</h1>', unsafe_allow_html=True)
st.markdown('<p class="sub-header">Rare Disease Diagnostic Assistant powered by AI Agents</p>', unsafe_allow_html=True)

# Sidebar
with st.sidebar:
    st.header("About RarePath AI")
    st.markdown("""
    RarePath AI uses advanced multi-agent AI systems to:
    
    - 📋 **Analyze your symptoms** comprehensively
    - 🔬 **Search medical literature** for rare diseases
    - 👨‍⚕️ **Find specialist doctors** in your area
    - 🧪 **Match clinical trials** you may qualify for
    - 🤝 **Connect you with** patient communities
    
    **Built for the Google - Kaggle Agents Intensive Capstone**
    """)
    
    st.divider()
    
    st.header("⚙️ Settings")
    location = st.text_input(
        "Your Location",
        value="United States",
        help="Enter your city/state/country to find local specialists"
    )
    
    st.divider()
    
    st.markdown("""
    ⚠️ **Medical Disclaimer**
    
    This is NOT a medical diagnosis tool. Always consult qualified healthcare professionals.
    """)

# Check API key
if not Config.GEMINI_API_KEY:
    st.error("❌ GEMINI_API_KEY not found! Please set it in your .env file")
    st.stop()

# Main content area
if st.session_state.get('error'):
    st.error(f"❌ Error during analysis: {st.session_state.error}")
    st.info("💡 Please wait a few moments and try again.")
    if st.button("🔄 Start over"):
        start_over()
        st.rerun()
    st.stop()

if st.session_state.stage == "describe":
    st.markdown("### Describe Your Symptoms")
    
    st.markdown("""
    Please provide detailed information about your symptoms. Include:
    - When did symptoms start?
    - How severe are they?
    - How often do they occur?
    - Any family history of similar conditions?
    - Previous diagnoses or test results?
    """)
    
    patient_input = st.text_area(
        "Enter your symptoms here:",
        height=200,
        placeholder="""Example:
I've been experiencing chronic joint pain and hypermobility for the past 3 years.
My joints frequently dislocate, especially my shoulders and knees. I also have
extremely stretchy skin and bruise very easily. I'm constantly fatigued and have
frequent headaches. My mother had similar symptoms."""
    )
    
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        if st.button("Start Diagnostic Analysis", type="primary"):
            if not patient_input or len(patient_input) < 20:
                st.error("Please provide a more detailed description of your symptoms (at least 20 characters)")
            elif (wait := get_usage_limiter().try_acquire(client_key())) is not None:
                st.error(f"⏳ Usage limit reached. Please try again in about {max(1, round(wait / 60))} minutes.")
            else:
                st.session_state.patient_input = patient_input
                try:
                    with st.spinner("📋 Reading your symptoms..."):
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

elif st.session_state.stage == "follow_up":
    symptoms = st.session_state.symptoms
    st.markdown("### A few questions to refine the analysis")
    st.markdown(f"**Symptoms identified so far:** {', '.join(symptoms.primary_symptoms) or 'none yet'}")
    st.caption("Answer what you can and leave the rest blank. Your answers make the search more precise.")

    with st.form("follow_up"):
        answers = {
            question: st.text_input(question, key=f"answer_{i}")
            for i, question in enumerate(symptoms.questions_to_ask[:5])
        }
        col1, col2 = st.columns(2)
        with col1:
            continue_clicked = st.form_submit_button("Continue analysis", type="primary")
        with col2:
            skip_clicked = st.form_submit_button("Skip questions")

    if continue_clicked or skip_clicked:
        patient_input = st.session_state.patient_input
        journey_input = with_follow_up_answers(patient_input, {} if skip_clicked else answers)
        st.session_state.journey_input = journey_input
        # Answers change the description, so it is analyzed again; otherwise reuse the profile
        st.session_state.journey_symptoms = symptoms if journey_input == patient_input else None
        st.session_state.stage = "report"
        st.rerun()

else:
    st.markdown("### Your Symptoms")
    st.text_area(
        "Symptoms being analyzed:",
        value=st.session_state.journey_input,
        height=150,
        disabled=True
    )

    if st.session_state.results is None:
        with st.status("🔬 Analyzing your symptoms... This usually takes under a minute.", expanded=True) as status:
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
                status.update(label="✅ Analysis complete!", state="complete", expanded=False)
            except Exception as e:
                status.update(label="❌ Analysis failed", state="error")
                st.session_state.error = str(e)
                st.rerun()

    # Display results
    report = st.session_state.results
    if report:
        warnings = report.warnings

        st.markdown("---")
        st.markdown("## Diagnostic Report")

        if report.executive_summary:
            st.markdown("### Executive Summary")
            st.info(report.executive_summary)

        st.markdown("### Potential Conditions")
        if warnings.conditions_failed:
            st.warning("⚠️ The literature search failed, so this list is incomplete. Please wait a minute and try again.")
        if report.potential_diagnoses:
            for i, condition in enumerate(report.potential_diagnoses[:5], 1):
                with st.expander(f"{i}. {condition.name}", expanded=(i == 1)):
                    st.metric("Confidence", f"{condition.confidence:.0%}")
                    if condition.rationale:
                        st.markdown(condition.rationale)
                    if condition.matching_symptoms:
                        st.markdown("**Matching Symptoms:**")
                        for symptom in condition.matching_symptoms:
                            st.markdown(f"- {symptom}")
                    if condition.diagnostic_tests:
                        st.markdown("**Recommended Tests:**")
                        for test in condition.diagnostic_tests:
                            st.markdown(f"- {test}")
                    if condition.additional_symptoms_to_check:
                        st.markdown("**Symptoms worth checking:**")
                        for symptom in condition.additional_symptoms_to_check:
                            st.markdown(f"- {symptom}")
                    if condition.pmids:
                        links = ", ".join(
                            f"[PMID {pmid}]({url})" for pmid, url in zip(condition.pmids, condition.pubmed_urls)
                        )
                        st.markdown(f"**Supporting articles:** {links}")
                    else:
                        st.caption("No supporting article was cited for this condition.")
        else:
            st.info("No specific conditions identified. Please consult with a healthcare provider for further evaluation.")

        st.markdown("### Relevant Clinical Trials")
        if warnings.trials_failed:
            st.warning("⚠️ The clinical trials search failed. Please try again later.")
        if report.clinical_trials:
            if not report.trials_near_location:
                st.caption(f"No recruiting trials found near {location}; showing trials in other locations.")
            for i, trial in enumerate(report.clinical_trials[:5], 1):
                with st.expander(f"Trial {i}: {trial.title or 'Clinical Trial'}"):
                    col1, col2 = st.columns(2)
                    with col1:
                        if trial.status:
                            st.markdown(f"**Status:** {trial.status}")
                        if trial.nct_id:
                            st.markdown(f"**ID:** {trial.nct_id}")
                    with col2:
                        if trial.url:
                            st.markdown(f"[View on ClinicalTrials.gov]({trial.url})")
                    if trial.locations:
                        st.markdown("**Locations:**")
                        for loc in trial.locations[:3]:
                            st.markdown(f"- {loc}")
        else:
            st.info("No clinical trials found matching your symptoms.")

        st.markdown("### Specialist Recommendations")
        if warnings.specialists_failed:
            st.warning("⚠️ The specialist search failed. Please try again in a moment.")
        if report.specialist_recommendations:
            st.caption("Found with web search: verify names and contact details before relying on them.")
            for spec in report.specialist_recommendations[:3]:
                st.markdown(f"**{spec.condition}**")
                st.markdown(spec.recommendations)
                show_sources(spec.sources)
                st.markdown("---")
        else:
            st.info("General recommendation: Consult with your primary care physician for specialist referrals.")

        st.markdown("### Community Resources")
        if warnings.communities_failed:
            st.warning("⚠️ The community resources search failed. Please try again later.")
        if report.community_resources:
            for community in report.community_resources[:3]:
                with st.expander(f"Resources for {community.condition}"):
                    st.markdown(community.resources)
                    show_sources(community.sources)
        elif not warnings.communities_failed:
            st.info("No community resources found for the identified conditions.")

        st.markdown("### Recommended Next Steps")
        for step in report.next_steps:
            step = step.strip()
            # Keep the model's own numbering ("1. ...") instead of adding a bullet
            st.markdown(step if step[:1].isdigit() and '. ' in step[:4] else f"- {step}")

        if report.questions_for_doctor:
            st.markdown("### Questions to Ask Your Doctor")
            for question in report.questions_for_doctor:
                st.markdown(f"- {question}")

        st.markdown("---")
        st.warning(f"⚠️ {report.disclaimer}")

        st.download_button(
            "📄 Download report (Markdown)",
            data=report.to_markdown(),
            file_name="rarepath-report.md",
            mime="text/markdown",
        )

        st.markdown("---")
        col1, col2, col3 = st.columns([1, 2, 1])
        with col2:
            if st.button("Start New Analysis"):
                start_over()
                st.rerun()

# Footer
st.markdown("---")
st.markdown("""
<div style='text-align: center; color: #666; padding: 2rem;'>
    <p>RarePath AI - Empowering patients with rare disease information</p>
    <p style='font-size: 0.9rem;'>Built with Multi-Agent AI Systems | Google - Kaggle Agents Intensive Capstone Project</p>
</div>
""", unsafe_allow_html=True)
