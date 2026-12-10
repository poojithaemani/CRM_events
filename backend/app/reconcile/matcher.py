"""Link CRM records to the Calendar records that describe the same meeting.

There is no shared id, so each candidate pair is scored on five independent signals, each in [0, 1] and each
explained in a sentence:

========  ======  =========================================================================================
Signal    Weight  Evidence
========  ======  =========================================================================================
people    0.35    the CRM client (or, for internal meetings, the owner) among the calendar participants
company   0.15    a distinctive CRM company word that starts an attendee's email domain, or is in the title
title     0.25    word coverage between titles, with prefixes and acronyms (see ``reconcile.common``)
time      0.15    1.0 for the same start, falling linearly to 0 at ``TIME_ZERO_AT_MIN`` apart
location  0.10    location wording, else whether both say virtual / in person
========  ======  =========================================================================================

A signal with no data on one side scores ``NEUTRAL``, so a missing value neither helps nor sinks a pair. Status
plays no part: a meeting cancelled in one system must still find its counterpart, or the disagreement would go unseen.

Only pairs whose dates are within ``MATCH_DATE_WINDOW_DAYS`` are scored. Pairs are then accepted greedily, best score
first, one-to-one, down to ``MATCH_THRESHOLD``; at this data size greedy assignment gives the same answer as an
optimal one, and it is easier to explain.
"""

from __future__ import annotations

from app.config import Settings
from app.models import MatchCandidate, MatchResult, NormalizedEvent, ScoreBreakdown, Source
from app.reconcile.common import (
    TITLE_STOPWORDS,
    company_tokens,
    human_mode,
    location_similarity,
    location_words,
    minutes_between,
    title_similarity,
    tokens,
)

#: Weight of each signal in the total score. Must sum to 1 so the total stays in [0, 1].
MATCH_WEIGHTS: dict[str, float] = {"people": 0.35, "company": 0.15, "title": 0.25, "time": 0.15, "location": 0.10}
if abs(sum(MATCH_WEIGHTS.values()) - 1.0) > 1e-9:
    raise ValueError("MATCH_WEIGHTS must sum to 1")

#: Start times this many minutes apart (or more) get a time signal of 0.
TIME_ZERO_AT_MIN = 180
#: Score for a signal that cannot be judged because one side has no data.
NEUTRAL = 0.5

#: People tiers: client present / client absent but owner present / no client, owner present.
PEOPLE_CLIENT_PRESENT = 1.0
PEOPLE_ONLY_OWNER = 0.25
PEOPLE_INTERNAL_OWNER = 0.5
#: Location tiers when the wording gives no evidence: same mode / unknown mode on either side.
LOCATION_SAME_MODE = 0.6
LOCATION_MODE_UNKNOWN = 0.3


def people_score(crm: NormalizedEvent, cal: NormalizedEvent) -> tuple[float, str]:
    external = set(crm.external_people)
    participants = set(cal.people)
    owner = crm.owner_key
    if shared := sorted(external & participants):
        return PEOPLE_CLIENT_PRESENT, f"client {', '.join(shared)} is an attendee"
    clients = ", ".join(sorted(external))
    if external:
        if owner and owner in participants:
            return PEOPLE_ONLY_OWNER, f"client {clients} is not an attendee; owner {owner} is"
        return 0.0, f"client {clients} is not an attendee"
    if owner and owner in participants:
        return PEOPLE_INTERNAL_OWNER, f"no named client; owner {owner} is an attendee"
    return 0.0, "no named client, and the owner is not an attendee"


def company_score(crm: NormalizedEvent, cal: NormalizedEvent) -> tuple[float, str]:
    if crm.is_internal is True:
        if cal.is_internal is True:
            return 1.0, "both are internal meetings"
        if cal.is_internal is None:
            return NEUTRAL, "internal CRM meeting; calendar participants unknown (neutral)"
        return 0.0, "internal CRM meeting, but the calendar event has external participants"

    words = sorted(company_tokens(crm.company))
    if not words:
        return NEUTRAL, "no distinctive company name (neutral)"
    for word in words:
        for domain in cal.external_domains:
            if domain.split(".")[0].startswith(word):  # "acme" fits acmecap.com; "art" does not fit smartcap.com
                return 1.0, f"company word '{word}' in attendee domain {domain}"
    title_words = {t.text for t in tokens(cal.title, TITLE_STOPWORDS)}
    for word in words:
        if word in title_words:
            return 1.0, f"company word '{word}' in calendar title"
    return 0.0, f"company {crm.company!r} not found in attendee domains or title"


