"""Normalization: turn each raw source record into a ``NormalizedEvent`` with its data-quality issues.

Normalization is per record and never raises on record content, so one bad record cannot hide the others.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.config import Settings
from app.models import NormalizedEvent, RawRecord
from app.normalize.calendar import normalize_calendar
from app.normalize.crm import normalize_crm

__all__ = ["normalize", "normalize_all"]


def normalize(rec: RawRecord, settings: Settings) -> NormalizedEvent:
    """Normalize one record with the normalizer for its source."""
    if rec.source == "crm":
        return normalize_crm(rec, settings)
    return normalize_calendar(rec, settings)


def normalize_all(records: Iterable[RawRecord], settings: Settings) -> list[NormalizedEvent]:
    """Normalize records in their input order."""
    return [normalize(rec, settings) for rec in records]
