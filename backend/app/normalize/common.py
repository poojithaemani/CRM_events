"""Pure parsing and classification helpers shared by both normalizers.

Every helper here is total: given any input of the declared type it returns a value (often ``None`` plus a flag)
instead of raising, so a single malformed record can never abort a sync. The caller decides which data-quality
``Issue`` a result deserves; these functions only report what they found.

Parsing is explicit rather than clever. Each accepted format is listed in a module constant, tried in a fixed order,
and reported back when it is not the canonical one, so every repair is visible and reproducible.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections.abc import Iterable
from typing import Any, Literal, NamedTuple
from zoneinfo import ZoneInfo

from app.models import CanonicalStatus, Issue, IssueCode, Mode, Severity, Source

# --------------------------------------------------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------------------------------------------------

#: Fallback date formats, tried in this order after canonical ISO ``YYYY-MM-DD``. US month-first only: a value such
#: as ``03/04/2025`` is read as March 4, never April 3, because the data comes from a US business.
DATE_FALLBACK_FORMATS: tuple[str, ...] = ("%m-%d/%Y", "%m/%d/%Y")

#: Values that occupy a field without carrying information (compared case-insensitively after stripping).
PLACEHOLDER_VALUES: frozenset[str] = frozenset(
    {"multiple", "various", "tbd", "tba", "n/a", "na", "unknown", "none", "-", "?"}
)

#: Words in a location that indicate an online meeting (matched case-insensitively on word boundaries).
VIRTUAL_MARKERS: tuple[str, ...] = (
    "zoom", "teams", "microsoft teams", "google meet", "webex", "skype", "virtual", "online", "dial-in",
)

#: One status vocabulary for both sources. ``completed`` is still a confirmed meeting, but the detail is kept.
STATUS_MAP: dict[str, tuple[CanonicalStatus, str | None]] = {
    "scheduled": ("confirmed", None),
    "confirmed": ("confirmed", None),
    "completed": ("confirmed", "completed"),
    "tentative": ("tentative", None),
    "cancelled": ("cancelled", None),
    "canceled": ("cancelled", None),
}

#: CRM ``meeting_type`` vocabulary -> (mode, is_internal). ``Internal`` says who attends, not where, so its mode
#: is left to the location.
MEETING_TYPE_MAP: dict[str, tuple[Mode | None, bool]] = {
    **dict.fromkeys(("in-person", "in person", "inperson", "onsite", "on-site"), ("in_person", False)),
    **dict.fromkeys(("virtual", "remote", "video"), ("virtual", False)),
    "internal": (None, True),
}

# re.ASCII throughout: ``\d`` would otherwise accept non-ASCII digits such as Arabic-Indic numerals.
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$", re.ASCII)
_CANONICAL_TIME_RE = re.compile(r"^\d{2}:\d{2}$", re.ASCII)
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", re.ASCII)
_CANONICAL_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:\d{2})?$", re.ASCII)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_OBFUSCATED_AT_RE = re.compile(r"\s*[\[(]\s*at\s*[\])]\s*")
_OBFUSCATED_DOT_RE = re.compile(r"\s*[\[(]\s*dot\s*[\])]\s*")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
#: Characters that end a sentence or close a bracket around a URL rather than belonging to it.
_URL_TRAILING_PUNCTUATION = ".,;:!?)]}'\""
_VIRTUAL_RE = re.compile(r"\b(?:" + "|".join(re.escape(m) for m in VIRTUAL_MARKERS) + r")\b", re.IGNORECASE)
_APOSTROPHES_RE = re.compile("['\u2019]")  # straight and typographic (right single quote) apostrophes
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


# --------------------------------------------------------------------------------------------------------------------
# Scalars
# --------------------------------------------------------------------------------------------------------------------

def as_text(value: Any) -> tuple[str | None, bool]:
    """Coerce a JSON value to stripped text.

    Returns ``(text, wrong_type)``. Empty strings become ``None``; numbers are stringified (an id or a year typed as a
    number is still meaningful); booleans, lists and objects cannot be text and are flagged as the wrong type.
    """
    if value is None:
        return None, False
    if isinstance(value, str):
        return value.strip() or None, False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value), False
    return None, True


def is_placeholder(value: str | None) -> bool:
    return value is not None and value.strip().lower() in PLACEHOLDER_VALUES


# --------------------------------------------------------------------------------------------------------------------
# Dates and times
# --------------------------------------------------------------------------------------------------------------------

def parse_date(value: str) -> tuple[dt.date | None, str | None]:
    """Parse a calendar date.

    Returns ``(date, fallback_format)``: the format is ``None`` for canonical ``YYYY-MM-DD`` and names the
    ``DATE_FALLBACK_FORMATS`` entry used otherwise. Dates are read month-first (US) only, never day-first.
    Unparseable input gives ``(None, None)``.
    """
    text = value.strip()
    if _ISO_DATE_RE.match(text):
        try:
            return dt.date.fromisoformat(text), None
        except ValueError:
            return None, None
    if not text.isascii():  # strptime's digit patterns would accept non-ASCII digits
        return None, None
    for fmt in DATE_FALLBACK_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt).date(), fmt
        except ValueError:
            continue
    return None, None


def parse_time(value: str) -> tuple[dt.time | None, bool]:
    """Parse a time of day. Returns ``(time, canonical)``; canonical means exactly ``HH:MM``.

    ``H:MM`` and ``HH:MM:SS`` are accepted as non-canonical; anything else gives ``(None, False)``.
    """
    text = value.strip()
    match = _TIME_RE.match(text)
    if not match:
        return None, False
    hour, minute, second = (int(part) if part else 0 for part in match.groups())
    try:
        parsed = dt.time(hour, minute, second)
    except ValueError:
        return None, False
    return parsed, bool(_CANONICAL_TIME_RE.match(text))


class ParsedDateTime(NamedTuple):
    #: Aware datetime in the business zone; ``None`` if unparseable or date-only.
    value: dt.datetime | None
    #: The input carried ``Z`` or an offset and was converted.
    explicit_zone: bool
    #: The input was ``YYYY-MM-DDTHH:MM:SS`` with an optional zone.
    canonical: bool
    #: The input was a bare ``YYYY-MM-DD`` with no time.
    date_only: bool
    #: Calendar date in the business zone (also set for date-only input).
    date: dt.date | None


_UNPARSEABLE = ParsedDateTime(None, False, False, False, None)


def parse_datetime(value: str, tz: ZoneInfo) -> ParsedDateTime:
    """Parse an ISO-8601 timestamp into the business zone ``tz``.

    A timestamp without a zone is taken to *be* business-zone wall time; one with ``Z`` or an offset is converted to
    it using the real zone rules, so daylight saving is applied by date rather than by a fixed offset.

    Wall times that don't exist (skipped by a spring-forward change) or occur twice (repeated by a fall-back change)
    are resolved by ``zoneinfo``'s default ``fold=0``: the offset in effect *before* the change. No issue is raised.
    """
    text = value.strip()
    if _ISO_DATE_RE.match(text):
        try:
            return ParsedDateTime(None, False, False, True, dt.date.fromisoformat(text))
        except ValueError:
            return _UNPARSEABLE
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return _UNPARSEABLE
    local = to_business_tz(parsed, tz)
    if local is None:
        return _UNPARSEABLE
    canonical = bool(_CANONICAL_DATETIME_RE.match(text))
    return ParsedDateTime(local, parsed.tzinfo is not None, canonical, False, local.date())


def to_business_tz(value: dt.datetime, tz: ZoneInfo) -> dt.datetime | None:
    """Express ``value`` in ``tz``: naive values are taken as wall time there, aware ones are converted.

    Returns ``None`` when the instant cannot be represented both in ``tz`` and in UTC (e.g. year 1 or 9999 near the
    edge of the ``datetime`` range), so every datetime the normalizers emit can safely be compared and converted.
    """
    try:
        local = value.astimezone(tz) if value.tzinfo is not None else value.replace(tzinfo=tz)
        local.astimezone(dt.UTC)
    except (OverflowError, ValueError):
        return None
    return local


# --------------------------------------------------------------------------------------------------------------------
# People and emails
# --------------------------------------------------------------------------------------------------------------------

EmailStatus = Literal["ok", "repaired", "invalid"]


def repair_email(value: str) -> tuple[str, EmailStatus]:
    """Normalize an email address, undoing ``[at]`` / ``(dot)`` style obfuscation.

    Returns the lowercased address with ``"ok"`` or ``"repaired"``, or, when the result still isn't an address, the
    original (stripped) text with ``"invalid"`` so it can be shown as a label.
    """
    original = value.strip()
    candidate = original.lower()
    candidate, at_count = _OBFUSCATED_AT_RE.subn("@", candidate)
    candidate, dot_count = _OBFUSCATED_DOT_RE.subn(".", candidate)
    if not _EMAIL_RE.match(candidate):
        return original, "invalid"
    return candidate, "repaired" if at_count + dot_count else "ok"


def email_domain(email: str) -> str:
    return email.rpartition("@")[2].lower()


def is_internal_domain(domain: str, internal_domains: Iterable[str]) -> bool:
    """True if ``domain`` is one of ``internal_domains`` or a subdomain of one."""
    domain = domain.lower()
    return any(domain == d or domain.endswith("." + d) for d in internal_domains)


def person_key_from_email(email: str) -> str:
    """The local part, lowercased, without a ``+tag``: ``first.last+x@host`` -> ``first.last``."""
    local = email.strip().lower().partition("@")[0]
    return local.partition("+")[0]


def person_key_from_name(name: str | None) -> str | None:
    """A display name in the same ``first.last`` shape as an email local part, so names and emails can be compared.

    Accents are removed, apostrophes deleted and any other punctuation treated as a separator:
    ``"Mary-Jane Smith"`` -> ``mary.jane.smith``, ``"Seán O'Neil"`` -> ``sean.oneil``. Letters with no ASCII
    decomposition (``Ø``, ``ß``, CJK, ...) are dropped, so a name made only of such letters gives ``None``.
    """
    if not name:
        return None
    decomposed = unicodedata.normalize("NFKD", name)
    ascii_ish = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()
    tokens = _NON_ALNUM_RE.sub(" ", _APOSTROPHES_RE.sub("", ascii_ish)).split()
    return ".".join(tokens) or None


# --------------------------------------------------------------------------------------------------------------------
# Locations, status, meeting type
# --------------------------------------------------------------------------------------------------------------------

def without_urls(text: str | None) -> str | None:
    """``text`` with any URLs removed, so the digits of a meeting id are not read as a room or floor number."""
    return _URL_RE.sub(" ", text) if text else text


def extract_url(text: str | None) -> str | None:
    if not text:
        return None
    match = _URL_RE.search(text)
    return match.group(0).rstrip(_URL_TRAILING_PUNCTUATION) if match else None


def infer_mode_from_location(location: str | None) -> Mode:
    """``virtual`` for a URL or a known conferencing word, ``in_person`` for any other text, else ``unknown``."""
    if not location or not location.strip():
        return "unknown"
    if _URL_RE.search(location) or _VIRTUAL_RE.search(location):
        return "virtual"
    return "in_person"


def map_status(raw: str) -> tuple[CanonicalStatus, str | None, bool]:
    """Map a source status to ``(canonical, detail, recognized)``; unknown words give ``("unknown", None, False)``."""
    mapped = STATUS_MAP.get(raw.strip().lower())
    if mapped is None:
        return "unknown", None, False
    return mapped[0], mapped[1], True


def map_meeting_type(raw: str) -> tuple[Mode | None, bool, bool]:
    """Map a CRM meeting type to ``(mode, is_internal, recognized)``.

    ``mode`` is ``None`` when the type does not say where the meeting happens (``Internal``, or unrecognized).
    """
    mapped = MEETING_TYPE_MAP.get(" ".join(raw.strip().lower().split()))
    if mapped is None:
        return None, False, False
    return mapped[0], mapped[1], True


# --------------------------------------------------------------------------------------------------------------------
# Issue collection
# --------------------------------------------------------------------------------------------------------------------

class IssueCollector:
    """Accumulates issues for one record so call sites only state what is specific to each finding."""

    def __init__(self, source: Source, source_id: str) -> None:
        self.source: Source = source
        self.source_id = source_id
        self.issues: list[Issue] = []

    def add(self, code: IssueCode, severity: Severity, field: str | None, message: str) -> None:
        self.issues.append(
            Issue(code=code, severity=severity, source=self.source, source_id=self.source_id,
                  field=field, message=message)
        )


# --------------------------------------------------------------------------------------------------------------------
# Field readers: read one raw field, record any issue, return the cleaned value. Shared by both normalizers so the
# same kind of problem is always reported the same way.
# --------------------------------------------------------------------------------------------------------------------

def json_type_name(value: Any) -> str:
    """The JSON name of a Python value's type, for messages a non-Python reader can follow."""
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, (list, tuple)):
        return "array"
    if isinstance(value, (int, float)):
        return "number"
    return "string" if isinstance(value, str) else type(value).__name__


