"""The committed OpenAPI snapshot the frontend types are generated from must match the live schema."""

import importlib.util
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "export_openapi.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("export_openapi", _SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_frontend_openapi_snapshot_is_current():
    script = _load_script()
    committed = script.SNAPSHOT_PATH.read_text(encoding="utf-8") if script.SNAPSHOT_PATH.exists() else ""
    assert committed == script.render_openapi(), (
        "frontend/openapi.json is out of date: run `py scripts/export_openapi.py` from backend/ "
        "and regenerate the frontend types with `npm run gen:api`."
    )
