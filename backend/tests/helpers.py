"""Test helpers: fuzz mutations of real records and a factory for synthetic ``NormalizedEvent``s."""

from __future__ import annotations

import copy
import datetime as dt
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from app.config import Settings
from app.ingest.adapters import calendar_adapter, crm_adapter
from app.models import NormalizedEvent, RawRecord

DELETED = object()

#: Each field of a sample record is replaced by each of these in turn (``DELETED`` removes the key). The last three are
#: timestamps at the edge of the representable range, which overflow when converted between zones.
MUTATIONS: dict[str, Any] = {
    "deleted": DELETED,
    "none": None,
    "empty": "",
    "int": 123,
    "list": [],
    "dict": {},
    "bool": True,
    "garbage": "garbage",
    "max_naive": "9999-12-31T23:59:59",
    "min_naive": "0001-01-01T00:00:00",
    "min_offset": "0001-01-01T00:00:00+14:00",
}

#: Consumed by the adapter, not the normalizer.
ID_FIELDS = {"crm_id", "event_id"}


def mutate(record: RawRecord, key: str, mutation: Any) -> RawRecord:
    """A copy of ``record`` with ``key`` replaced by ``mutation`` (or removed). The original is untouched."""
    data = copy.deepcopy(record.data)
    if mutation is DELETED:
        del data[key]
    else:
        data[key] = mutation
    return record.model_copy(update={"data": data})


def fuzz_cases() -> list:
    """``pytest.param(sample, key, mutation)`` for every field of the first record of each provided file."""
    settings = Settings()
    samples = {"crm": crm_adapter(settings).fetch()[0], "calendar": calendar_adapter(settings).fetch()[0]}
    return [
        pytest.param(sample, key, mutation, id=f"{source}-{key}-{name}")
        for source, sample in samples.items()
        for key in sample.data
        for name, mutation in MUTATIONS.items()
    ]


def expects_wrong_type(key: str, mutation: Any) -> bool:
    """Whether normalizing ``key=mutation`` must report VALUE_UNRECOGNIZED for that field."""
    if key in ID_FIELDS or mutation is DELETED or mutation is None:
        return False
    if key == "is_recurring":
        return not isinstance(mutation, bool)
    if key == "attendees":  # a list, or a separated string, is a valid shape
        return isinstance(mutation, (int, dict, bool))
    return isinstance(mutation, (list, dict, bool))


_NY = ZoneInfo("America/New_York")
_counter = 0


def make_event(
    source: str = "calendar",
    *,
    start: str | None = "2025-06-02T10:00",
    created_at: str | None = "2025-05-01T12:00:00+00:00",
    **overrides: Any,
) -> NormalizedEvent:
    """A synthetic, valid ``NormalizedEvent``. ``start``/``created_at`` are ISO strings (start in New York time);
    ``date`` follows ``start`` unless overridden. Any other field can be overridden by keyword."""
    global _counter
    _counter += 1
    start_dt = dt.datetime.fromisoformat(start).replace(tzinfo=_NY) if start else None
    fields: dict[str, Any] = {
        "source": source,
        "source_id": f"T{_counter}",
        "raw": {},
        "title": "Synthetic meeting",
        "date": start_dt.date() if start_dt else dt.date(2025, 6, 2),
        "start": start_dt,
        "end": start_dt + dt.timedelta(hours=1) if start_dt else None,
        "time_known": start_dt is not None,
        "owner": None,
        "owner_key": None,
        "client_name": None,
        "client_key": None,
        "company": None,
        "attendees": [],
        "people": [],
        "external_people": [],
        "external_domains": [],
        "is_internal": None,
        "location": None,
        "meeting_link": None,
        "mode": "unknown",
        "meeting_type": None,
        "status": "confirmed",
        "status_detail": None,
        "status_raw": "confirmed",
        "is_recurring": None,
        "created_at": dt.datetime.fromisoformat(created_at) if created_at else None,
        "notes": None,
    }
    fields.update(overrides)
    return NormalizedEvent(**fields)


def by_source(events: dict[str, NormalizedEvent]) -> tuple[list[NormalizedEvent], list[NormalizedEvent]]:
    """Split normalized events into (crm, calendar) lists, each in source_id order."""
    ordered = [events[k] for k in sorted(events)]
    return [e for e in ordered if e.source == "crm"], [e for e in ordered if e.source == "calendar"]
