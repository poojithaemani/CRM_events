"""Cross-source matching on the provided data (pinned to the hand-computed DATA_FINDINGS result) and robustness."""

from __future__ import annotations

import random

import pytest

from app.config import Settings
from app.models import IssueCode, MatchResult, NormalizedEvent
from app.normalize import normalize
from app.reconcile import dedupe, match
from app.reconcile.matcher import MATCH_WEIGHTS, company_score, score_pair, time_score
from tests.helpers import by_source, fuzz_cases, make_event, mutate

#: The 17 true pairs and their hand-computed scores (PLAN §3.3 weights; DATA_FINDINGS §3).
EXPECTED_MATCHES: dict[tuple[str, str], float] = {
    ("CRM-1001", "CAL-A1"): 1.0000,
    ("CRM-1002", "CAL-A2"): 0.7750,
    ("CRM-1004", "CAL-A4"): 0.8667,
    ("CRM-1005", "CAL-A6"): 0.8500,
    ("CRM-1006", "CAL-A7"): 0.8250,
    ("CRM-1007", "CAL-A8"): 0.8017,
    ("CRM-1008", "CAL-A9"): 1.0000,
    ("CRM-1009", "CAL-A10"): 0.7417,
    ("CRM-1011", "CAL-A12"): 0.8333,
    ("CRM-1012", "CAL-A13"): 0.9167,
    ("CRM-1013", "CAL-A14"): 0.6375,  # weakest true pair: only "prep" shared in the titles
    ("CRM-1014", "CAL-A15"): 0.8050,
    ("CRM-1015", "CAL-A16"): 0.8333,
    ("CRM-1016", "CAL-A17"): 0.8167,
    ("CRM-1017", "CAL-A20"): 0.7950,
    ("CRM-1018", "CAL-A21"): 0.9600,
    ("CRM-1019", "CAL-A22"): 0.8250,
}
EXPECTED_UNMATCHED_CRM = ["CRM-1003", "CRM-1010", "CRM-1020"]
EXPECTED_UNMATCHED_CAL = ["CAL-A11", "CAL-A18", "CAL-A19", "CAL-A3"]
#: Plausible-looking pairs that must stay below the threshold.
HARD_NEGATIVES: dict[tuple[str, str], float] = {
    ("CRM-1003", "CAL-A11"): 0.0300,
    ("CRM-1007", "CAL-A18"): 0.2225,
    ("CRM-1017", "CAL-A19"): 0.3850,
    ("CRM-1009", "CAL-A18"): 0.3250,
    ("CRM-1020", "CAL-A22"): 0.1475,
}


def reconcile(crm: list[NormalizedEvent], cal: list[NormalizedEvent], settings: Settings):
    crm_d, cal_d = dedupe(crm), dedupe(cal)
    return crm_d, cal_d, match(crm_d.primaries, cal_d.primaries, settings)


def pairs(result: MatchResult) -> set[tuple[str, str]]:
    return {(m.crm_id, m.calendar_id) for m in result.matches}


def conserved(result: MatchResult, n_crm: int, n_cal: int) -> bool:
    return 2 * len(result.matches) + len(result.unmatched_crm) + len(result.unmatched_calendar) == n_crm + n_cal


@pytest.fixture(scope="module")
def split(events):
    return by_source(events)


@pytest.fixture(scope="module")
def baseline(split, settings):
    return reconcile(*split, settings)


@pytest.fixture(scope="module")
def result(baseline) -> MatchResult:
    return baseline[2]


def _candidate(result: MatchResult, crm_id: str, cal_id: str):
    return next(c for c in result.candidates if (c.crm_id, c.calendar_id) == (crm_id, cal_id))


# --- golden ----------------------------------------------------------------------------------------------------------

def test_exactly_the_expected_pairs(result):
    assert pairs(result) == set(EXPECTED_MATCHES)
    assert result.unmatched_crm == EXPECTED_UNMATCHED_CRM
    assert result.unmatched_calendar == EXPECTED_UNMATCHED_CAL
    assert conserved(result, 20, 21)  # 22 calendar records minus the superseded duplicate


