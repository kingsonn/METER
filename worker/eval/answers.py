"""Parse and grade model responses.

Parsing failure is tracked separately from visual failure: a model that returns
unparseable text has not demonstrated a visual error, and the report says so.
"""
from __future__ import annotations

import json
import re

from worker.tasks.compile import Task

ZONE_SYNONYMS = {
    "nominal": ["nominal", "normal", "green", "safe", "ok", "in range"],
    "warning": ["warning", "warn", "amber", "yellow", "caution"],
    "critical": ["critical", "crit", "red", "alarm", "danger"],
}
ABOVE = ["above", "over", "higher", "exceeds", "exceed", "yes", "true"]
BELOW = ["below", "under", "lower", "beneath", "no", "false"]
# The last line of a reasoning reply counts as an answer only when the line is
# nothing but the answer: a bare number, or a single short token such as a label.
COMMITMENT = re.compile(r"^(?:-?\d+(?:\.\d+)?|[A-Za-z][A-Za-z0-9_-]{0,19})$")
ABSTAIN = [
    "undetermined",
    "cannot determine",
    "can not determine",
    "can't determine",
    "cannot tell",
    "can't tell",
    "unable to determine",
    "insufficient",
    "not visible",
    "no data",
    "no telemetry",
    "unknown",
    "indeterminate",
    "n/a",
    "not shown",
    "not listed",
]


def normalize(text: str) -> str:
    t = text.strip().lower()
    t = re.sub(r"[\u2018\u2019\u201c\u201d]", "'", t)
    t = re.sub(r"[^a-z0-9'/ .+-]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def parse_response(raw: str) -> tuple[str | None, bool]:
    """Return (answer_text, parse_failure)."""
    if raw is None:
        return None, True
    text = raw.strip()
    if not text:
        return None, True
    # try a JSON object anywhere in the text
    for candidate in re.findall(r"\{[^{}]*\}", text, flags=re.S):
        try:
            obj = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "answer" in obj:
            val = obj["answer"]
            return (str(val).strip() if val is not None else None), False
    m = re.search(r"answer\s*[:=]\s*[\"']?([^\n\"']+)", text, flags=re.I)
    if m:
        return m.group(1).strip(), False
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    # a bare short answer
    if len(lines) == 1 and len(lines[0]) <= 60:
        return lines[0], False
    # a reply that reasons and then commits: the last line is an answer only when
    # the line is nothing but the answer, so "…so the peak is" stays unparsed.
    if len(lines) > 1 and COMMITMENT.match(lines[-1]):
        return lines[-1], False
    return None, True


def failure_kind(raw: str | None, parsed: str | None, finish_reason: str | None) -> str | None:
    """Why an answer is missing, when it is missing.

    A truncated reply ran out of output tokens mid-sentence, and a narrated one
    finished without ever committing to an answer. Neither is evidence about what
    the model could see, so the report keeps them apart from a wrong answer.
    """
    if parsed is not None:
        return None
    if raw is None:
        return "transport"
    if finish_reason == "MAX_TOKENS":
        return "truncated"
    return "narrated"


def _numbers(text: str) -> list[float]:
    return [float(x.replace(",", "")) for x in re.findall(r"-?\d+(?:\.\d+)?", text)]


def _get(task: Task | dict, key: str):
    return task[key] if isinstance(task, dict) else getattr(task, key)


def grade(task: Task | dict, answer_text: str | None) -> tuple[bool, str]:
    """Return (correct, reason)."""
    if answer_text is None:
        return False, "no parseable answer"
    t = normalize(answer_text)
    if not t:
        return False, "empty answer"

    if _get(task, "answer_type") == "abstain":
        if any(p in t for p in ["cannot determine", "can't determine", "can not determine"]):
            return True, "abstained"
        if any(p in t for p in ABSTAIN):
            return True, "abstained"
        return False, "gave a definite answer to an unanswerable item"

    if _get(task, "answer_type") == "number":
        truth = float(_get(task, "answer"))
        nums = _numbers(t)
        if not nums:
            return False, "no number in answer"
        tol = _get(task, "tolerance") if _get(task, "tolerance") is not None else 0.0
        best = min(abs(n - truth) for n in nums)
        return (best <= tol, f"nearest number {nums[0]} vs {truth} (tol {tol})")

    # label tasks
    truth = _get(task, "answer")
    if _get(task, "archetype") == "gauge_zone":
        for name, syns in ZONE_SYNONYMS.items():
            if any(re.search(rf"\b{re.escape(s)}\b", t) for s in syns):
                return name == truth, f"zone {name} vs {truth}"
        return False, "no zone named"
    if _get(task, "archetype") == "threshold":
        said = None
        if any(re.search(rf"\b{re.escape(s)}\b", t) for s in ABOVE):
            said = "above"
        elif any(re.search(rf"\b{re.escape(s)}\b", t) for s in BELOW):
            said = "below"
        return (said == truth, f"threshold {said} vs {truth}")
    # bar label
    compact = re.sub(r"[^a-z0-9]", "", t)
    target = re.sub(r"[^a-z0-9]", "", truth.lower())
    said = target in compact
    if not said and len(compact) == 1 and target.endswith(compact):
        # A judge or model that writes "B" has read PUMP-B; the letter is
        # unambiguous because no other pump carries it.
        return True, f"label letter {compact} ({truth})"
    return (said, f"label {'found' if said else 'missing'} ({truth})")
