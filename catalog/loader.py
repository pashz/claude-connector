"""Loads a catalog from JSON, using the field names given in a small YAML file.

To use another dataset: put its JSON in data/, copy config.yaml, change source_path and fields,
and start the server with DATA_CONFIG=<your file>. No code changes.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent


class CatalogError(Exception):
    """The config or the data cannot be used. The message says which part and why."""


@dataclass(frozen=True)
class CatalogRecord:
    id: str
    category: str
    tags: tuple[str, ...]
    details: dict[str, Any]


@dataclass(frozen=True)
class Catalog:
    record_type: str
    plural: str
    records: tuple[CatalogRecord, ...]
    records_by_id: dict[str, CatalogRecord] = field(init=False)

    def __post_init__(self) -> None:
        by_id = {r.id: r for r in self.records}
        if len(by_id) != len(self.records):
            seen: set[str] = set()
            twice = sorted({r.id for r in self.records if r.id in seen or seen.add(r.id)})
            raise CatalogError(f"These ids stand in the data more than once: {', '.join(twice[:5])}")
        object.__setattr__(self, "records_by_id", by_id)

    @property
    def categories(self) -> list[str]:
        return sorted({r.category for r in self.records if r.category})


def _record(raw: Any, position: int, names: dict[str, Any]) -> CatalogRecord:
    if not isinstance(raw, dict):
        raise CatalogError(f"Record {position} is not an object")
    record_id = raw.get(names["id"])
    if not isinstance(record_id, str) or not record_id.strip():
        raise CatalogError(f"Record {position} has no text in '{names['id']}'")
    tags = raw.get(names["tags"]) or []
    if isinstance(tags, str):
        tags = [tags]
    if not isinstance(tags, list):
        raise CatalogError(f"Record {position}: '{names['tags']}' must be a list or a text")
    return CatalogRecord(
        id=record_id.strip().lower(),
        category=str(raw.get(names["category"]) or "").strip(),
        tags=tuple(str(t) for t in tags),
        details={k: raw[k] for k in names.get("include") or [] if k in raw},
    )


def load_catalog(config_path: str | Path | None = None) -> Catalog:
    config_file = ROOT / (config_path or os.environ.get("DATA_CONFIG") or "config.yaml")
    if not config_file.is_file():
        raise CatalogError(f"Config file not found: {config_file}")
    try:
        config = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise CatalogError(f"{config_file.name} is not valid YAML: {exc}") from exc
    settings = config.get("catalog") if isinstance(config, dict) else None
    if not isinstance(settings, dict):
        raise CatalogError("The config needs a 'catalog' section")

    names = settings.get("fields")
    missing = [k for k in ("id", "category", "tags") if not isinstance(names, dict) or not names.get(k)]
    if missing:
        raise CatalogError(f"catalog.fields must name: {', '.join(missing)}")
    if not isinstance(names.get("include") or [], list):
        raise CatalogError("catalog.fields.include must be a list")
    record_type = str(settings.get("record_type") or "item")
    plural = str(settings.get("plural") or f"{record_type}s")
    for word in (record_type, plural):  # they become part of the tools' names
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", word):
            raise CatalogError(f"'{word}' cannot be part of a tool name. Use small letters, digits and _")
    if not settings.get("source_path"):
        raise CatalogError("catalog.source_path is missing")

    data_file = ROOT / settings["source_path"]
    if not data_file.is_file():
        raise CatalogError(f"Data file not found: {data_file}")
    try:
        rows = json.loads(data_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CatalogError(f"{data_file.name} is not valid JSON: {exc}") from exc
    if not isinstance(rows, list) or not rows:
        raise CatalogError(f"{data_file.name} must hold a list with at least one record")

    return Catalog(
        record_type=record_type,
        plural=plural,
        records=tuple(_record(row, n, names) for n, row in enumerate(rows, 1)),
    )