def title_score(crm: NormalizedEvent, cal: NormalizedEvent) -> tuple[float, str]:
    similarity = title_similarity(crm.title, cal.title)
    if similarity.score is None:
        return NEUTRAL, "a title is missing (neutral)"
    if not similarity.evidence:
        return similarity.score, "titles share no words"
    return similarity.score, f"titles share: {', '.join(similarity.evidence)}"


def time_score(crm: NormalizedEvent, cal: NormalizedEvent) -> tuple[float, str]:
    if crm.start is None or cal.start is None:
        if crm.start is None and cal.start is None:
            return NEUTRAL, "both times unknown (neutral)"
        return NEUTRAL, f"{'CRM' if crm.start is None else 'Calendar'} time unknown (neutral)"
    gap_min = abs(minutes_between(crm.start, cal.start))
    reason = "same start time" if gap_min == 0 else f"starts {gap_min:.0f} min apart"
    return max(0.0, 1.0 - gap_min / TIME_ZERO_AT_MIN), reason


def location_score(crm: NormalizedEvent, cal: NormalizedEvent) -> tuple[float, str]:
    similarity = location_similarity(crm.location, cal.location)
    if similarity is not None:
        if location_words(crm.location) == location_words(cal.location):
            return similarity, "same location"
        how = "one contains the other" if similarity == 1.0 else "wording overlaps"
        return similarity, f"locations match ({how})"
    if crm.mode != "unknown" and cal.mode != "unknown":
        if crm.mode == cal.mode:
            return LOCATION_SAME_MODE, f"both {human_mode(crm.mode)}"
        return 0.0, f"{human_mode(crm.mode)} vs {human_mode(cal.mode)}"
    return LOCATION_MODE_UNKNOWN, "location or mode unknown (neutral)"


_SIGNALS = {"people": people_score, "company": company_score, "title": title_score, "time": time_score,
            "location": location_score}


def score_pair(crm: NormalizedEvent, cal: NormalizedEvent) -> MatchCandidate:
    """Score one CRM/Calendar pair; ``reasons`` follows the signal order of ``MATCH_WEIGHTS``."""
    values: dict[str, float] = {}
    reasons: list[str] = []
    for name in MATCH_WEIGHTS:
        values[name], reason = _SIGNALS[name](crm, cal)
        reasons.append(reason)
    total = sum(MATCH_WEIGHTS[name] * value for name, value in values.items())
    return MatchCandidate(crm_id=crm.source_id, calendar_id=cal.source_id, score=round(total, 4),
                          breakdown=ScoreBreakdown(**values), reasons=reasons)


def match(crm_events: list[NormalizedEvent], cal_events: list[NormalizedEvent], settings: Settings) -> MatchResult:
    """Pair CRM records with Calendar records one-to-one. Records without a date are never paired."""
    _require_source(crm_events, "crm")
    _require_source(cal_events, "calendar")

    window = settings.match_date_window_days
    candidates = [
        score_pair(crm, cal)
        for crm in crm_events
        for cal in cal_events
        if crm.date is not None and cal.date is not None and abs((crm.date - cal.date).days) <= window
    ]
    candidates.sort(key=lambda c: (-c.score, c.crm_id, c.calendar_id))

    matches: list[MatchCandidate] = []
    taken_crm: set[str] = set()
    taken_cal: set[str] = set()
    for candidate in candidates:
        if candidate.score < settings.match_threshold:
            break  # sorted best first: nothing further can qualify
        if candidate.crm_id in taken_crm or candidate.calendar_id in taken_cal:
            continue
        matches.append(candidate)
        taken_crm.add(candidate.crm_id)
        taken_cal.add(candidate.calendar_id)

    return MatchResult(
        matches=sorted(matches, key=lambda c: (c.crm_id, c.calendar_id)),
        unmatched_crm=sorted(e.source_id for e in crm_events if e.source_id not in taken_crm),
        unmatched_calendar=sorted(e.source_id for e in cal_events if e.source_id not in taken_cal),
        candidates=candidates,
    )


def _require_source(events: list[NormalizedEvent], source: Source) -> None:
    if wrong := sorted({e.source for e in events} - {source}):
        raise ValueError(f"expected only {source} records, got {', '.join(wrong)}")
