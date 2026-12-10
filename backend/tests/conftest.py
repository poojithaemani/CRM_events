"""Shared fixtures: default settings and the provided data, read through the real adapters and normalizers."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from app.config import Settings
from app.ingest.adapters import calendar_adapter, crm_adapter
from app.models import NormalizedEvent, RawRecord
from app.normalize import normalize_all


def events_for(settings: Settings) -> dict[str, NormalizedEvent]:
    """Normalize both provided files under ``settings``, keyed by source id."""
    records = crm_adapter(settings).fetch() + calendar_adapter(settings).fetch()
    return {event.source_id: event for event in normalize_all(records, settings)}


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings.from_env({})


@pytest.fixture(scope="session")
def raw_crm(settings: Settings) -> list[RawRecord]:
    return crm_adapter(settings).fetch()


@pytest.fixture(scope="session")
def raw_cal(settings: Settings) -> list[RawRecord]:
    return calendar_adapter(settings).fetch()


@pytest.fixture(scope="session")
def events(settings: Settings) -> dict[str, NormalizedEvent]:
    return events_for(settings)


@pytest.fixture(scope="session")
def renormalize() -> Callable[[Settings], dict[str, NormalizedEvent]]:
    return events_for
