import shutil

import pytest

from app.config import Settings
from app.store import MeetingStore, SyncFailed


@pytest.fixture
def copied_settings(tmp_path, settings) -> Settings:
    """Settings pointing at copies of the provided data, so failure tests never touch data/."""
    crm, cal = tmp_path / "crm.json", tmp_path / "cal.json"
    shutil.copy(settings.crm_data_path, crm)
    shutil.copy(settings.calendar_data_path, cal)
    return Settings.from_env({"CRM_DATA_PATH": str(crm), "CALENDAR_DATA_PATH": str(cal)})


def test_sync_publishes_a_snapshot(settings):
    store = MeetingStore(settings)
    assert store.snapshot is None and store.last_sync_at is None
    report = store.sync()
    assert len(store.snapshot.meetings) == 24
    assert set(store.snapshot.by_id) == {m.id for m in store.snapshot.meetings}
    assert store.snapshot.report is report
    assert store.last_error is None and store.last_sync_at is not None


def test_failed_sync_keeps_previous_snapshot_until_recovery(copied_settings):
    store = MeetingStore(copied_settings)
    store.sync()
    before = store.snapshot
    original = copied_settings.crm_data_path.read_bytes()

    copied_settings.crm_data_path.write_text("{ not json", encoding="utf-8")
    with pytest.raises(SyncFailed, match="AdapterError"):
        store.sync()
    assert store.snapshot is before
    assert store.last_error.startswith("AdapterError:")

    copied_settings.crm_data_path.write_bytes(original)
    store.sync()
    assert store.last_error is None
    assert store.snapshot is not before


def test_swap_does_not_change_a_snapshot_already_read(settings):
    store = MeetingStore(settings)
    store.sync()
    held = store.snapshot
    ids = [m.id for m in held.meetings]
    store.sync()
    assert store.snapshot is not held
    assert [m.id for m in held.meetings] == ids
    with pytest.raises(TypeError):
        held.by_id["x"] = held.meetings[0]  # read-only mapping


def test_first_sync_failure_leaves_no_snapshot(tmp_path):
    store = MeetingStore(Settings.from_env({"CRM_DATA_PATH": str(tmp_path / "missing.json")}))
    with pytest.raises(SyncFailed):
        store.sync()
    assert store.snapshot is None
    assert "missing.json" in store.last_error
