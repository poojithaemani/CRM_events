"""Guard: application code must not special-case records, people or companies from the provided data."""

import re
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1] / "app"
SOURCES = sorted(APP_DIR.rglob("*.py"))

RECORD_ID_RE = re.compile(r"CRM-[0-9]|CAL-A[0-9]")
DATA_NAMES_RE = re.compile(r"meridian|pinnacle|crestview|summit|atlas|kevin|david|sarah|james\.wu", re.IGNORECASE)


def test_app_sources_found():
    assert len(SOURCES) >= 10


def test_no_record_ids_or_data_names_in_app_code():
    hits = [
        f"{path.relative_to(APP_DIR)}:{n}: {line.strip()}"
        for path in SOURCES
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if RECORD_ID_RE.search(line) or DATA_NAMES_RE.search(line)
    ]
    assert hits == []


def test_internal_domain_only_in_config_default():
    users = [p.relative_to(APP_DIR).as_posix() for p in SOURCES if "firma.com" in p.read_text(encoding="utf-8")]
    assert users == ["config.py"]
