"""Runtime configuration.

Every tunable used by the pipeline lives here, with a default that matches the README's configuration table and an
environment variable that overrides it. Keeping them in one frozen object means each pipeline stage receives its
assumptions explicitly (no module-level globals), and tests can build a ``Settings`` from a plain dict instead of
patching ``os.environ``.

Validation happens once, in :meth:`Settings.from_env`, so a bad deployment value fails fast at startup with a message
that names the offending variable rather than surfacing later as a confusing reconciliation result.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import TypeVar
from zoneinfo import ZoneInfo, available_timezones

#: The repository root, resolved relative to this file so the working directory doesn't matter.
REPO_ROOT = Path(__file__).resolve().parents[2]
#: ``<repo>/data``: the provided input files.
DEFAULT_DATA_DIR = REPO_ROOT / "data"
#: ``<repo>/frontend/dist``: the React build output, served when present (after ``npm run build``).
DEFAULT_FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"

_T = TypeVar("_T")


@dataclass(frozen=True)
class Settings:
    """Assumptions and thresholds in effect for one pipeline run."""

    #: IANA zone used to interpret timestamps that carry no zone, and to present all times.
    business_tz: str = "America/New_York"
    #: Minimum score (0-1) for linking a CRM record to a Calendar record.
    match_threshold: float = 0.55
    #: Only records whose dates are at most this many days apart are compared.
    match_date_window_days: int = 1
    #: Start-time differences of at least this many minutes are reported as conflicts.
    time_conflict_tolerance_min: int = 15
    #: Email domains whose addresses belong to internal staff (subdomains included).
    internal_domains: tuple[str, ...] = ("firma.com",)
    crm_data_path: Path = DEFAULT_DATA_DIR / "crm_events.json"
    calendar_data_path: Path = DEFAULT_DATA_DIR / "calendar_events.json"
    #: Built frontend to serve at ``/``; ``None`` when there is no build, and ``/`` then redirects to ``/docs``.
    frontend_dist: Path | None = field(default_factory=lambda: _existing_dir(DEFAULT_FRONTEND_DIST))

    @property
    def tz(self) -> ZoneInfo:
        """The business time zone as a ``ZoneInfo`` (cached by ``zoneinfo`` itself)."""
        return ZoneInfo(self.business_tz)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        """Build settings from environment variables, falling back to defaults for unset or blank ones.

        Blank counts as unset so that Docker Compose can pass ``${VAR:-}`` through without overriding a default.

        Raises ``ValueError`` naming the variable when a value is malformed or out of range.
        """
        env = os.environ if env is None else env
        defaults = cls()

        def read(name: str, parse: Callable[[str], _T], default: _T) -> _T:
            raw = env.get(name, "").strip()
            if not raw:
                return default
            try:
                return parse(raw)
            except ValueError as exc:
                raise ValueError(f"{name}: invalid value {raw!r} ({exc})") from exc

        return cls(
            business_tz=read("BUSINESS_TZ", _parse_tz, defaults.business_tz),
            match_threshold=read("MATCH_THRESHOLD", _parse_unit_float, defaults.match_threshold),
            match_date_window_days=read("MATCH_DATE_WINDOW_DAYS", _parse_non_negative_int,
                                        defaults.match_date_window_days),
            time_conflict_tolerance_min=read("TIME_CONFLICT_TOLERANCE_MIN", _parse_non_negative_int,
                                             defaults.time_conflict_tolerance_min),
            internal_domains=read("INTERNAL_DOMAINS", _parse_domains, defaults.internal_domains),
            crm_data_path=read("CRM_DATA_PATH", Path, defaults.crm_data_path),
            calendar_data_path=read("CALENDAR_DATA_PATH", Path, defaults.calendar_data_path),
            frontend_dist=read("FRONTEND_DIST", Path, defaults.frontend_dist),
        )


def _existing_dir(path: Path) -> Path | None:
    return path if path.is_dir() else None


def _parse_tz(value: str) -> str:
    # Exact membership, not just "ZoneInfo() loads": on case-insensitive file systems ZoneInfo("utc") would load,
    # but the key it reports back (and shows in the UI) would be the misspelled one.
    if value not in _available_timezones():
        raise ValueError("unknown IANA time zone (names are case-sensitive, e.g. 'America/New_York')")
    return value


@lru_cache(maxsize=1)
def _available_timezones() -> frozenset[str]:
    return frozenset(available_timezones())


def _parse_unit_float(value: str) -> float:
    number = float(value)
    if not 0.0 <= number <= 1.0:  # also rejects NaN
        raise ValueError("must be between 0 and 1")
    return number


def _parse_non_negative_int(value: str) -> int:
    number = int(value)
    if number < 0:
        raise ValueError("must not be negative")
    return number


def _parse_domains(value: str) -> tuple[str, ...]:
    """Comma-separated list; whitespace and case are ignored, empty entries dropped. At least one is required."""
    domains = tuple(part.strip().lower() for part in value.split(",") if part.strip())
    if not domains:
        raise ValueError("no domain names given")
    return domains


@lru_cache
def get_settings() -> Settings:
    """Process-wide settings, read from ``os.environ`` once."""
    return Settings.from_env(os.environ)