def report_wrong_type(issues: IssueCollector, field: str, value: Any, expected: str) -> None:
    issues.add(IssueCode.VALUE_UNRECOGNIZED, "warning", field,
               f"{field} should be {expected} but is a JSON {json_type_name(value)}; ignored")


def report_missing(issues: IssueCollector, field: str, severity: Severity | None) -> None:
    """Record a MISSING_FIELD issue, unless ``severity`` is ``None`` (the field may legitimately be empty)."""
    if severity is not None:
        issues.add(IssueCode.MISSING_FIELD, severity, field, f"{field} is missing or empty")


def read_text(
    data: dict[str, Any],
    field: str,
    issues: IssueCollector,
    *,
    missing: Severity | None,
    reject_placeholder: bool = False,
) -> str | None:
    """Read a text field.

    A value of the wrong JSON type is reported once as VALUE_UNRECOGNIZED and then treated as absent (no extra
    MISSING_FIELD). With ``reject_placeholder``, a placeholder such as ``"TBD"`` is reported and treated as absent.
    """
    value = data.get(field)
    text, wrong_type = as_text(value)
    if wrong_type:
        report_wrong_type(issues, field, value, "text")
        return None
    if text is None:
        report_missing(issues, field, missing)
        return None
    if reject_placeholder and is_placeholder(text):
        issues.add(IssueCode.PLACEHOLDER_VALUE, "warning", field,
                   f"{field} {text!r} is a placeholder, not a real value; treated as unknown")
        return None
    return text


