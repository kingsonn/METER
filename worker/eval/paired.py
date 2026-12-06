"""Paired-evidence metrics for minimal-edit couples.

A couple is one base item and its twin: two images whose answers must differ
because one element changed. A model that reads the panel moves its answer
between the halves; a model that recites a prior does not.

Four numbers, each answering a different question:

- ``normalised_equality`` — did the two answers survive normalisation as the
  same answer? Formatting ("80" vs "80.0", "Above." vs "above") is not a
  disagreement.
- ``flip_rate`` — 1 - normalised equality: the share of couples the model
  answered differently, whether or not either half was right.
- ``conditional_flip`` — the share of flips among couples whose base the model
  read correctly. A model that flips only when wrong is guessing; a model that
  flips when right is reading.
- ``prior_capture`` — the share of couples answered with one shared, wrong
  answer. That is the signature of a prior: the model reproduced its answer for
  the family instead of the value on the panel.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

NUMBER = re.compile(r"^[+-]?\d+(?:\.\d+)?$")


def normalise(answer: str | None) -> str:
    """Case, spacing, trailing punctuation and number formatting to one form."""
    if answer is None:
        return ""
    text = " ".join(str(answer).split()).strip().lower()
    text = text.strip(" .;:!\"'`")
    text = text.replace(",", "")
    if NUMBER.match(text):
        try:
            value = float(text)
        except ValueError:
            return text
        if value == int(value):
            return str(int(value))
        return f"{value:.6f}".rstrip("0").rstrip(".")
    return text


def paired_metrics(couples: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rows = list(couples)
    both_parsed = [
        c for c in rows if normalise(c.get("base_given")) and normalise(c.get("twin_given"))
    ]
    n = len(both_parsed)
    if not n:
        return {
            "n": 0,
            "exact_equality": None,
            "normalised_equality": None,
            "flip_rate": None,
            "conditional_flip": None,
            "prior_capture": None,
            "base_correct_n": 0,
        }
    exact = sum(
        1
        for c in both_parsed
        if str(c.get("base_given")) == str(c.get("twin_given"))
    )
    same = sum(
        1
        for c in both_parsed
        if normalise(c["base_given"]) == normalise(c["twin_given"])
    )
    base_right = [c for c in both_parsed if c.get("base_correct")]
    flipped_when_right = sum(
        1
        for c in base_right
        if normalise(c["base_given"]) != normalise(c["twin_given"])
    )
    prior = sum(
        1
        for c in both_parsed
        if normalise(c["base_given"]) == normalise(c["twin_given"])
        and not c.get("base_correct")
        and not c.get("twin_correct")
        and str(c.get("base_truth")) != str(c.get("twin_truth"))
    )
    return {
        "n": n,
        "exact_equality": round(exact / n, 3),
        "normalised_equality": round(same / n, 3),
        "flip_rate": round(1 - same / n, 3),
        "conditional_flip": round(flipped_when_right / len(base_right), 3)
        if base_right
        else None,
        "prior_capture": round(prior / n, 3),
        "base_correct_n": len(base_right),
    }
