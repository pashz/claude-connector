"""Scores the search on evals/search_cases.json. No key and no network needed.

  python evals/search_eval.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from catalog.loader import load_catalog  # noqa: E402
from catalog.search import search_records  # noqa: E402


def names(result) -> list[str]:
    """The names found, from today's result object or from the plain dict of the first version."""
    rows = result["results"] if isinstance(result, dict) else result.results
    return [r["domain"] if isinstance(r, dict) else r.id for r in rows]


def score() -> dict[str, float]:
    catalog = load_catalog()
    cases = json.loads((Path(__file__).parent / "search_cases.json").read_text(encoding="utf-8"))["cases"]
    known = set(catalog.records_by_id)
    found = first = 0
    recall = precision = 0.0
    for case in cases:
        want = set(case["relevant"])
        assert want <= known, want - known
        got = names(search_records(catalog, case["query"]))
        hits = [n for n in got if n in want]
        found += bool(hits)
        first += bool(got) and got[0] in want
        recall += len(hits) / min(len(want), 10)
        precision += len(hits) / len(got) if got else 0.0
        print(f"{'ok ' if hits else 'MISS'} {case['query']:22} {len(hits)}/{len(want)} wanted, {len(got)} shown: {', '.join(got[:4])}")
    n = len(cases)
    return {"cases": n, "found something right": found / n, "first result right": first / n, "recall at 10": recall / n, "precision": precision / n}


if __name__ == "__main__":
    for name, value in score().items():
        print(f"{name}: {value if name == 'cases' else format(value, '.0%')}")
