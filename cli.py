"""
RarePath AI - command line interface

Usage:
    python cli.py          # describe your own symptoms
    python cli.py --demo   # run the built-in example case
"""

import argparse
import asyncio
from typing import Dict

from agents.orchestrator import RarePathOrchestrator
from config import Config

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


def format_confidence(confidence) -> str:
    """Confidence may be a 0-1 number or a label such as 'High'"""
    if isinstance(confidence, (int, float)):
        return f"{confidence:.0%}"
    return str(confidence) if confidence else "N/A"


def section(title: str):
    print(f"\n\n{title}")
    print("-" * 80)


def display_report(report: Dict):
    """Print the diagnostic report"""
    warnings = report.get('_warnings', {})

    print("\n" + "=" * 80)
    print("📊 YOUR COMPREHENSIVE DIAGNOSTIC REPORT")
    print("=" * 80)

    section("📝 EXECUTIVE SUMMARY")
    print(report.get('executive_summary', 'No summary available'))

    section("🔍 POTENTIAL RARE DISEASE DIAGNOSES")
    if warnings.get('conditions_failed'):
        print("⚠️  Literature search failed; results are incomplete. Try again in a minute.")
    diagnoses = [d for d in report.get('potential_diagnoses', []) if isinstance(d, dict)]
    for i, diagnosis in enumerate(diagnoses[:5], 1):
        print(f"\n{i}. {diagnosis.get('name', 'Unknown Condition')}")
        print(f"   Confidence: {format_confidence(diagnosis.get('confidence'))}")
        if diagnosis.get('matching_symptoms'):
            print(f"   Matching Symptoms: {', '.join(map(str, diagnosis['matching_symptoms']))}")
        if diagnosis.get('diagnostic_tests'):
            print(f"   Recommended Tests: {', '.join(map(str, diagnosis['diagnostic_tests']))}")
    if not diagnoses:
        print("No specific conditions identified. Please consult with your doctor.")

    section("👨‍⚕️ SPECIALIST RECOMMENDATIONS")
    if warnings.get('specialists_failed'):
        print("⚠️  Specialist search failed. Try again in a minute.")
    specialists = report.get('specialist_recommendations', [])
    for spec in specialists[:5]:
        print(f"\nFor {spec.get('condition', '')}:")
        print(spec.get('recommendations', 'See specialist'))
    if not specialists:
        print("Consult with your primary care physician for specialist referrals.")

    section("🔬 RELEVANT CLINICAL TRIALS")
    if warnings.get('trials_failed'):
        print("⚠️  Clinical trials search failed. Try again in a minute.")
    trials = report.get('clinical_trials', [])
    for i, trial in enumerate(trials[:3], 1):
        print(f"\n{i}. {trial.get('title', 'Unknown Trial')}")
        print(f"   Status: {trial.get('status', 'Unknown')}")
        print(f"   NCT ID: {trial.get('nct_id', 'N/A')}")
        print(f"   URL: {trial.get('url', 'N/A')}")
        if trial.get('locations'):
            print(f"   Locations: {', '.join(trial['locations'][:3])}")
    if not trials:
        print("No active clinical trials found at this time.")

    section("🤝 PATIENT COMMUNITY RESOURCES")
    if warnings.get('communities_failed'):
        print("⚠️  Community search failed. Try again in a minute.")
    communities = report.get('community_resources', [])
    for comm in communities[:3]:
        print(f"\nFor {comm.get('condition', '')}:")
        print(comm.get('resources', 'Check patient advocacy websites'))
    if not communities:
        print("Search for patient advocacy groups related to your conditions.")

    section("📋 RECOMMENDED NEXT STEPS")
    for i, step in enumerate(report.get('next_steps', []), 1):
        print(f"{i}. {step}")

    section("❓ QUESTIONS TO ASK YOUR DOCTOR")
    for i, question in enumerate(report.get('questions_for_doctor', []), 1):
        print(f"{i}. {question}")

    section("⚠️  IMPORTANT DISCLAIMER")
    print(report.get('disclaimer', ''))

    print("\n" + "=" * 80)
    print("Report complete. Save this information to share with your healthcare providers.")
    print("=" * 80)


async def main():
    parser = argparse.ArgumentParser(description="RarePath AI - rare disease diagnostic assistant")
    parser.add_argument("--demo", action="store_true", help="run the built-in example case")
    parser.add_argument("--location", help="city, state or country used to find specialists")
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

    orchestrator = RarePathOrchestrator(Config.GEMINI_API_KEY)
    report = await orchestrator.run_diagnostic_journey(patient_input, patient_location=location)
    display_report(report)


if __name__ == "__main__":
    asyncio.run(main())