def read_status(data: dict[str, Any], issues: IssueCollector) -> tuple[CanonicalStatus, str | None, str | None]:
    """Read ``status`` as ``(canonical, detail, raw)``. Missing or unrecognized statuses become ``"unknown"``."""
    raw = read_text(data, "status", issues, missing="warning")
    if raw is None:
        return "unknown", None, None
    status, detail, recognized = map_status(raw)
    if not recognized:
        issues.add(IssueCode.VALUE_UNRECOGNIZED, "warning", "status",
                   f"status {raw!r} is not in the known vocabulary; treated as unknown")
    return status, detail, raw


def read_created_at(data: dict[str, Any], issues: IssueCollector, tz: ZoneInfo) -> dt.datetime | None:
    """Read ``created_at`` as an aware UTC datetime. It is only a recency hint, so problems are ``info``."""
    text = read_text(data, "created_at", issues, missing="info")
    if text is None:
        return None
    parsed = parse_datetime(text, tz)
    if parsed.value is None:  # includes date-only values and instants outside the representable range
        issues.add(IssueCode.DATE_UNPARSEABLE, "info", "created_at",
                   f"created_at {text!r} is not a usable ISO-8601 timestamp; ignored")
        return None
    return parsed.value.astimezone(dt.UTC)  # cannot overflow: parse_datetime checked UTC is representable


def report_id_problem(issues: IssueCollector, id_field: str, problem: str | None, raw_id: Any) -> None:
    """Explain a synthetic ``source_id`` assigned by the adapter (see ``RawRecord.id_problem``)."""
    if problem == "missing":
        issues.add(IssueCode.ID_INVALID, "error", id_field,
                   f"record has no usable {id_field}; assigned {issues.source_id!r}")
    elif problem == "duplicate":
        issues.add(IssueCode.ID_INVALID, "error", id_field,
                   f"{id_field} {raw_id!r} repeats an earlier record; this one was renamed {issues.source_id!r}")
