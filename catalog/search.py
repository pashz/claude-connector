"""Keyword search over the catalog. No model and no network.

Names such as "startupfunds.net" have no spaces, so a word may match inside a name. Short words
match only at the start or end of one: "ai" should not find "fairshop".
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from catalog.loader import Catalog, CatalogRecord

SKIP = frozenset("a an and at by for from in is it of on or s the to with name names domain domains site website".split())
MAX_RESULTS = 25


class Record(BaseModel):
    id: str = Field(description="Exact id. Pass it unchanged to the details tool.")
    category: str
    tags: list[str]
    details: dict = Field(description="Other fields of this record.")


class SearchResult(BaseModel):
    query: str
    total: int = Field(description="How many records match in all.")
    results: list[Record] = Field(description="The best matches, best first. May be fewer than total.")
    hint: str | None = Field(default=None, description="What to try next when nothing matched.")


def as_record(record: CatalogRecord) -> Record:
    return Record(id=record.id, category=record.category, tags=list(record.tags), details=record.details)


def stem(word: str) -> str:
    """Drops a plural ending: agencies -> agency, loans -> loan. Leaves short words and 'ss' alone."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def query_words(query: str) -> list[str]:
    """Words of the query, without repeats. An ending such as '.io' stays one word with its dot."""
    words = re.findall(r"(?<![\w.])\.[a-z][a-z.]*[a-z]|\w+", query.lower())
    return list(dict.fromkeys(w if w.startswith(".") else stem(w) for w in words if w not in SKIP))


def word_score(word: str, record: CatalogRecord) -> int:
    name, dot, ending = record.id.partition(".")
    if word.startswith("."):
        return 6 if dot + ending == word or ending.endswith(word) else 0
    score = 0
    if word in (name, ending):
        score = 6
    elif name.startswith(word) or name.endswith((word, word + "s")):
        score = 4 if len(word) > 2 else 3
    elif word in name and len(word) > 3:
        score = 3
    text = " ".join([record.category, *record.tags, *(v for v in record.details.values() if isinstance(v, str))])
    if word in {stem(w) for w in re.findall(r"\w+", text.lower())}:
        score += 2
    return score


def search_records(catalog: Catalog, query: str, category: str | None = None, limit: int = 10) -> SearchResult:
    """Ranks by how many of the words match, then by how well. Raises ValueError on input it cannot use."""
    words = query_words(query)
    if not words:
        raise ValueError("The query has no word to search for. Use one or more keywords, such as 'home loans'.")
    if category is not None:
        known = {c.lower(): c for c in catalog.categories}
        if category.strip().lower() not in known:
            raise ValueError(f"Unknown category '{category}'. Use one of: {', '.join(catalog.categories)}.")
        category = known[category.strip().lower()]

    exact = catalog.records_by_id.get(query.strip().lower())
    if exact is not None and category in (None, exact.category):
        return SearchResult(query=query, total=1, results=[as_record(exact)])

    ranked = []
    for record in catalog.records:
        if category is not None and record.category != category:
            continue
        scores = [s for s in (word_score(w, record) for w in words) if s]
        if scores:
            ranked.append((-len(scores), -sum(scores), record.id, record))
    ranked.sort(key=lambda r: r[:3])
    hint = None
    if not ranked:
        hint = "Nothing matched. Try one shorter word or a synonym" + (", or drop the category." if category else ".")
    return SearchResult(query=query, total=len(ranked), results=[as_record(r[3]) for r in ranked[:limit]], hint=hint)
