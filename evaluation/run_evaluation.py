"""
Run the diagnostic journey on every evaluation case and score the results.

Uses the real Gemini, PubMed and ClinicalTrials.gov APIs, so it needs
GEMINI_API_KEY and spends quota (about 13 Gemini calls per case). Cases run
one after another to stay within rate limits.

Usage, from the repository root:
    python -m evaluation.run_evaluation                # all cases
    python -m evaluation.run_evaluation --cases eds pots
"""

import argparse
import asyncio
import json
import time
from datetime import datetime
from pathlib import Path

from agents.orchestrator import RarePathOrchestrator
from config import Config
from evaluation.metrics import evaluate_case, failed_case, format_summary, load_cases, summarize

REPORTS_DIR = Path("evaluation_reports")


async def run(case_ids, location: str, output: Path):
    cases = load_cases()
    if case_ids:
        unknown = set(case_ids) - {c.id for c in cases}
        if unknown:
            raise SystemExit(f"Unknown case ids: {', '.join(sorted(unknown))}")
        cases = [c for c in cases if c.id in case_ids]

    orchestrator = RarePathOrchestrator(Config.GEMINI_API_KEY)
    results = []
    for i, case in enumerate(cases, 1):
        print(f"[{i}/{len(cases)}] {case.id}: {case.diagnosis}")
        start = time.time()
        try:
            report = await orchestrator.run_diagnostic_journey(
                case.description, session_id=f"eval-{case.id}", patient_location=location
            )
            result = evaluate_case(case, report, time.time() - start)
        except Exception as e:
            result = failed_case(case, e, time.time() - start)
        results.append(result)

        outcome = f"found at rank {result.rank}" if result.rank else (result.error or "not found")
        print(f"    {outcome} | suggested: {', '.join(result.suggested[:5]) or '-'}")

    summary = summarize(results)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({
        'model': Config.MODEL_NAME,
        'date': datetime.now().isoformat(timespec="seconds"),
        'location': location,
        'summary': summary,
        'results': [r.model_dump() for r in results],
    }, indent=2))

    print("\n" + format_summary(summary))
    print(f"\nDetails saved to {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", nargs="*", help="case ids to run (default: all)")
    parser.add_argument("--location", default="United States")
    parser.add_argument("--output", type=Path,
                        default=REPORTS_DIR / f"evaluation-{datetime.now():%Y%m%d-%H%M%S}.json")
    args = parser.parse_args()

    if not Config.GEMINI_API_KEY:
        raise SystemExit("GEMINI_API_KEY is not set: the evaluation calls the real Gemini API.")
    asyncio.run(run(args.cases, args.location, args.output))


if __name__ == "__main__":
    main()