@pytest.mark.parametrize(("pair", "score"), EXPECTED_MATCHES.items(), ids=lambda v: str(v))
def test_match_scores(result, pair, score):
    assert next(m for m in result.matches if (m.crm_id, m.calendar_id) == pair).score == pytest.approx(score, abs=5e-3)


@pytest.mark.parametrize(("pair", "score"), HARD_NEGATIVES.items(), ids=lambda v: str(v))
def test_hard_negative_scores(result, pair, score):
    assert _candidate(result, *pair).score == pytest.approx(score, abs=5e-3)


def test_clear_margin_around_threshold(result):
    accepted = {(m.crm_id, m.calendar_id) for m in result.matches}
    assert min(m.score for m in result.matches) >= 0.60
    assert max(c.score for c in result.candidates if (c.crm_id, c.calendar_id) not in accepted) <= 0.45


def test_superseded_duplicate_is_not_matched(result):
    assert all(c.calendar_id != "CAL-A5" for c in result.candidates)


def test_candidates_sorted_best_first(result):
    keys = [(-c.score, c.crm_id, c.calendar_id) for c in result.candidates]
    assert keys == sorted(keys)


def test_name_and_email_keys_meet(events, result):
    assert "kevin.obrien" in events["CAL-A6"].people
    assert events["CRM-1005"].client_key == "kevin.obrien"
    assert _candidate(result, "CRM-1005", "CAL-A6").breakdown.people == 1.0


def test_every_candidate_explains_each_signal(result):
    for c in result.candidates:
        assert len(c.reasons) == len(MATCH_WEIGHTS) == 5
        assert all(c.reasons)
    assert any("david.park" in r for r in _candidate(result, "CRM-1001", "CAL-A1").reasons)
    assert any("qbr" in r for r in _candidate(result, "CRM-1019", "CAL-A22").reasons)


def test_weakest_pair_reason(result):
    assert "titles share: prep" in _candidate(result, "CRM-1013", "CAL-A14").reasons


def test_company_word_must_start_the_domain():
    crm = make_event("crm", company="Art Partners", is_internal=False)
    assert company_score(crm, make_event(external_domains=["smartcap.com"]))[0] == 0.0
    crm = make_event("crm", company="Smart Partners", is_internal=False)
    assert company_score(crm, make_event(external_domains=["smartcap.com"]))[0] == 1.0


@pytest.mark.parametrize(
    ("crm_start", "cal_start", "reason"),
    [
        (None, "2025-06-02T10:00", "CRM time unknown (neutral)"),
        ("2025-06-02T10:00", None, "Calendar time unknown (neutral)"),
        (None, None, "both times unknown (neutral)"),
    ],
)
def test_time_reason_wording(crm_start, cal_start, reason):
    assert time_score(make_event("crm", start=crm_start), make_event(start=cal_start)) == (0.5, reason)


def test_time_signal_counts_real_minutes_across_dst():
    crm = make_event("crm", start="2025-03-09T01:30")
    cal = make_event(start="2025-03-09T03:30")  # spring forward at 02:00: 60 real minutes later
    score, reason = time_score(crm, cal)
    assert score == pytest.approx(1 - 60 / 180) and reason == "starts 60 min apart"


@pytest.mark.parametrize("seed", range(10))
def test_match_input_order_does_not_matter(split, settings, baseline, seed):
    _, _, expected = baseline
    crm_d, cal_d, _ = baseline
    rng = random.Random(seed)
    crm, cal = crm_d.primaries[:], cal_d.primaries[:]
    rng.shuffle(crm)
    rng.shuffle(cal)
    assert match(crm, cal, settings).model_dump() == expected.model_dump()


def test_scores_and_signals_in_unit_range(result):
    for c in result.candidates:
        assert 0.0 <= c.score <= 1.0
        assert all(0.0 <= v <= 1.0 for v in c.breakdown.model_dump().values())


