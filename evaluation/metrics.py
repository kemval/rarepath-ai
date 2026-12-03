"""
Scoring of diagnostic journeys against cases with a known diagnosis.

A case counts as found at rank k when the k-th suggested condition matches one
of the case's accepted names. Failed runs count as misses, so accuracy is
measured over every case, not only the ones that completed.
"""

import json
import re
from pathlib import Path
from typing import Dict, List, Optional

from pydantic import BaseModel

from models import Report

CASES_FILE = Path(__file__).with_name("cases.json")


class EvaluationCase(BaseModel):
    id: str
    diagnosis: str
    aliases: List[str]
    specialties: List[str]  # lowercase stems, e.g. "rheumatolog"
    description: str


class CaseResult(BaseModel):
    case_id: str
    diagnosis: str
    suggested: List[str] = []
    rank: Optional[int] = None  # 1-based position of the correct condition
    confidence: Optional[float] = None  # confidence given to the correct condition
    cited: bool = False  # the correct condition cites PubMed articles
    specialist_match: bool = False
    warnings: List[str] = []
    seconds: float = 0.0
    error: Optional[str] = None


def load_cases(path: Path = CASES_FILE) -> List[EvaluationCase]:
    return [EvaluationCase(**case) for case in json.loads(path.read_text())]


def _words(text: str) -> str:
    return f" {re.sub(r'[^a-z0-9]+', ' ', text.casefold()).strip()} "


def matches(condition_name: str, aliases: List[str]) -> bool:
    """Whole-word match, so the alias 'EDS' does not match 'needs'"""
    name = _words(condition_name)
    return any(_words(alias) in name for alias in aliases)


def evaluate_case(case: EvaluationCase, report: Report, seconds: float) -> CaseResult:
    conditions = report.potential_diagnoses
    rank = next((i for i, c in enumerate(conditions, 1) if matches(c.name, case.aliases)), None)
    correct = conditions[rank - 1] if rank else None
    specialist_text = " ".join(
        " ".join([s.primary_specialty, *s.secondary_specialties]) for s in report.specialist_recommendations
    ).casefold()

    return CaseResult(
        case_id=case.id,
        diagnosis=case.diagnosis,
        suggested=[c.name for c in conditions],
        rank=rank,
        confidence=correct.confidence if correct else None,
        cited=bool(correct and correct.pmids),
        specialist_match=any(stem in specialist_text for stem in case.specialties),
        warnings=[name for name, failed in report.warnings.model_dump().items() if failed],
        seconds=seconds,
    )


def failed_case(case: EvaluationCase, error: Exception, seconds: float) -> CaseResult:
    return CaseResult(case_id=case.id, diagnosis=case.diagnosis, seconds=seconds,
                      error=f"{type(error).__name__}: {error}")


def summarize(results: List[CaseResult]) -> Dict[str, float]:
    total = len(results)
    if total == 0:
        return {}
    completed = [r for r in results if r.error is None]
    found = [r for r in results if r.rank is not None]

    def share(items) -> float:
        return len(items) / total

    return {
        'cases': total,
        'completed': len(completed),
        'top1_accuracy': share([r for r in found if r.rank <= 1]),
        'top3_accuracy': share([r for r in found if r.rank <= 3]),
        'top5_accuracy': share([r for r in found if r.rank <= 5]),
        'correct_condition_cited': share([r for r in found if r.cited]),
        'specialist_match': share([r for r in completed if r.specialist_match]),
        'mean_confidence_when_correct': (
            sum(r.confidence for r in found) / len(found) if found else 0.0
        ),
        'runs_with_warnings': share([r for r in completed if r.warnings]),
        'mean_seconds': sum(r.seconds for r in completed) / len(completed) if completed else 0.0,
    }


def format_summary(summary: Dict[str, float]) -> str:
    if not summary:
        return "No cases evaluated."
    pct = lambda key: f"{summary[key]:.0%}"  # noqa: E731
    return "\n".join([
        f"Cases: {summary['cases']} ({summary['completed']} completed)",
        f"Top-1 accuracy: {pct('top1_accuracy')}",
        f"Top-3 accuracy: {pct('top3_accuracy')}",
        f"Top-5 accuracy: {pct('top5_accuracy')}",
        f"Correct condition backed by a PubMed citation: {pct('correct_condition_cited')}",
        f"Expected specialty mentioned: {pct('specialist_match')}",
        f"Mean confidence when correct: {summary['mean_confidence_when_correct']:.2f}",
        f"Runs with a failed search: {pct('runs_with_warnings')}",
        f"Mean time per case: {summary['mean_seconds']:.0f}s",
    ])
