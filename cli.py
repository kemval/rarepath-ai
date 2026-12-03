"""
RarePath AI - command line interface

Usage:
    python cli.py                        # describe your symptoms and answer follow-up questions
    python cli.py --demo                 # run the built-in example case
    python cli.py --markdown report.md   # also save the report as Markdown
"""

import argparse
import asyncio
from typing import Dict, List

from agents.orchestrator import RarePathOrchestrator
from agents.symptom_aggregator import with_follow_up_answers
from config import Config
from models import Report

DEMO_INPUT = """I've been experiencing chronic joint pain and hypermobility for the past 3 years.
My joints frequently dislocate, especially my shoulders and knees. I also have
extremely stretchy skin and bruise very easily. I'm constantly fatigued and have
frequent headaches. My mother had similar symptoms. Multiple doctors have told me
it's just anxiety or fibromyalgia, but I know something else is wrong."""


def read_symptoms() -> str:
    """Read a multi-line description; an empty line ends the input"""
    print("\n📝 Please describe your symptoms in detail.")
    print("   Include: when they started, severity, frequency, family history, etc.")
    print("   (Press Enter on an empty line when finished)\n")

    lines = []
    while True:
        line = input()
        if line == "" and lines:
            break
        lines.append(line)
    return "\n".join(lines).strip()


def ask_follow_up(questions: List[str]) -> Dict[str, str]:
    """Ask the clarifying questions; an empty answer skips one"""
    print("\n❓ A few questions to refine the analysis (press Enter to skip any):")
    return {question: input(f"\n{question}\n> ") for question in questions}


def section(title: str):
    print(f"\n\n{title}")
    print("-" * 80)


def display_report(report: Report):
    """Print the diagnostic report"""
    warnings = report.warnings

    print("\n" + "=" * 80)
    print("📊 YOUR COMPREHENSIVE DIAGNOSTIC REPORT")
    print("=" * 80)

    section("📝 EXECUTIVE SUMMARY")
    print(report.executive_summary)

    section("🔍 POTENTIAL RARE DISEASE DIAGNOSES")
    if warnings.conditions_failed:
        print("⚠️  Literature search failed; results are incomplete. Try again in a minute.")
    for i, diagnosis in enumerate(report.potential_diagnoses[:5], 1):
        print(f"\n{i}. {diagnosis.name}")
        print(f"   {diagnosis.likelihood} (score {diagnosis.confidence:.0%})")
        if diagnosis.rationale:
            print(f"   Why: {diagnosis.rationale}")
        if diagnosis.matching_symptoms:
            print(f"   Matching Symptoms: {', '.join(diagnosis.matching_symptoms)}")
        if diagnosis.diagnostic_tests:
            print(f"   Recommended Tests: {', '.join(diagnosis.diagnostic_tests)}")
        for url in diagnosis.pubmed_urls:
            print(f"   Source: {url}")
    if not report.potential_diagnoses:
        print("No specific conditions identified. Please consult with your doctor.")

    section("👨‍⚕️ SPECIALIST RECOMMENDATIONS")
    if warnings.specialists_failed:
        print("⚠️  Specialist search failed. Try again in a minute.")
    for spec in report.specialist_recommendations[:5]:
        print(f"\nFor {spec.condition}: see a {spec.primary_specialty}. {spec.reason}".rstrip())
        if spec.secondary_specialties:
            print(f"   Also involved: {', '.join(spec.secondary_specialties)}")
        for center in spec.centers:
            print(f"   • {center.name} ({', '.join(p for p in (center.city, center.country) if p)}) - {center.study_url}")
        if spec.centers_search_url:
            print(f"   More study sites: {spec.centers_search_url}")
    if not report.specialist_recommendations:
        print("Consult with your primary care physician for specialist referrals.")

    section("🔬 RELEVANT CLINICAL TRIALS")
    if warnings.trials_failed:
        print("⚠️  Clinical trials search failed. Try again in a minute.")
    if report.clinical_trials and not report.trials_near_location:
        print("No recruiting trials found near your location; showing trials in other locations.")
    for i, trial in enumerate(report.clinical_trials[:3], 1):
        print(f"\n{i}. {trial.title}")
        print(f"   Status: {trial.status or 'Unknown'}")
        print(f"   NCT ID: {trial.nct_id}")
        print(f"   URL: {trial.url}")
        if trial.locations:
            print(f"   Locations: {', '.join(trial.locations[:3])}")
    if not report.clinical_trials:
        print("No active clinical trials found at this time.")

    section("🤝 PATIENT ORGANIZATIONS")
    if warnings.communities_failed:
        print("⚠️  Patient organizations search failed. Try again in a minute.")
    for comm in report.community_resources[:3]:
        print(f"\nFor {comm.condition}:")
        for org in comm.organizations:
            print(f"   • {org.name} - {org.url}")
            if org.description:
                print(f"     {org.description}")
    if report.community_resources:
        print("\n(Suggested by AI; every website was checked to exist.)")
    if not report.community_resources:
        print("Search for patient advocacy groups related to your conditions.")

    section("📋 RECOMMENDED NEXT STEPS")
    for i, step in enumerate(report.next_steps, 1):
        print(f"{i}. {step}")

    section("❓ QUESTIONS TO ASK YOUR DOCTOR")
    for i, question in enumerate(report.questions_for_doctor, 1):
        print(f"{i}. {question}")

    section("⚠️  IMPORTANT DISCLAIMER")
    print(report.disclaimer)

    print("\n" + "=" * 80)
    print("Report complete. Save this information to share with your healthcare providers.")
    print("=" * 80)