# --- robustness ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(10))
def test_input_order_does_not_matter(split, settings, baseline, seed):
    rng = random.Random(seed)
    crm, cal = split[0][:], split[1][:]
    rng.shuffle(crm)
    rng.shuffle(cal)
    shuffled = reconcile(crm, cal, settings)
    assert [part.model_dump() for part in shuffled] == [part.model_dump() for part in baseline]


def test_without_the_newer_duplicate_the_older_one_matches(split, settings, result):
    crm, cal = split
    _, cal_d, alt = reconcile(crm, [e for e in cal if e.source_id != "CAL-A6"], settings)
    assert cal_d.groups == []
    a5 = next(e for e in cal_d.primaries if e.source_id == "CAL-A5")
    assert IssueCode.POSSIBLE_DUPLICATE not in {i.code for i in a5.issues}
    assert _candidate(alt, "CRM-1005", "CAL-A5").score == pytest.approx(1.0, abs=5e-3)
    expected = (set(EXPECTED_MATCHES) - {("CRM-1005", "CAL-A6")}) | {("CRM-1005", "CAL-A5")}
    assert pairs(alt) == expected


def test_record_ids_play_no_part(split, settings, result):
    crm, cal = split
    everything = crm + cal
    random.Random(42).shuffle(everything)
    opaque = {e.source_id: f"X{i}" for i, e in enumerate(everything, 1)}
    back = {v: k for k, v in opaque.items()}

    def rename(events):
        return [e.model_copy(update={"source_id": opaque[e.source_id]}) for e in events]

    _, _, renamed = reconcile(rename(crm), rename(cal), settings)
    assert {(back[a], back[b]) for a, b in pairs(renamed)} == pairs(result)


@pytest.mark.parametrize(("tz", "score"), [("UTC", 0.7667), ("America/Chicago", 0.9167)])
def test_business_time_zone_changes_only_the_zoned_pair(renormalize, tz, score):
    settings = Settings.from_env({"BUSINESS_TZ": tz})
    _, _, alt = reconcile(*by_source(renormalize(settings)), settings)
    assert pairs(alt) == set(EXPECTED_MATCHES)
    assert _candidate(alt, "CRM-1004", "CAL-A4").score == pytest.approx(score, abs=5e-3)


def test_same_day_window_gives_same_pairs(split):
    settings = Settings.from_env({"MATCH_DATE_WINDOW_DAYS": "0"})
    assert pairs(reconcile(*split, settings)[2]) == set(EXPECTED_MATCHES)


def test_dateless_record_is_never_a_candidate(split, settings):
    crm, cal = split
    dateless = make_event("crm", start=None, date=None, title=crm[0].title, external_people=crm[0].external_people)
    out = match([dateless, *crm], cal, settings)
    assert all(c.crm_id != dateless.source_id for c in out.candidates)
    assert dateless.source_id in out.unmatched_crm
    assert conserved(out, len(crm) + 1, len(cal))


def test_wrong_source_is_rejected(split, settings):
    crm, cal = split
    with pytest.raises(ValueError):
        match(cal, crm, settings)


@pytest.mark.parametrize(("sample", "key", "mutation"), fuzz_cases())
def test_fuzzed_records_flow_through_dedupe_and_matching(sample, key, mutation, split, settings):
    fuzzed = normalize(mutate(sample, key, mutation), settings)
    crm, cal = split
    same, other = (crm, cal) if fuzzed.source == "crm" else (cal, crm)
    peers = [e for e in same if e.source_id != fuzzed.source_id]

    deduped = dedupe([fuzzed, *peers])
    assert len(deduped.primaries) + sum(len(v) for v in deduped.superseded.values()) == len(peers) + 1

    for counterpart in other:
        crm_e, cal_e = (fuzzed, counterpart) if fuzzed.source == "crm" else (counterpart, fuzzed)
        assert 0.0 <= score_pair(crm_e, cal_e).score <= 1.0

    crm_side, cal_side = ([fuzzed, *peers], other) if fuzzed.source == "crm" else (other, [fuzzed, *peers])
    out = match(crm_side, cal_side, settings)
    assert conserved(out, len(crm_side), len(cal_side))
