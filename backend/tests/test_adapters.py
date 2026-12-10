import json

import pytest

from app.ingest.adapters import AdapterError, JsonFileAdapter


def _write(tmp_path, payload) -> JsonFileAdapter:
    path = tmp_path / "records.json"
    path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
    return JsonFileAdapter(path, "crm", id_field="crm_id")


def test_real_files_load_in_file_order(raw_crm, raw_cal, settings):
    assert len(raw_crm) == 20
    assert len(raw_cal) == 22
    crm_file = json.loads(settings.crm_data_path.read_text(encoding="utf-8"))
    cal_file = json.loads(settings.calendar_data_path.read_text(encoding="utf-8"))
    assert [r.source_id for r in raw_crm] == [d["crm_id"] for d in crm_file]
    assert [r.source_id for r in raw_cal] == [d["event_id"] for d in cal_file]
    assert [r.index for r in raw_crm] == list(range(20))
    assert all(r.source == "crm" and r.id_problem is None for r in raw_crm)
    assert all(r.source == "calendar" and r.id_problem is None for r in raw_cal)


def test_missing_file_raises_with_path(tmp_path):
    missing = tmp_path / "nope.json"
    with pytest.raises(AdapterError, match=r"nope\.json"):
        JsonFileAdapter(missing, "crm", "crm_id").fetch()


@pytest.mark.parametrize("payload", ["{not json", {}, [1], [{"crm_id": "X"}, "text"]])
def test_malformed_documents_raise(tmp_path, payload):
    with pytest.raises(AdapterError, match=r"records\.json"):
        _write(tmp_path, payload).fetch()


@pytest.mark.parametrize("bad_id", [None, "", "   ", ["X"]])
def test_record_without_usable_id_gets_row_id(tmp_path, bad_id):
    records = _write(tmp_path, [{"crm_id": "X"}, {"crm_id": bad_id}]).fetch()
    assert records[1].source_id == "CRM-ROW-1"
    assert records[1].id_problem == "missing"


def test_absent_id_key_gets_row_id(tmp_path):
    (record,) = _write(tmp_path, [{"subject": "no id"}]).fetch()
    assert (record.source_id, record.id_problem) == ("CRM-ROW-0", "missing")


def test_repeated_id_is_disambiguated_and_both_kept(tmp_path):
    records = _write(tmp_path, [{"crm_id": "A"}, {"crm_id": "B"}, {"crm_id": "A"}]).fetch()
    assert [(r.source_id, r.id_problem) for r in records] == [("A", None), ("B", None), ("A~2", "duplicate")]


def test_synthetic_id_never_collides_with_a_real_one(tmp_path):
    records = _write(tmp_path, [{"crm_id": None}, {"crm_id": "CRM-ROW-0"}]).fetch()
    ids = [r.source_id for r in records]
    assert len(set(ids)) == 2


def test_non_ascii_utf8_loads(tmp_path):
    (record,) = _write(tmp_path, '[{"crm_id": "X", "client_name": "Zoë Ñúñez"}]').fetch()
    assert record.data["client_name"] == "Zoë Ñúñez"


def test_byte_order_mark_is_tolerated(tmp_path):
    path = tmp_path / "bom.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps([{"crm_id": "X"}]).encode("utf-8"))
    (record,) = JsonFileAdapter(path, "crm", "crm_id").fetch()
    assert record.source_id == "X"