async def main():
    parser = argparse.ArgumentParser(description="RarePath AI - rare disease diagnostic assistant")
    parser.add_argument("--demo", action="store_true", help="run the built-in example case")
    parser.add_argument("--location", help="city, state or country used to find specialists")
    parser.add_argument("--markdown", metavar="PATH", help="also save the report as a Markdown file")
    args = parser.parse_args()

    if not Config.GEMINI_API_KEY:
        print("❌ Error: GEMINI_API_KEY not found. Create a .env file with your API key.")
        return

    print("🏥 RarePath AI - Rare Disease Diagnostic Assistant")
    print("=" * 60)

    if args.demo:
        patient_input = DEMO_INPUT
        print(f"\nDemo patient case:\n{patient_input}")
    else:
        patient_input = read_symptoms()
        if len(patient_input) < 10:
            print("\n❌ Please provide a detailed description of your symptoms.")
            return

    location = args.location
    if location is None:
        location = "United States" if args.demo else input("\nWhat's your location (city, state, or country)? ")
    location = location.strip() or "United States"

    print("\n" + "=" * 60)
    orchestrator = RarePathOrchestrator(Config.GEMINI_API_KEY)
    try:
        print("📋 Analyzing your symptoms...")
        symptoms = await orchestrator.analyze_symptoms(patient_input)
        if symptoms.questions_to_ask and not args.demo:
            journey_input = with_follow_up_answers(patient_input, ask_follow_up(symptoms.questions_to_ask[:5]))
            if journey_input != patient_input:
                patient_input, symptoms = journey_input, None  # analyze again with the answers
        report = await orchestrator.run_diagnostic_journey(
            patient_input, patient_location=location, on_progress=print, symptoms=symptoms
        )
    except Exception as e:
        print(f"\n❌ Error during diagnostic journey: {e}")
        print("\n💡 Troubleshooting tips:")
        print("  • Check your internet connection")
        print("  • Verify your Gemini API key is valid and has quota remaining")
        print("  • If you hit rate limits, wait a few minutes and try again")
        raise SystemExit(1)

    display_report(report)
    orchestrator.logger.print_summary()
    if args.markdown:
        with open(args.markdown, "w", encoding="utf-8") as f:
            f.write(report.to_markdown())
        print(f"\n📄 Report saved to {args.markdown}")


if __name__ == "__main__":
    asyncio.run(main())
