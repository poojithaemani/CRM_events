"""In-memory store of the latest reconciliation result.

The data set is small and rebuilt from the sources on every sync, so there is no database: a sync produces an
immutable ``Snapshot`` and publishes it with a single reference assignment. Readers take the current snapshot once per
request and never see a half-built result, without taking any lock.

A failed sync never replaces good data. The previous snapshot keeps being served and the failure is recorded in
``last_error``, so the API can report "degraded" rather than going dark because one upstream file is broken.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from app.config import Settings
from app.ingest.adapters import AdapterError
from app.models import SyncReport, UnifiedMeeting
from app.reconcile import run_pipeline

logger = logging.getLogger(__name__)

#: Failures a sync can survive: unreadable or malformed sources, bad configuration, or a pipeline invariant breach.
_RECOVERABLE = (AdapterError, RuntimeError, ValueError, OSError)


class SyncFailed(Exception):
    """A sync did not complete; the previous snapshot (if any) is still being served."""


@dataclass(frozen=True)
class Snapshot:
    meetings: tuple[UnifiedMeeting, ...]
    by_id: Mapping[str, UnifiedMeeting]
    report: SyncReport


class MeetingStore:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._snapshot: Snapshot | None = None
        self._last_error: str | None = None
        self._last_sync_at: dt.datetime | None = None
        self._sync_lock = threading.Lock()  # one sync at a time; readers never take it

    @property
    def snapshot(self) -> Snapshot | None:
        """The latest successful result, or ``None`` before the first successful sync."""
        return self._snapshot

    @property
    def last_error(self) -> str | None:
        """Why the most recent sync failed; cleared by the next successful one."""
        return self._last_error

    @property
    def last_sync_at(self) -> dt.datetime | None:
        """When the current snapshot was produced."""
        return self._last_sync_at

    def _public_message(self, exc: Exception) -> str:
        """The error text for API clients: file names instead of full paths (those stay in the server log)."""
        if isinstance(exc, AdapterError):
            return exc.public_message
        if isinstance(exc, OSError) and exc.filename:
            return f"{exc.strerror or 'cannot read'}: {Path(str(exc.filename)).name}"
        text = str(exc)
        for path in (self.settings.crm_data_path, self.settings.calendar_data_path):
            text = text.replace(str(path), path.name)
        return text

    def sync(self) -> SyncReport:
        """Re-read the sources and publish a new snapshot. Raises ``SyncFailed`` (keeping the old one) on failure."""
        with self._sync_lock:
            now = dt.datetime.now(dt.UTC)
            try:
                meetings, report = run_pipeline(self.settings, now=now)
            except _RECOVERABLE as exc:
                self._last_error = f"{type(exc).__name__}: {self._public_message(exc)}"
                logger.exception("sync failed; keeping the previous data")
                raise SyncFailed(self._last_error) from exc

            self._snapshot = Snapshot(
                meetings=tuple(meetings),
                by_id=MappingProxyType({m.id: m for m in meetings}),
                report=report,
            )
            self._last_sync_at = now
            self._last_error = None
            counts = report.counts
            logger.info("sync complete: %d meetings (%d matched), %d conflicts, %d issues", counts.meetings,
                        counts.matched, counts.conflicts_high + counts.conflicts_low, counts.issues)
            return report
